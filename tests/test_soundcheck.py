import asyncio
import copy
from dataclasses import replace

import pytest

from studio import service
from studio.engine import Engine
from studio.service import Studio
from studio.storage import StudioError, read_json
from studio.routing import profile, RoutingFailure
from test_service import record


async def test_return_live_accepts_previous_release_snapshot(config, fake_engine, fake_mixer, monkeypatch):
    from studio.storage import atomic_json
    original = {"device": "Test", "values": profile("recording")}
    atomic_json(config.routing_backup, original)
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), fake_engine)
    fake_mixer["values"] = profile("playback")
    studio._routing_result(fake_mixer)
    assert studio.snapshot()["soundcheck"]["return_available"]
    monkeypatch.setattr(service, "read_routing", lambda ip: copy.deepcopy(fake_mixer))
    await studio.command("return-live", {})
    assert fake_mixer["values"] == original["values"]
    assert not studio.snapshot()["soundcheck"]["return_available"]


async def test_return_live_restores_current_inputs_after_restart_and_preserves_usb(config, fake_engine, fake_mixer, monkeypatch):
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), fake_engine)
    await record(studio)
    fake_mixer["values"]["/ch/01/config/insrc"] = 3
    original = copy.deepcopy(fake_mixer["values"])
    await studio.command("play", {})
    assert studio.snapshot()["soundcheck"]["active"]
    assert read_json(studio.live_path)["values"] == original
    restarted = Studio(studio.config, fake_engine)
    # Changes to USB sends made during soundcheck are not overwritten by Return Live.
    fake_mixer["values"]["/routing/usb/01/src"] = 4
    monkeypatch.setattr(service, "read_routing", lambda ip: copy.deepcopy(fake_mixer))
    await restarted.command("return-live", {})
    assert fake_engine.mode == "idle"
    assert not restarted.snapshot()["soundcheck"]["active"]
    assert fake_mixer["values"]["/ch/01/config/insrc"] == 3
    assert fake_mixer["values"]["/ch/01/preamp/rtnsw"] == 0
    assert fake_mixer["values"]["/routing/usb/01/src"] == 4
    assert read_json(studio.live_path) is None


async def test_failed_return_live_keeps_durable_recovery(config, fake_engine, fake_mixer, monkeypatch):
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), fake_engine)
    await record(studio)
    await studio.command("play", {})
    before = read_json(studio.live_path)
    monkeypatch.setattr(service, "read_routing", lambda ip: copy.deepcopy(fake_mixer))
    def fail(*args):
        raise RoutingFailure("Verification failed")
    monkeypatch.setattr(service, "apply_routing", fail)
    with pytest.raises(StudioError, match="Verification"):
        await studio.command("return-live", {})
    assert fake_engine.mode == "idle"
    assert studio.routing["mode"] == "unknown"
    assert read_json(studio.live_path) == before


async def test_annotations_and_loop_validate_generation_and_time(config, fake_engine):
    studio = Studio(config, fake_engine)
    await record(studio)
    detail = studio.take_detail(**studio.loaded)
    data = {**studio.loaded, "generation": detail["generation"], "annotations": {"revision": detail["annotations"]["revision"],"notes": "Verse", "markers": [{"name": "Intro", "seconds": .02}], "favourite": True}}
    await studio.command("play", {"seconds": .01, "loop": {"enabled": True, "start": .01, "end": .09}})
    await studio.command("annotations", data)
    assert studio.take_detail(**studio.loaded)["annotations"]["markers"][0]["name"] == "Intro"
    with pytest.raises(StudioError):
        await studio.command("annotations", {**data, "generation": "old"})
    with pytest.raises(StudioError):
        await studio.command("loop", {"enabled": True, "start": .09, "end": .02})
    await studio.command("loop", {"enabled": False, "start": 0, "end": .1})
    assert not studio.playback_loop["enabled"]


async def test_native_loop_and_waveform(config, native_process):
    studio = Studio(config, Engine(config.socket))
    await studio.command("arm", {"session": "Loop test", "mode": "new", "channels": [{"input": 1, "name": "Voice"}, {"input": 18, "name": "Aux"}]})
    await studio.command("start", {})
    await asyncio.sleep(.5)
    await studio.command("stop", {})

    peaks = await studio.command("waveform", studio.loaded)
    assert [c["input"] for c in peaks["channels"]] == [1, 18]
    assert all(0 < max(c["peaks"]) < 1 and len(c["peaks"]) <= 1600 for c in peaks["channels"])
    await studio.command("play", {"seconds": .1, "loop": {"enabled": True, "start": .1, "end": .25}})
    await asyncio.sleep(.9)
    state = await studio.engine.call("status")
    assert state["mode"] == "playing" and state["xruns"] == 0
    assert .1 <= state["seconds"] <= .25
    await studio.command("pause", {})
    await studio.command("seek", {"seconds": .15})
    await studio.command("play", {})
    await studio.command("loop", {"enabled": False, "start": .1, "end": .25})
    await asyncio.sleep(.6)
    assert (await studio.engine.call("status"))["mode"] == "idle"
    await studio.command("stop", {})


async def test_marker_sections_persist_edit_and_keep_legacy_points(config, fake_engine):
    studio = Studio(config, fake_engine)
    await record(studio)
    detail = studio.take_detail(**studio.loaded)
    data = {**studio.loaded, "generation": detail["generation"], "annotations": {"revision": detail["annotations"]["revision"],
        "notes": "Keep this note", "favourite": True,
        "markers": [{"name": "Section", "seconds": .02, "end_seconds": .09},
                    {"name": "Old point", "seconds": .01}]}}
    await studio.command("play", {})
    await studio.command("annotations", data)
    saved = studio.take_detail(**studio.loaded)["annotations"]
    assert saved["markers"] == [data["annotations"]["markers"][1], data["annotations"]["markers"][0]]
    saved["markers"][0]["end_seconds"] = .08
    saved = await studio.command("annotations", {**data, "annotations": saved})
    restarted = Studio(config, fake_engine)
    assert restarted.take_detail(**studio.loaded)["annotations"] == saved
    assert saved["notes"] == "Keep this note" and saved["favourite"]
    await studio.command("loop", {"enabled": True, "start": saved["markers"][0]["seconds"], "end": saved["markers"][0]["end_seconds"]})
    assert fake_engine.calls[-1] == ("loop", {"enabled": True, "start": .01, "end": .08})
    await studio.command("stop", {})


@pytest.mark.parametrize("end", [0, .02, -.1, .10001, float("nan"), float("inf"), True, "0.05", None])
async def test_invalid_marker_end_preserves_annotations(config, fake_engine, end):
    studio = Studio(config, fake_engine)
    await record(studio)
    detail = studio.take_detail(**studio.loaded)
    data = {**studio.loaded, "generation": detail["generation"], "annotations": {"revision": detail["annotations"]["revision"],
        "markers": [{"name": "Valid", "seconds": 0, "end_seconds": .1}]}}
    await studio.command("annotations", data)
    original = studio.take_detail(**studio.loaded)["annotations"]
    with pytest.raises(StudioError, match="Marker end"):
        await studio.command("annotations", {**data, "annotations": {"markers": [{"name": "Bad", "seconds": .02, "end_seconds": end}]}})
    assert studio.take_detail(**studio.loaded)["annotations"] == original


async def test_section_switch_is_one_engine_command(config, fake_engine):
    studio = Studio(config, fake_engine)
    await record(studio)
    await studio.command("play", {})
    before = len(fake_engine.calls)
    await studio.command("loop", {"enabled": True, "start": .02, "end": .09, "restart": True})
    assert fake_engine.calls[before:] == [("loop", {"enabled": True, "start": .02, "end": .09, "restart": True})]
    saved = studio.playback_loop.copy()
    for restart in ("true", 1, None):
        with pytest.raises(StudioError):
            await studio.command("loop", {**saved, "restart": restart})
    with pytest.raises(StudioError):
        await studio.command("loop", {**saved, "enabled": False, "restart": True})
    assert studio.playback_loop == saved


async def test_native_repeated_section_switches_and_paused_jump(config, fake_engine, native_process):
    # Long enough that old queued audio would be obvious after a distant jump.
    fake_engine.frames = 96000
    studio = Studio(config, fake_engine)
    await record(studio)
    studio.engine = Engine(config.socket)
    await studio.command("play", {"loop": {"enabled": True, "start": .1, "end": .4}})
    try:
        for start in (1.4, .2, .8, .8, .1, 1.5, .5, 1.2):
            begin = asyncio.get_running_loop().time()
            await asyncio.wait_for(studio.command("loop", {"enabled": True, "start": start, "end": start+.3, "restart": True}), .5)
            for _ in range(20):
                state = await studio.engine.call("status")
                if start <= state["seconds"] < start+.05:
                    break
                await asyncio.sleep(.01)
            assert asyncio.get_running_loop().time()-begin < .5
            assert state["mode"] == "playing" and start <= state["seconds"] < start+.05
            await asyncio.sleep(.08)
            advanced = await studio.engine.call("status")
            assert advanced["seconds"] != state["seconds"]
            assert start <= advanced["seconds"] <= start+.3
            assert advanced["xruns"] == 0 and not advanced["error"]
        await studio.command("pause", {})
        await studio.command("loop", {"enabled": True, "start": .6, "end": .9, "restart": True})
        await asyncio.sleep(.06)
        state = await studio.engine.call("status")
        assert state["mode"] == "paused" and state["seconds"] == .6
        await studio.command("play", {})
        await asyncio.sleep(.08)
        state = await studio.engine.call("status")
        assert state["mode"] == "playing" and .6 < state["seconds"] < .9
    finally:
        await studio.command("stop", {})
