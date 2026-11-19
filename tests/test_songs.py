import asyncio
import copy
import json
import os
from pathlib import Path
import subprocess
import wave

import pytest

from studio.edits import EditConflict
from studio.engine import Engine
from studio.service import Studio
from studio.song_map import to_song
from studio.songs import count_in, issues, check_record
from studio.storage import StudioError


def song():
    return {"id": "song-one", "title": "Example", "artist": "Rehearsal", "recording": "Practice map", "bpm": 158,
            "key": "D", "meter": "4/4", "pulse": "dotted", "arrangement": {"sections": [
                {"id": "intro", "name": "Intro", "spoken_label": "", "bars": 8, "bpm": None, "meter": None, "lyrics": []},
                {"id": "verse", "name": "Verse 1", "spoken_label": "Verse one", "bars": 16, "bpm": None, "meter": None, "lyrics": []},
                {"id": "bridge", "name": "Bridge", "spoken_label": "", "bars": 2, "bpm": 138, "meter": "3/4", "lyrics": []},
                {"id": "outro", "name": "Outro", "spoken_label": "", "bars": 4, "bpm": None, "meter": None, "lyrics": []}], "cues": []}}


def source_map():
    return {"song": {"title": "Source", "artist": "Artist", "recording": "Version", "duration_seconds": None,
                     "bpm": None, "key": None, "time_signature": None, "first_downbeat_seconds": None},
            "sections": [{"name": "Intro", "start_seconds": None, "end_seconds": None, "start_bar": None,
                          "end_bar": None, "bar_count": None, "lyrics": [], "chords": []}], "timing_changes": [],
            "sources": [{"description": "Source", "url": "https://example.com"}], "verification_notes": ["No audio was analyzed."]}


async def test_caroline_timed_cues_without_text_survive_research_and_save(config, fake_engine):
    from unittest.mock import AsyncMock
    from studio.song_lookup import lookup_song

    timestamps = [
        55.56, 58.99, 61.89, 65.07, 68.22, 71.75, 74.57, 77.42, 80.93, 84.10,
        87.23, 88.93, 90.34, 93.51, 99.71, 103.32, 106.10, 108.97, 112.24, 115.65,
        118.22, 121.31, 125.00, 128.22, 131.30, 132.94, 134.59, 137.78, 168.11,
        171.81, 174.56, 177.56, 181.28, 184.36, 187.41, 189.09, 190.75, 193.93,
    ]
    plan = [
        ("Intro", 36, []),
        ("Verse 1", 8, [37, 39, 41, 43]),
        ("Verse 2", 8, [45, 47, 49, 51]),
        ("Chorus 1", 12, [53, 55, 57, 58, 59, 61]),
        ("Verse 3", 8, [65, 67, 69, 71]),
        ("Verse 4", 8, [73, 75, 77, 79]),
        ("Chorus 2", 12, [81, 83, 85, 86, 87, 89]),
        ("Guitar solo and turnaround", 16, []),
        ("Verse 5", 8, [109, 111, 113, 115]),
        ("Chorus 3", 12, [117, 119, 121, 122, 123, 125]),
        ("Outro", 36, []),
    ]
    source = source_map()
    source["song"].update(title="Caroline", artist="Status Quo", recording="Hello! (1973)",
                          duration_seconds=256, bpm=154, key="F major", time_signature="4/4")
    source["sections"] = []
    next_bar, next_line = 1, 1
    for name, count, cue_bars in plan:
        lyrics = []
        for cue_bar in cue_bars:
            lyrics.append({"line_number": next_line, "text": None, "start_seconds": timestamps[next_line-1],
                           "end_seconds": None, "cue_bar": cue_bar, "start_bar": None, "start_beat": None})
            next_line += 1
        source["sections"].append({"name": name, "bar_count": count, "start_bar": next_bar,
                                   "end_bar": next_bar+count-1, "start_seconds": round((next_bar-1)*240/154, 1),
                                   "end_seconds": min(256, round((next_bar+count-1)*240/154, 1)), "lyrics": lyrics, "chords": []})
        next_bar += count

    provider = AsyncMock(return_value={"status": "completed", "output": [{"type": "message", "content": [
        {"type": "output_text", "text": json.dumps(source)},
    ]}]})
    result = await lookup_song("test-only-key", {**source["song"], "model": "gpt-6.1-sol"}, provider)
    request = provider.call_args.args[3]
    lyric_schema = request["text"]["format"]["schema"]["properties"]["sections"]["items"]["properties"]["lyrics"]["items"]
    assert lyric_schema["properties"]["text"]["type"] == ["string", "null"]
    assert {"line_number", "cue_bar"} <= set(lyric_schema["required"])
    assert "preserve the row" in request["instructions"]
    assert result["source_map"] == source

    studio = Studio(config, fake_engine)
    original = studio.songs.read()
    await studio.command("songs", {"action": "save", "revision": original["revision"], "songs": [result["song"]]})
    saved = Studio(config, fake_engine).songs.read()["songs"][0]
    sections = saved["arrangement"]["sections"]
    assert [section["lyrics"] for section in sections] == [section["lyrics"] for section in source["sections"]]
    rows = [line for section in sections for line in section["lyrics"]]
    assert [line["line_number"] for line in rows] == list(range(1, 39))
    assert [line["start_seconds"] for line in rows] == timestamps
    assert all(line["text"] is None for line in rows)
    assert sections[1]["lyrics"][0]["start_seconds"] < sections[1]["start_seconds"]


def test_legacy_import_accepts_lyric_line_without_cue_metadata():
    source = source_map()
    source["sections"][0]["lyrics"] = [
        {"text": "Example", "start_seconds": 0, "end_seconds": None, "start_bar": 1, "start_beat": 1},
    ]
    converted = to_song(source)
    assert check_record(converted)["arrangement"]["sections"][0]["lyrics"] == source["sections"][0]["lyrics"]


def test_count_in_saved_and_legacy_labels():
    for value in ("off", "Off", "0", 0, "none"): assert count_in(value) == 0
    for n in (1, 2, 4):
        for value in (n, str(n), f"{n} bar", f"{n} bars", f"{n} bars count-in", f"Count-in {n} bars"):
            assert count_in(value) == n
    for value in (True, 3, "8 bars", [], "bad"):
        with pytest.raises(StudioError): count_in(value)


def test_whole_arrangement_validation_and_reorder_references():
    value = song()
    value["arrangement"]["cues"] = [{"id": "cue", "section_id": "verse", "bar": 16, "text": "Last four"}]
    assert not issues(check_record(value))
    value["arrangement"]["sections"].reverse()
    assert not issues(value)
    next(s for s in value["arrangement"]["sections"] if s["id"] == "verse")["bars"] = 4
    assert "outside" in " ".join(issues(value))
    value["arrangement"]["sections"][0]["bars"] = 1.5
    assert "whole-bar" in " ".join(issues(value))
    assert len(value["arrangement"]["sections"]) == 4


def test_source_conflicts_and_tempo_change_materialization():
    source = source_map()
    source["song"].update(bpm=120, time_signature="4/4")
    source["sections"][0].update(start_bar=1, end_bar=9, bar_count=8)
    source["sections"].append({**copy.deepcopy(source["sections"][0]), "name": "Verse", "start_bar": 9, "end_bar": 16})
    source["timing_changes"] = [{"start_bar": 9, "start_seconds": None, "bpm": 130, "time_signature": "3/4", "description": "Change"}]
    converted = to_song(source)
    assert converted["unresolved_structure"] and "conflicting" in " ".join(issues(converted))
    assert converted["arrangement"]["sections"][1]["bpm"] == 130
    assert converted["arrangement"]["sections"][1]["meter"] == "3/4"
    assert converted["source_map"] == source


async def test_prepared_snapshot_is_immutable_and_tokens_expire(config, fake_engine):
    studio = Studio(config, fake_engine); value = song()
    ready = await studio.songs.prepare({"song": value, "options": {"voice": False}})
    value["arrangement"]["sections"][0]["bars"] = 99
    prepared = studio.songs.prepared[ready["token"]]
    assert prepared["song"]["arrangement"]["sections"][0]["bars"] == 8
    assert prepared["timeline"]["sections"][0]["bars"] == 8
    prepared["expires"] = 0
    with pytest.raises(StudioError, match="Prepare"):
        await studio.command("songs", {"action": "start", "token": ready["token"]})


async def test_transport_recovery_retires_delayed_starts(config, fake_engine):
    studio = Studio(config, fake_engine)
    ready = await studio.songs.prepare({"song": song(), "options": {"voice": False}})
    reference_request_id = "3a524909-1533-4093-9fea-82ec8482148b"
    recovered = await studio.command("songs", {"action": "transport-recover",
        "token": ready["token"], "reference_request_id": reference_request_id})
    assert recovered["state"] == "idle"
    with pytest.raises(StudioError, match="Prepare"):
        await studio.command("songs", {"action": "start", "token": ready["token"]})
    with pytest.raises(StudioError, match="already handled"):
        await studio.command("songs", {"action": "reference-start", "request_id": reference_request_id,
                                      "song": song(), "accept_unverified": True})
    assert not any(command in ("song-start", "play") for command, _ in fake_engine.calls)


async def test_save_recovery_recognises_normalised_song(config, fake_engine):
    studio = Studio(config, fake_engine)
    original = song()
    original["arrangement"]["sections"][1]["lyrics"] = [
        {"text": "Fixture line", "start_bar": 1, "start_beat": 1}
    ]
    library = await studio.command("songs", {"action": "save",
        "revision": studio.songs.read()["revision"], "songs": [original]})
    draft = copy.deepcopy(library["songs"][0])
    draft["arrangement"]["sections"][0]["bars"] = 12
    request = {"action": "save-recover", "song": draft, "original": library["songs"][0]}
    assert (await studio.command("songs", request))["saved"] is False
    saved = await studio.command("songs", {"action": "save", "revision": library["revision"],
                                           "songs": [copy.deepcopy(draft)]})
    recovered = await studio.command("songs", request)
    assert recovered["saved"] is True
    assert recovered["library"]["revision"] == saved["revision"]


async def test_persistence_invalid_source_conflicts_and_backups(config, fake_engine):
    studio = Studio(config, fake_engine)
    source = source_map()
    converted = to_song(source)
    assert converted["bpm"] is None and converted["arrangement"]["sections"][0]["bars"] is None
    original = studio.songs.read()
    saved = await studio.command("songs", {"action": "save", "revision": original["revision"], "songs": [converted, song()]})
    assert saved["issues"][converted["id"]]
    with pytest.raises(StudioError, match="Cannot start"):
        await studio.command("songs", {"action": "prepare", "song": converted, "options": {"voice": False}})
    assert studio.songs.read()["songs"][0]["source_map"] == source
    restored = Studio(config, fake_engine).songs.read()
    assert restored["songs"] == saved["songs"]
    with pytest.raises(EditConflict):
        await studio.command("songs", {"action": "save", "revision": original["revision"], "songs": []})
    imported = await studio.command("songs", {"action": "import", "document": {"version": 1, "songs": restored["songs"]}})
    assert imported["songs"] == saved["songs"]
    files, _ = studio.backups.inventory()
    assert ".songs.json" in files and "..songs.history.json" in files
    undone = await studio.command("songs", {"action": "undo", "revision": saved["revision"]})
    assert undone["songs"] == []
    redone = await studio.command("songs", {"action": "redo", "revision": undone["revision"]})
    assert redone["songs"] == saved["songs"]


async def plan_for(config, fake_engine, value=None, **options):
    studio = Studio(config, fake_engine)
    prepared = await studio.songs.prepare({"song": value or song(), "options": {"voice": False, **options}})
    return studio.songs.prepared[prepared["token"]]["timeline"]


@pytest.fixture(scope="module")
def clock_program(tmp_path_factory):
    if os.name != "posix": pytest.skip("Native timeline compiler runs on Linux")
    root = tmp_path_factory.mktemp("song-clock")
    source = root/"clock.cpp"
    source.write_text('''#include "song_timeline.h"
#include <iostream>
int main() {
 try {
  nlohmann::json input; std::cin >> input;
  SongTimeline clock(input["plan"],48000);
  nlohmann::json result=nlohmann::json::array();
  for (int i=0; i<=input.value("advances",0); ++i) {
   auto p=clock.position(clock.current.frame); p["frame"]=clock.current.frame;
   p["phrase"]=clock.current.phrase;
   result.push_back(p);
   int delta = input.value("delta_at",-1)==i ? input.value("delta",0) : 0;
   clock.advance(delta);
  }
  if (input.contains("positions")) {
   result=nlohmann::json::array();
   for (uint64_t frame : input["positions"]) result.push_back(clock.position(frame));
  }
  std::cout << result;
 } catch (const std::exception& e) { std::cerr << e.what(); return 1; }
}''')
    target = root/"clock"
    subprocess.run(["g++", "-std=c++17", "-I", str(Path("engine").resolve()), str(source), "-o", str(target)], check=True)
    def run(plan, **kwargs):
        result = subprocess.run([target], input=json.dumps({"plan": plan, **kwargs}), capture_output=True, text=True, check=True)
        return json.loads(result.stdout)
    return run


@pytest.mark.parametrize("count", ["off", "1", "2", "4"])
async def test_example_announcements_transitions_completion(config, fake_engine, clock_program, count):
    plan = await plan_for(config, fake_engine, count_in=count)
    rows = clock_program(plan, advances=150)
    starts = [r for r in rows if r["beat"] == 1]
    counts = [r for r in starts if r["phase"] == "count-in"]
    assert len(counts) == count_in(count)
    if counts:
        assert all(not c["phrase"] for c in counts[:-1]) and counts[-1]["phrase"] == "Intro"
    bars = {r["song_bar"]: r for r in starts if r["phase"] == "song"}
    assert bars[1]["section_name"] == "Intro" and bars[1]["phrase"] == ""
    assert bars[8]["phrase"] == "Verse one" and bars[8]["bpm"] == 158
    assert bars[9]["section_bar"] == 1 and bars[24]["phrase"] == "Bridge"
    assert bars[24]["meter"] == "4/4" and bars[25]["meter"] == "3/4" and bars[25]["bpm"] == 138
    assert bars[27]["meter"] == "4/4" and bars[27]["bpm"] == 158
    complete = next(r for r in starts if r["phase"] == "completed")
    assert complete["bpm"] == 158 and complete["meter"] == "4/4" and not complete["phrase"]
    assert abs(bars[9]["frame"]-(count_in(count)+8)*4*48000*60/158) <= .5


async def test_one_bar_custom_cue_opening_override_and_offsets(config, fake_engine, clock_program):
    value = song()
    for s in value["arrangement"]["sections"]: s["bars"] = 1; s["name"] = "Repeated"
    value["arrangement"]["sections"][0].update(bpm=90, meter="3/4")
    value["arrangement"]["cues"] = [{"id": "custom", "section_id": "intro", "bar": 1, "text": "Custom wins"}]
    plan = await plan_for(config, fake_engine, value, count_in="1")
    rows = clock_program(plan, advances=21, delta_at=2, delta=1)
    assert rows[0]["bpm"] == 90 and rows[0]["meter"] == "3/4"
    first = next(r for r in rows if r["song_bar"] == 1)
    assert first["phrase"] == "Custom wins" and first["bpm"] == 91
    second = next(r for r in rows if r["song_bar"] == 2)
    assert second["bpm"] == 159 and second["offset"] == 1
    assert value["bpm"] == 158 and plan["sections"][0]["bpm"] == 90
    assert clock_program(plan)[0]["offset"] == 0


async def test_capture_nearest_bar_ties_forward(config, fake_engine, clock_program):
    value = song(); value["bpm"] = 120; value["arrangement"] = None
    plan = await plan_for(config, fake_engine, value, count_in="off")
    plan["capture"] = True
    positions = clock_program(plan, positions=[0, 47999, 48000, 48001, 95999])
    assert [p["nearest_bar"] for p in positions] == [1, 1, 2, 2, 2]


class CaptureEngine:
    def __init__(self): self.mode = "idle"; self.bar = 1; self.run = ""
    async def call(self, action, **values):
        if action == "song-start": self.mode = "songs"; self.run = values["run_id"]
        if action == "stop": self.mode = "idle"
        return {"ok": True, "mode": self.mode, "error": "", "frames": 0, "song_run_id": self.run,
                "song_position": {"phase": "song", "nearest_bar": self.bar}}


async def test_capture_undo_finish_cancel_and_stale_commands(config, monkeypatch):
    from dataclasses import replace
    from unittest.mock import AsyncMock
    config = replace(config, mixer_ip="127.0.0.1")
    engine = CaptureEngine(); studio = Studio(config, engine); value = song()
    monkeypatch.setattr(studio, "_click_operation", AsyncMock())
    original = copy.deepcopy(value)
    async def begin(capture=True):
        ready = await studio.command("songs", {"action": "prepare", "song": value, "capture": capture, "options": {"voice": False}})
        return await studio.command("songs", {"action": "start", "token": ready["token"]})
    session = await begin()
    async def mark(action="mark", **extra):
        return await studio.command("songs", {"action": action, "run_id": session["run_id"], "capture_key": session["capture_key"], **extra})
    assert (await mark())["boundaries"] == [1]
    engine.bar = 9
    assert (await mark())["boundaries"] == [1, 9]
    assert (await mark())["boundaries"] == [1, 9]
    assert (await mark("undo-mark"))["boundaries"] == [1]
    await mark(); engine.bar = 25
    finished = await mark("finish")
    assert [s["bars"] for s in finished["arrangement"]["sections"]] == [8, 16]
    assert value == original and studio.songs.read()["songs"] == []
    old = session; session = await begin()
    for action in ("stop", "nudge", "mark"):
        with pytest.raises(StudioError, match="ended"):
            await studio.command("songs", {"action": action, "run_id": old["run_id"], "delta": 1})
    with pytest.raises(StudioError, match="steady"):
        await studio.command("songs", {"action": "nudge", "run_id": session["run_id"], "delta": 1})
    await mark("stop")
    assert value == original and studio.state == "idle"


@pytest.mark.parametrize("route,channel", [("left", 16), ("right", 17), ("mono", None)])
async def test_native_usb_routing_stop_restart_and_missing_speech(config, fake_engine, native_process, route, channel):
    plan = await plan_for(config, fake_engine, count_in="off", route=route)
    engine = Engine(config.socket)
    plan["clips"] = {"Intro": "/does-not-exist.wav"}
    await engine.call("song-start", rate=48000, run_id="one", **plan)
    await asyncio.sleep(.12)
    status = await engine.call("status")
    assert status["mode"] == "songs" and status["song_position"]["phase"] == "song"
    assert not any(status["peak_hold"][:16])
    if channel is not None:
        assert status["peak_hold"][channel] > 0 and status["peak_hold"][33-channel] == 0
    else: assert status["peak_hold"][16] == status["peak_hold"][17] > 0
    assert status["song_position"]["omitted_cues"] == 1
    await engine.call("stop")
    await engine.call("song-start", rate=48000, run_id="two", **plan)
    with pytest.raises(StudioError, match="Stale"):
        await engine.call("song-nudge", run_id="one", delta=1)
    assert (await engine.call("status"))["song_position"]["offset"] == 0
    await engine.call("stop")


async def test_voice_too_long_omitted_and_preview_finishes(config, fake_engine, native_process, tmp_path):
    value = song(); value["bpm"] = 300
    plan = await plan_for(config, fake_engine, value, count_in="1", click=False)
    path = tmp_path/"voice.wav"
    with wave.open(str(path), "wb") as audio:
        audio.setparams((1, 2, 48000, 0, "NONE", "not compressed")); audio.writeframes(b"\x00\x20"*48000)
    plan["clips"] = {"Intro": str(path)}; plan["preview"] = True
    engine = Engine(config.socket)
    await engine.call("song-start", rate=48000, run_id="preview", **plan)
    await asyncio.sleep(.1)
    status = await engine.call("status")
    assert status["song_position"]["omitted_cues"] == 1 and not any(status["peak_hold"])
    await asyncio.sleep(.85)
    assert (await engine.call("status"))["mode"] == "idle"


async def test_prepared_voice_starts_with_click_timeline_without_numbers(config, fake_engine, native_process, tmp_path):
    value = song(); value["bpm"] = 300
    plan = await plan_for(config, fake_engine, value, count_in="1", click=False)
    # The test supplies its own speech files instead of running the synthesizer.
    plan["voice_volume"] = 1
    import struct
    for name, duration, sample in (("Intro", .3, 3276), ("2", .1, 16384)):
        path = tmp_path/(name+".wav")
        with wave.open(str(path), "wb") as audio:
            audio.setparams((1,2,48000,0,"NONE","not compressed"))
            audio.writeframes(struct.pack("<h", sample)*int(48000*duration))
        plan["clips"][name] = str(path)
    engine = Engine(config.socket)
    await engine.call("song-start", rate=48000, run_id="voice-placement", **plan)
    await asyncio.sleep(.65)
    status = await engine.call("status")
    # The name starts at frame zero and covers beat two. A spoken "two" would
    # create a .325 peak; automatic numbers must never be played.
    assert .06 < status["peak_hold"][16] < .07
    assert status["peak_hold"][16] == status["peak_hold"][17]
    assert not any(status["peak_hold"][:16])
    await engine.call("stop")

@pytest.mark.parametrize('preview', [False, True])
async def test_bypass_section_bpm_preserves_saved_values(config, fake_engine, preview):
    studio = Studio(config, fake_engine)
    value = song()
    value['arrangement']['sections'][0]['bpm'] = 90
    original = copy.deepcopy(value)
    for bypass in (True, False, True, False):
        result = await studio.songs.prepare({'song': value, 'preview': preview,
            'options': {'voice': False, 'bypass_section_bpm': bypass}})
        prepared = studio.songs.prepared[result['token']]
        sections = prepared['timeline']['sections']
        expected = [158]*4 if bypass else [90,158,138,158]
        assert [s['bpm'] for s in sections] == (expected[:1] if preview else expected)
        if not preview:
            assert sections[2]['meter'] == '3/4'
            assert [s['bars'] for s in sections] == [8,16,2,4]
        assert prepared['song'] == original
        assert value == original

@pytest.mark.parametrize('options', [
    {'bypass_section_bpm': 'yes'},
    {'bypass_section_bpm': True, 'reference': True},
])
async def test_invalid_bypass_options(config, fake_engine, options):
    with pytest.raises(StudioError):
        await Studio(config, fake_engine).songs.prepare({'song': song(), 'options': options})

async def test_bypass_requires_valid_default_and_blocks_reference(config, fake_engine):
    studio = Studio(config, fake_engine)
    value = song()
    value['bpm'] = None
    with pytest.raises(StudioError, match='base tempo'):
        await studio.songs.prepare({'song': value, 'options': {'bypass_section_bpm': True}})
    with pytest.raises(StudioError, match='Turn off section BPM bypass'):
        await studio.songs.reference.command({'action':'reference-start', 'options':{'bypass_section_bpm':True}})

async def test_bypass_native_nudge_meter_cue_and_restart(config, fake_engine, clock_program):
    value = song()
    for section in value['arrangement']['sections']: section['bars'] = 1
    value['arrangement']['sections'][0].update(bpm=90, meter='3/4')
    value['arrangement']['cues'] = [{'id':'c', 'section_id':'intro', 'bar':1, 'text':'Custom'}]
    plan = await plan_for(config, fake_engine, value, count_in='1', bypass_section_bpm=True)
    rows = clock_program(plan, advances=21, delta_at=2, delta=1)
    assert rows[0]['bpm'] == 158
    song_rows = [r for r in rows if r['phase'] == 'song']
    assert all(r['bpm'] == 159 for r in song_rows)
    assert song_rows[0]['phrase'] == 'Custom'
    assert next(r for r in song_rows if r['song_bar']==3)['meter'] == '3/4'
    assert clock_program(plan)[0]['offset'] == 0
    restored = await plan_for(config, fake_engine, value, count_in='1')
    assert clock_program(restored)[0]['bpm'] == 90
