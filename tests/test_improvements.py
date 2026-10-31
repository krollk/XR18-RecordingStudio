import asyncio
import copy
from dataclasses import replace
import importlib.util
from pathlib import Path

import pytest

from conftest import write_audio
from studio import service
from studio.engine import Engine
from studio.library import Library, pcm_layout
from studio.routing import hybrid_profile, live_inputs, profile
from studio.service import Studio
from studio.storage import StudioError, read_json
from studio.wav import inspect_wav
from test_service import record, PAYLOAD
from test_storage import saved, armed


def tree(path):
    return {str(p.relative_to(path)): p.read_bytes() for p in path.rglob("*") if p.is_file()}


async def test_trash_restore_purge_confirmation_and_conflicts(config, fake_engine):
    studio = Studio(config, fake_engine)
    await record(studio)
    target = dict(studio.loaded)
    before = tree(studio.storage.take_path(**target))
    prepared = await studio.command("prepare-delete", target)
    removed = await studio.command("delete", {**target, "token": prepared["token"], "confirmed": True})
    key = removed["trash_id"]
    assert studio.loaded is None
    assert (await studio.command("trash", {}))[0]["id"] == key
    restarted = Studio(config, fake_engine)
    await restarted.command("restore-trash", {"id": key})
    assert tree(studio.storage.take_path(**target)) == before
    assert not restarted.library.trash_list()
    prepared = await restarted.command("prepare-delete", target)
    removed = await restarted.command("delete", {**target, "token": prepared["token"], "confirmed": True})
    key = removed["trash_id"]
    with pytest.raises(StudioError):
        await restarted.command("purge", {"id": key, "confirmed": True})
    preview = await restarted.command("prepare-purge", {"id": key})
    (restarted.library.trash / key / "data" / "new.txt").write_text("external change")
    with pytest.raises(StudioError, match="changed"):
        await restarted.command("purge", {"id": key, "token": preview["token"], "confirmed": True})
    preview = await restarted.command("prepare-purge", {"id": key})
    await restarted.command("purge", {"id": key, "token": preview["token"], "confirmed": True})
    assert not restarted.library.trash_list()
    assert restarted.storage.next_take(target["session"]) == "take-0002"


async def test_restore_cannot_replace_existing_session(config, fake_engine):
    studio = Studio(config, fake_engine)
    await record(studio)
    prepared = await studio.command("prepare-delete", {"session": "Band"})
    removed = await studio.command("delete", {"session": "Band", "token": prepared["token"], "confirmed": True})
    await record(studio)
    before = tree(config.drive)
    with pytest.raises(StudioError, match="exists"):
        await studio.command("restore-trash", {"id": removed["trash_id"]})
    assert tree(config.drive) == before


async def test_recovery_copies_aligned_audio_and_keeps_previous_recording(config, fake_engine):
    studio = Studio(config, fake_engine)
    await record(studio)
    previous = studio.storage.manifest(**studio.loaded)
    attempt = studio.storage.begin({**PAYLOAD, "mode": "overwrite", "take": "take-0001", "sample_rate": 48000})
    directory = studio.storage.generation("Band", "take-0001", attempt)
    write_audio(directory, attempt["channels"], frames=9000)
    last = directory / attempt["channels"][-1]["filename"]
    with last.open("r+b") as f:
        f.truncate(last.stat().st_size - 300)
    studio.storage.fail(attempt, "Interrupted write")
    before = tree(studio.storage.take_path("Band", "take-0001"))
    payload = {"session": "Band", "take": "take-0001", "generation": attempt["generation"]}
    info = await studio.command("recovery-info", payload)
    assert info["frames"] == 8900 and info["aligned_trim"]
    result = await studio.command("recover-take", {**payload, "confirmed": True})
    assert result["take"] == "take-0002" and result["frames"] == 8900
    assert studio.storage.manifest("Band", "take-0001") == previous
    assert tree(studio.storage.take_path("Band", "take-0001")) == before
    for channel in result["channels"]:
        assert inspect_wav(studio.storage.generation("Band", "take-0002") / channel["filename"])["frames"] == 8900


async def test_library_tags_search_metadata_playlists_follow_rename(config, fake_engine):
    studio = Studio(config, fake_engine)
    await record(studio)
    take = studio.take_detail(**studio.loaded)
    await studio.command("annotations", {**studio.loaded, "generation": take["generation"], "annotations": {"revision": take["annotations"]["revision"],"notes": "Kick check", "favourite": True, "tags": [" drums ", "drums", "soundcheck"]}})
    await studio.command("playlists", {"revision": studio.library.playlist_view()["revision"], "playlists": [{"name": "Show", "entries": [dict(studio.loaded)]}]})
    await studio.command("rename", {**studio.loaded, "name": "Drum balance"})
    catalog = await studio.command("library", {})
    assert catalog["takes"][0]["annotations"]["tags"] == ["drums", "soundcheck"]
    assert catalog["playlists"][0]["entries"][0]["take"] == "Drum balance"
    studio.state = "recording"
    for command, payload in (("playlists", {"playlists": []}), ("restore-trash", {"id": "a"*32}), ("recover-take", {}), ("appliance", {"action": "shutdown", "confirmed": True})):
        with pytest.raises(StudioError):
            await studio.command(command, payload)


async def test_hybrid_routing_resume_and_return_live_preserve_custom_sources(config, fake_engine, fake_mixer, monkeypatch):
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), fake_engine)
    await record(studio)
    fake_mixer["values"]["/ch/01/config/insrc"] = 3
    original = copy.deepcopy(fake_mixer["values"])
    monkeypatch.setattr(service, "read_routing", lambda ip: copy.deepcopy(fake_mixer))
    await studio.command("play", {"live_inputs": [1, 17, 18]})
    assert fake_mixer["values"]["/ch/01/config/insrc"] == 3
    assert fake_mixer["values"]["/ch/01/preamp/rtnsw"] == 0
    assert fake_mixer["values"]["/ch/02/preamp/rtnsw"] == 1
    assert fake_mixer["values"]["/rtn/aux/preamp/rtnsw"] == 0
    await studio.command("pause", {})
    await studio.command("play", {})
    assert fake_mixer["values"]["/ch/01/preamp/rtnsw"] == 0
    await studio.command("return-live", {})
    assert fake_mixer["values"] == original
    assert not studio.live_inputs


@pytest.mark.parametrize("value", [[17], [18], [True], [0], [19], [1,1], "1"])
def test_invalid_live_input_selection(value):
    with pytest.raises(ValueError):
        live_inputs(value)


async def test_native_fades_meter_holds_and_rapid_loops(config, native_process):
    studio = Studio(config, Engine(config.socket))
    await studio.command("arm", {**PAYLOAD, "channels": [{"input": 1, "name": "Input 1"}]})
    await studio.command("start", {})
    await asyncio.sleep(.4)
    await studio.command("stop", {})
    await studio.command("transition", {"milliseconds": 5})
    await studio.command("play", {"loop": {"enabled": True, "start": .02, "end": .12}})
    for start in (.03, .17, .04, .2):
        await studio.command("loop", {"enabled": True, "start": start, "end": start+.08, "restart": True})
        await asyncio.sleep(.07)
        status = await studio.engine.call("status")
        assert not status["error"] and status["mode"] == "playing" and status["xruns"] == 0
        assert status["transition_ms"] == 5 and len(status["peak_hold"]) == 18
    await studio.command("stop", {})
    cleared = await studio.command("clear-meters", {})
    assert not any(cleared["peak_hold"]) and not any(cleared["clipped_samples"])


async def test_appliance_confirmation_and_read_only_diagnostics(config, fake_engine, monkeypatch):
    studio = Studio(config, fake_engine)
    calls = []
    async def helper(op, **values):
        calls.append(op)
        return {"ok": True, "job": {"state": "complete"}}
    monkeypatch.setattr(studio.appliance, "call", helper)
    with pytest.raises(StudioError, match="confirm"):
        await studio.command("appliance", {"action": "shutdown"})
    assert not calls
    studio.storage.pin(config.drive)
    with pytest.raises(StudioError, match="downloads"):
        await studio.command("appliance", {"action": "eject", "confirmed": True})
    studio.storage.unpin(config.drive)
    await studio.command("appliance", {"action": "eject", "confirmed": True})
    assert calls == ["eject"] and studio.state == "maintenance"
    with pytest.raises(StudioError, match="Maintenance"):
        await studio.command("stop", {})
    studio.state = "idle"  # Simulate the web service restarting after eject.
    studio.live_backup = {"device": "Test", "values": profile("recording")}
    with pytest.raises(StudioError, match="Return Live"):
        await studio.command("appliance", {"action": "update", "confirmed": True})


async def test_cancelled_recovery_keeps_transport_locked_until_copy_finishes(config, fake_engine, monkeypatch):
    import threading
    studio = Studio(config, fake_engine)
    entered, leave = threading.Event(), threading.Event()
    def recover(*args):
        entered.set()
        leave.wait(3)
        return {"take": "recovered"}
    monkeypatch.setattr(studio.library, "recover_copy", recover)
    task = asyncio.create_task(studio.command("recover-take", {"confirmed": True}))
    await asyncio.to_thread(entered.wait, 2)
    task.cancel()
    await asyncio.sleep(.02)
    assert studio.state == "recovering" and studio.lock.locked()
    leave.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert studio.state == "idle" and not studio.lock.locked()


async def test_cancelled_maintenance_keeps_transport_blocked(config, fake_engine, monkeypatch):
    studio = Studio(config, fake_engine)
    entered, finish = asyncio.Event(), asyncio.Event()
    async def helper(*args, **kwargs):
        entered.set()
        await finish.wait()
        return {"ok": True, "job": {"state": "running"}}
    monkeypatch.setattr(studio.appliance, "call", helper)
    task = asyncio.create_task(studio.command("appliance", {"action": "eject", "confirmed": True}))
    await entered.wait()
    task.cancel()
    await asyncio.sleep(.01)
    assert studio.state == "maintenance" and studio.lock.locked()
    finish.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert studio.state == "maintenance"
