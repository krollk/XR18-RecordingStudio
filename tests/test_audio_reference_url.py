import copy
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from studio import song_reference as reference
from studio.song_audio_profiles import reference_for
from studio.song_map import research_input, to_song
from studio.song_research_audit import export_job
from studio.storage import StudioError
from test_songs import source_map

LINK='https://music.youtube.com/watch?v=wsrvmNtWU4E'
CANONICAL='https://www.youtube.com/watch?v=wsrvmNtWU4E'
QUERY={'title':'Whiskey In The Jar','artist':'Metallica','audio_reference_url':CANONICAL}
METADATA={'id':'wsrvmNtWU4E','title':'Metallica - Whiskey In The Jar (Official Music Video)',
          'channel_id':'UCv5emLGrYcQAmbpeFVlzjdg','availability':'public','duration':285}

def script(name):
    spec=importlib.util.spec_from_file_location(name,Path(__file__).parents[1]/'scripts'/f'{name}.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


def test_default_album_and_explicit_reference_have_distinct_cache_queries():
    plain=research_input({'title':QUERY['title'],'artist':QUERY['artist']})
    chosen=research_input({**QUERY,'audio_reference_url':LINK+'&list=ignored&t=30'})
    assert plain=={'title':QUERY['title'],'artist':QUERY['artist'],'recording':'Original album release'}
    assert chosen['recording']=='Supplied audio reference' and chosen['audio_reference_url']==CANONICAL
    assert reference_for(**chosen) is None
    assert reference.canonical_audio_url('https://youtu.be/wsrvmNtWU4E?si=tracking')==CANONICAL


@pytest.mark.parametrize('url',[
    'http://www.youtube.com/watch?v=wsrvmNtWU4E',
    'https://localhost/watch?v=wsrvmNtWU4E','https://youtube.com.evil.test/watch?v=wsrvmNtWU4E',
    'https://user:password@youtube.com/watch?v=wsrvmNtWU4E',
    'https://youtube.com:8443/watch?v=wsrvmNtWU4E',
    'https://youtube.com/playlist?list=whatever','https://youtube.com/watch?v=short',
    CANONICAL+'&v=anotherSong','\n'+LINK,None,
])
def test_untrusted_or_ambiguous_urls_are_rejected(url):
    with pytest.raises(StudioError):reference.canonical_audio_url(url)


def test_music_video_without_album_metadata_is_valid_but_does_not_invent_album():
    result=reference.explicit_identity(METADATA,QUERY)
    assert result['album']=='' and result['selection']=='user_url'
    assert result['identity_basis']=='video_title_and_requested_song'
    for changed in ({'artist':'Metal'}, {'title':'Different Song'}):
        with pytest.raises(StudioError,match='does not match'):
            reference.explicit_identity(METADATA,{**QUERY,**changed})


async def test_exact_video_is_downloaded_and_cached_with_identity_validation(tmp_path,monkeypatch):
    downloader=tmp_path/'downloader';downloader.touch()
    monkeypatch.setattr(reference,'DOWNLOADER',downloader)
    async def command(args,**kwargs):
        if '--dump-single-json' in args:return json.dumps(METADATA).encode()
        if args[0]=='ffprobe':return b'{"format":{"duration":"285.021"}}'
        assert args[-1]==CANONICAL
        Path(args[args.index('--output')+1]).write_bytes(b'audio fixture')
        return b''
    mocked=AsyncMock(side_effect=command);monkeypatch.setattr(reference,'command',mocked)
    audio,manifest=await reference.retrieve_explicit(QUERY,tmp_path)
    assert manifest['decoded_duration_seconds']==285.021 and manifest['album']==''
    assert manifest['requested_artist']=='Metallica' and audio.exists()
    assert await reference.retrieve_explicit(QUERY,tmp_path)==(audio,manifest)
    assert mocked.await_count==3
    with pytest.raises(StudioError,match='does not match'):
        await reference.retrieve_explicit({**QUERY,'artist':'Different'},tmp_path)


async def test_failed_supplied_url_never_selects_another_recording(tmp_path,monkeypatch):
    module=script('song_native_research')
    monkeypatch.setattr(reference,'retrieve_explicit',AsyncMock(side_effect=StudioError('Reference unavailable',422)))
    alternate=AsyncMock();monkeypatch.setattr(module,'provider_candidates',alternate)
    logs=[];runner=SimpleNamespace(job={'query':QUERY},folder=tmp_path,save=logs.append)
    with pytest.raises(StudioError,match='Reference unavailable'):
        await module.find_audio(runner,SimpleNamespace(),None)
    alternate.assert_not_called()
    assert any('supplied' in line.lower() for line in logs)


@pytest.mark.parametrize('music_fields', [False, True])
async def test_lookup_export_shows_title_mismatch(tmp_path, monkeypatch, music_fields):
    downloader = tmp_path/'downloader'
    downloader.touch()
    monkeypatch.setattr(reference, 'DOWNLOADER', downloader)
    url = 'https://www.youtube.com/watch?v=9DYPfItb2fk'
    query = {'title': 'Loney Boy', 'artist': 'The Black Keys',
             'audio_reference_url': url + '&si=tracking'}
    metadata = {**METADATA, 'id': '9DYPfItb2fk', 'title': 'The Black Keys - Lonely Boy',
                'http_headers': {'Cookie': 'private-cookie'},
                'formats': [{'url': 'https://example.com/?sig=signed-media'}]}
    if music_fields:
        metadata.update(track='Lonely Boy', artist='The Black Keys')
    lookup = AsyncMock(return_value=json.dumps(metadata).encode())
    monkeypatch.setattr(reference, 'command', lookup)
    with pytest.raises(StudioError, match='does not match the requested title'):
        await reference.retrieve_explicit(query, tmp_path/'reference')

    assert lookup.await_count == 1
    assert lookup.await_args.args[0][-3:] == ['--skip-download', '--dump-single-json', url]
    trace = export_job(tmp_path)['files']['reference/provider-lookup.json']
    assert trace['request']['url'] == url
    assert trace['request']['title'] == 'Loney Boy'
    assert trace['response']['title'] == 'The Black Keys - Lonely Boy'
    assert trace['identity_basis'] == ('provider_music_metadata' if music_fields else 'video_title_and_requested_song')
    assert trace['identity_matches'] == {'title': False, 'artist': True}
    assert trace['outcome'] == 'failed' and trace['stage'] == 'metadata_validation'
    for private in ('private-cookie', 'signed-media', 'http_headers', 'formats', 'tracking'):
        assert private not in json.dumps(trace)


async def test_lookup_export_preserves_request_when_provider_times_out(tmp_path, monkeypatch):
    downloader = tmp_path/'downloader'
    downloader.touch()
    monkeypatch.setattr(reference, 'DOWNLOADER', downloader)
    monkeypatch.setattr(reference, 'command', AsyncMock(side_effect=TimeoutError))
    with pytest.raises(TimeoutError):
        await reference.retrieve_explicit(QUERY, tmp_path/'reference')
    trace = export_job(tmp_path)['files']['reference/provider-lookup.json']
    assert trace['request']['url'] == CANONICAL
    assert trace['stage'] == 'metadata_lookup' and trace['error_type'] == 'TimeoutError'
    assert 'response' not in trace


async def test_downloader_distinguishes_missing_runtime_warning_from_video_failure():
    script = ("import sys; sys.stderr.write('No supported JavaScript runtime could be found.\\n"
              "Video unavailable. This video is not available\\n'); print('null'); sys.exit(1)")
    diagnostics = {}
    with pytest.raises(reference.ReferenceCommandError, match="unavailable to the Pi") as error:
        await reference.command([sys.executable, "-c", script], diagnostics=diagnostics)
    assert error.value.reason == "video_unavailable"
    assert diagnostics == {"exit_code": 1, "missing_js_runtime": True}


async def test_automatic_lookup_exports_provider_reason_without_raw_stderr(tmp_path, monkeypatch):
    downloader = tmp_path / "downloader"
    downloader.touch()
    monkeypatch.setattr(reference, "DOWNLOADER", downloader)
    monkeypatch.setattr(reference, "command", AsyncMock(side_effect=reference.ReferenceCommandError(
        "video_unavailable", "YouTube reports this video is unavailable to the Pi.")))
    spec = {"url": CANONICAL, "title": "Whiskey In The Jar", "artist": "Metallica", "album": "Garage Inc.",
            "channel_id": METADATA["channel_id"]}
    with pytest.raises(StudioError, match="unavailable to the Pi"):
        await reference.retrieve(spec, tmp_path / "reference", expected_duration=285)
    trace = export_job(tmp_path)["files"]["reference/provider-lookup.json"]
    assert trace["failure_reason"] == "video_unavailable"
    assert trace["stage"] == "metadata_lookup"
    assert trace["request"]["album"] == "Garage Inc."
    assert "response" not in trace and "stderr" not in trace


async def test_automatic_lookup_skips_failed_video_and_rejects_compilation(tmp_path, monkeypatch):
    module = script("song_native_research")
    artist = "Example Artist"
    title = "Example Song"
    album = "Example Album"
    first = {"url": CANONICAL, "title": title, "artist": artist, "album": album, "channel_id": "official"}
    compilation = {**first, "album": "Compilation", "url": "https://www.youtube.com/watch?v=aaaaaaaaaaa"}
    second = {**first, "url": "https://www.youtube.com/watch?v=bbbbbbbbbbb"}
    monkeypatch.setattr(module, "provider_candidates", AsyncMock(return_value=[first]))
    fake_retrieve = AsyncMock(side_effect=[reference.ReferenceCommandError(
        "video_unavailable", "YouTube reports this video is unavailable to the Pi."), ("fixture audio", second)])
    monkeypatch.setattr(reference, "retrieve", fake_retrieve)
    query = {"title": title, "artist": artist, "recording": "Original album release"}
    runner = SimpleNamespace(job={"query": query}, folder=tmp_path, save=lambda line: None,
                             playability=SimpleNamespace(transport=SimpleNamespace(JOBS=tmp_path)))
    response = {"status": "completed", "output": [{"type": "message", "content": [
        {"type": "output_text", "text": json.dumps({"references": [compilation, second]})}]}]}
    request = AsyncMock(return_value=response)
    audio = SimpleNamespace(save=lambda path, value: path.write_text(json.dumps(value)), native_request=request)
    song = {"recording": album + " (2001)", "duration_seconds": 219, "source_map": {"song": {}}}
    assert await module.find_audio(runner, audio, song) == ("fixture audio", second)
    assert [call.args[0] for call in fake_retrieve.await_args_list] == [first, second]
    prompt_data = json.loads(request.await_args.args[5]["input"])
    assert prompt_data["failed_downloads"] == [first["url"]]
    verdicts = export_job(tmp_path)["files"]["music-reference-attempts.json"]
    assert verdicts[compilation["url"]]["status"] == "edition_or_identity_mismatch"


async def test_provider_search_expands_album_query_after_compilation_hit(monkeypatch):
    module = script("song_native_research")
    title = "Example Song"
    artist = "Example Artist"
    album = "Example Album"
    compilation_id = "aaaaaaaaaaa"
    album_id = "bbbbbbbbbbb"
    def entry(key):
        return {"id": key, "title": title, "duration": 218}
    def available(name):
        return {"track": title, "artist": artist, "album": name, "duration": 218,
                "channel_id": "official", "channel_is_verified": True, "availability": "public"}
    responses = [{"entries": [entry(compilation_id)]}, available("Compilation"),
                 {"entries": [entry(compilation_id), entry(album_id)]}, available(album)]
    downloader = AsyncMock(side_effect=[json.dumps(x).encode() for x in responses])
    monkeypatch.setattr(reference, "command", downloader)
    runner = SimpleNamespace(job={"query": {"title": title, "artist": artist}})
    matches = await module.provider_candidates(runner, {"recording": album + " (2001)", "duration_seconds": 219})
    assert [item["album"] for item in matches] == ["Compilation", album]
    commands = [call.args[0][-1] for call in downloader.await_args_list]
    assert commands[2] == f"ytsearch14:{artist} {title} {album} 2001 provided to YouTube"
    assert len(commands) == 4


async def test_previous_pinned_official_album_upload_is_rechecked_for_automatic_lookup(tmp_path, monkeypatch):
    module = script("song_native_research")
    query = {"title": "Fixture", "artist": "Artist", "recording": "Original album release"}
    manifest = {"url": CANONICAL, "title": "Fixture", "artist": "Artist", "album": "Album", "channel_id": "channel",
                "selection": "user_url", "identity_basis": "provider_music_metadata", "decoded_duration_seconds": 218}
    prior = tmp_path / "prior" / "reference"
    prior.mkdir(parents=True)
    (prior.parent / "job.json").write_text(json.dumps({"query": {**query, "audio_reference_url": CANONICAL}}))
    (prior / "reference-manifest.json").write_text(json.dumps(manifest))
    job = tmp_path / "new"
    job.mkdir()
    runner = SimpleNamespace(job={"query": query}, folder=job, save=lambda line: None,
                             playability=SimpleNamespace(transport=SimpleNamespace(JOBS=tmp_path)))
    audio = SimpleNamespace(save=lambda path, data: path.write_text(json.dumps(data)), native_request=AsyncMock())
    retrieve = AsyncMock(return_value=("fixture audio", manifest))
    monkeypatch.setattr(reference, "retrieve", retrieve)
    discover = AsyncMock()
    monkeypatch.setattr(module, "provider_candidates", discover)
    assert await module.find_audio(runner, audio, {"recording": "Album (2001)", "duration_seconds": 219}) == (
        "fixture audio", manifest)
    assert retrieve.await_args.args[0]["channel_id"] is None
    assert retrieve.await_args.kwargs == {"resolve_channel": True, "expected_duration": 219}
    discover.assert_not_awaited()
    audio.native_request.assert_not_awaited()


async def test_video_uses_sourced_text_but_discards_album_timestamps(tmp_path,monkeypatch):
    module=script('song_reconcile_metadata')
    source=source_map();source['song'].update(title=QUERY['title'],artist=QUERY['artist'],duration_seconds=305)
    value=to_song(source)
    rows=[{'text':'Fixture phrase','start_seconds':70},{'text':'Fixture repeat','start_seconds':90}]
    lookup=AsyncMock(return_value=[{'artist':'Metallica','title':'Whiskey In The Jar','duration_seconds':305,
        'url':'https://example.com/lyrics','rows':rows}])
    monkeypatch.setattr(module,'search_lyrics',lookup)
    runner=SimpleNamespace(job={'query':QUERY},folder=tmp_path,save=lambda line:None)
    audio=SimpleNamespace(save=lambda path,data:path.write_text(json.dumps(data)),native_request=AsyncMock())
    manifest={**reference.explicit_identity(METADATA,QUERY),'decoded_duration_seconds':285.021}
    await module.run(runner,audio,value,manifest)
    assert value['duration_seconds']==285.021 and value['cloud_form_required']
    assert value['lyric_candidate_requires_audio_match']
    lyrics=value['unplaced_lyrics']
    assert len(lyrics)==2 and all(r['start_seconds'] is None and r['cue_bar'] is None for r in lyrics)
    assert [r['start_seconds'] for r in rows]==[70,90]
    assert not value['arrangement']['sections'][0]['lyrics']
    assert 'user-selected reference' in value['recording']
    audio.native_request.assert_not_called()


async def test_lookup_prompt_pins_selected_recording(monkeypatch):
    from studio.song_lookup import lookup_song
    source=source_map();source['song'].update(title=QUERY['title'],artist=QUERY['artist'])
    monkeypatch.setattr('studio.song_lookup.search_lyrics',AsyncMock(return_value=[]))
    request=AsyncMock(return_value={'status':'completed','output':[{'type':'message','content':[
        {'type':'output_text','text':json.dumps(source)}]}]})
    await lookup_song('fixture-key',QUERY,request,reference=METADATA)
    payload=request.await_args.args[3]
    assert CANONICAL in payload['input'] and METADATA['title'] in payload['input']
    assert 'precedence' in payload['instructions']
