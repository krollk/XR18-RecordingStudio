import copy
import json
from unittest.mock import AsyncMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from studio.song_map import DEFAULT_RECORDING, research_input
from studio.song_sources import parse_lrc, candidates_from_records, evidence, attach_lyrics, search_lyrics, assess
from studio.song_lookup import lookup_song
from test_songs import source_map


QUERY = {"title": "Song", "artist": "Artist"}


def record(**updates):
    return {"id": 42, "trackName": "Song", "artistName": "Artist", "albumName": "First Album (2005 Remaster)",
            "duration": 20, "syncedLyrics": "[00:02.00]Test phrase\n[00:05.00][00:08.00]Repeated fixture\n[00:19.00]", **updates}


def matched_map():
    source = source_map()
    source["song"].update(title="Song", artist="Artist", recording="First Album, original album release (2005 remaster source)", duration_seconds=20)
    section = source["sections"][0]
    source["sections"] = [section]
    section["lyrics"] = [{"text": None, "line_number": n, "start_seconds": t, "end_seconds": None,
                          "start_bar": None, "start_beat": None, "cue_bar": None} for n, t in enumerate([2, 5, 8], 1)]
    source["sources"] = [{"url": "https://lrclib.net/api/get/42", "description": "Selected matching album"}]
    return source


def test_original_album_default_and_explicit_version():
    for recording in ({}, {"recording": ""}, {"recording": "   "}):
        assert research_input({**QUERY, **recording})["recording"] == DEFAULT_RECORDING
    assert research_input({**QUERY, "recording": "  Live 1994  "})["recording"] == "Live 1994"
    for bad in (None, 3, "x" * 241):
        with pytest.raises(Exception):
            research_input({**QUERY, "recording": bad})


def test_parser_preserves_repeats_skips_empty_markers_and_rejects_bad_offsets():
    rows = parse_lrc(record()["syncedLyrics"], 20)
    assert [row["start_seconds"] for row in rows] == [2, 5, 8]
    assert rows[1]["text"] == rows[2]["text"]
    assert parse_lrc("[offset:500]\n[00:01.00]Fixture", 20) == []
    assert parse_lrc("[00:21.00]Fixture", 20) == []
    assert parse_lrc("[00:01.00]♪\n[00:02.00]", 20) == []


def test_candidates_and_compact_evidence_never_send_text():
    candidates = candidates_from_records([record(), record(id=43), record(id=44, artistName="Different artist")], QUERY)
    payload = evidence(candidates)
    assert len(payload["records"]) == 2 and len(payload["onset_groups"]) == 1
    assert "Test phrase" not in json.dumps(payload) and "Repeated fixture" not in json.dumps(payload)
    assert candidates_from_records([record(duration=float('nan')), record(id=True)], QUERY) == []


def test_optional_artist_article_does_not_withhold_matched_lyrics():
    candidate = record(artistName="Rolling Stones")
    query = {"title": "Song", "artist": "The Rolling Stones"}
    candidates = candidates_from_records([candidate], query)
    source = matched_map()
    source['song']['artist'] = 'The Rolling Stones'
    selected, _ = attach_lyrics(source, candidates)
    assert selected and len(source['sections'][0]['lyrics']) == 3
    assert all(row['text'] for row in source['sections'][0]['lyrics'])
    assert candidates_from_records([candidate], {**query, 'artist': 'Rolling Stones Tribute'}) == []


@pytest.mark.parametrize("failure", ["missing", "shift", "reorder", "duration", "album", "url"])
def test_mismatched_or_incomplete_source_never_attaches_text(failure):
    source = matched_map()
    if failure == "missing": source["sections"][0]["lyrics"].pop()
    if failure == "shift": source["sections"][0]["lyrics"][0]["start_seconds"] += 1
    if failure == "reorder": source["sections"][0]["lyrics"].reverse()
    if failure == "duration": source["song"]["duration_seconds"] = 25
    if failure == "album": source["song"]["recording"] = "Live at the BBC"
    if failure == "url": source["sources"][0]["url"] += "?wrong"
    original = copy.deepcopy(source)
    selected, note = attach_lyrics(source, candidates_from_records([record()], QUERY))
    assert selected is None and note and source == original
    assert assess(source)["status"] == "incomplete"


async def test_lookup_attaches_all_source_lines_without_sending_words_to_ai(monkeypatch):
    candidates = candidates_from_records([record()], QUERY)
    monkeypatch.setattr('studio.song_lookup.search_lyrics', AsyncMock(return_value=candidates))
    provider = AsyncMock(return_value={"status": "completed", "output": [{"type": "message", "content": [
        {"type": "output_text", "text": json.dumps(matched_map())}]}]})
    result = await lookup_song("test-only-key", {**QUERY, "debug": True}, provider)
    payload = json.dumps(provider.call_args.args[3])
    assert "Test phrase" not in payload and "Repeated fixture" not in payload
    assert "Original album release" in payload
    rows = result["song"]["arrangement"]["sections"][0]["lyrics"]
    assert [row["text"] for row in rows] == ["Test phrase", "Repeated fixture", "Repeated fixture"]
    assert result["assessment"]["text_rows"] == result["assessment"]["source_rows"] == 3
    assert result["assessment"]["audio_verified"] is False


async def test_original_album_excludes_remix_onsets_even_if_a_matching_duration_is_cited(monkeypatch):
    candidates = candidates_from_records([record(albumName="First Album (Anniversary RemiXX)")], QUERY)
    monkeypatch.setattr("studio.song_lookup.search_lyrics", AsyncMock(return_value=candidates))
    source = matched_map()
    description = "First Album (2001); " + "Extended recording evidence. " * 20
    source["song"]["recording"] = description
    source["sections"][0].update(start_seconds=0, end_seconds=20)
    provider = AsyncMock(return_value={"status": "completed", "output": [{"type": "message", "content": [
        {"type": "output_text", "text": json.dumps(source)}]}]})
    result = await lookup_song("unused-fixture-key", QUERY, provider)
    assert "onset_groups" not in provider.await_args.args[3]["input"]
    assert result["song"]["recording"] == "First Album (2001)"
    assert result["source_map"]["song"]["recording"] == description
    section = result["song"]["arrangement"]["sections"][0]
    assert section["start_seconds"] is section["end_seconds"] is None
    assert all(row["text"] is row["start_seconds"] is None for row in section["lyrics"])


async def test_public_fetch_is_bounded_cached_and_sends_no_credentials(monkeypatch):
    import studio.song_sources as sources
    sources._cache.clear()
    monkeypatch.setattr(sources, '_retry_at', 0)
    calls = []
    async def reply(request):
        assert "Authorization" not in request.headers and "Cookie" not in request.headers
        assert "XR18-RecordingStudio" in request.headers["User-Agent"]
        calls.append(request.query_string)
        return web.json_response([record()])
    app = web.Application()
    app.router.add_get('/api/search', reply)
    async with TestServer(app) as server:
        monkeypatch.setattr(sources, 'ORIGIN', str(server.make_url('')).rstrip('/'))
        first = await search_lyrics({**QUERY, "artist": "The Artist"})
        second = await search_lyrics({**QUERY, "artist": "The Artist"})
    assert len(calls) == 1 and first == second and first is not second
    assert first and "artist_name=Artist" in calls[0]
    sources._cache.clear()


async def test_rate_limit_is_respected_without_retry(monkeypatch):
    import studio.song_sources as sources
    sources._cache.clear()
    monkeypatch.setattr(sources, '_retry_at', 0)
    calls = []
    async def reply(request):
        calls.append(1)
        return web.Response(status=429, headers={"Retry-After": "90"})
    app = web.Application()
    app.router.add_get('/api/search', reply)
    async with TestServer(app) as server:
        monkeypatch.setattr(sources, 'ORIGIN', str(server.make_url('')).rstrip('/'))
        assert await search_lyrics(QUERY) == []
        assert await search_lyrics(QUERY) == []
    assert calls == [1]
