import asyncio
from dataclasses import replace
import threading
import wave

import pytest

from studio import service
from studio.routing import identify, profile
from studio.service import Studio
from studio.storage import StudioError, read_json
from test_service import PAYLOAD, record


async def test_arm_and_play_verify_routing_before_engine_including_resume(config, fake_engine, fake_mixer, monkeypatch):
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), fake_engine)
    events = []
    apply = service.apply_routing
    call = fake_engine.call

    def tracked_apply(*args):
        assert studio.state == "routing"
        events.append("route-" + identify(args[1]))
        return apply(*args)

    async def tracked_call(command, **values):
        events.append("engine-" + command)
        return await call(command, **values)

    monkeypatch.setattr(service, "apply_routing", tracked_apply)
    monkeypatch.setattr(fake_engine, "call", tracked_call)
    await studio.command("arm", PAYLOAD)
    assert events == ["route-recording", "engine-monitor"]
    assert list(config.drive.iterdir()) == []
    assert studio.state == "armed" and studio.routing["mode"] == "recording"
    original = read_json(config.routing_backup)
    await studio.command("start", {})
    await studio.command("stop", {})
    events.clear()
    await studio.command("play", {"mode": "multitrack"})
    assert events == ["route-playback", "engine-play"]
    await studio.command("pause", {})
    events.clear()
    await studio.command("play", {})
    assert events == ["route-playback", "engine-resume"]
    await studio.command("stop", {})
    events.clear()
    await studio.command("arm", {**PAYLOAD, "mode": "overwrite", "take": "take-0001"})
    assert events == ["route-recording", "engine-monitor"]
    assert read_json(config.routing_backup) == original
    await studio.command("disarm", {})


async def test_invalid_commands_do_not_change_mixer(config, fake_engine, fake_mixer):
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), fake_engine)
    for command, payload in [("arm", {**PAYLOAD, "session": "../bad"}),
                             ("arm", {**PAYLOAD, "mode": "overwrite", "take": "take-0001"}),
                             ("play", {})]:
        with pytest.raises(StudioError):
            await studio.command(command, payload)
    assert fake_mixer["switches"] == [] and not config.routing_backup.exists()
    assert fake_engine.calls == []


async def test_routing_failure_blocks_arm_play_and_resume(config, fake_engine, fake_mixer, monkeypatch):
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), fake_engine)
    await record(studio)
    apply = service.apply_routing

    def offline(*args):
        raise OSError("XR18 routing verification failed")

    monkeypatch.setattr(service, "apply_routing", offline)
    fake_engine.calls.clear()
    for command, payload in [("arm", PAYLOAD), ("play", {})]:
        with pytest.raises(StudioError, match="verification failed"):
            await studio.command(command, payload)
        assert studio.state == "idle" and studio.armed is None
    assert fake_engine.calls == []
    monkeypatch.setattr(service, "apply_routing", apply)
    await studio.command("play", {})
    await studio.command("pause", {})
    monkeypatch.setattr(service, "apply_routing", offline)
    fake_engine.calls.clear()
    with pytest.raises(StudioError, match="verification failed"):
        await studio.command("play", {})
    assert studio.state == "paused" and fake_engine.mode == "paused"
    assert fake_engine.calls == []
    await studio.command("stop", {})


async def test_other_browser_cannot_switch_between_routing_and_arming(config, fake_engine, fake_mixer, monkeypatch):
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), fake_engine)
    started, finish = threading.Event(), threading.Event()
    apply = service.apply_routing

    def slow(*args):
        started.set()
        finish.wait(2)
        return apply(*args)

    monkeypatch.setattr(service, "apply_routing", slow)
    arm = asyncio.create_task(studio.command("arm", PAYLOAD))
    assert await asyncio.to_thread(started.wait, 1)
    competitor = asyncio.create_task(studio.command("routing", {"mode": "playback"}))
    assert studio.state == "routing" and not fake_engine.calls
    finish.set()
    await arm
    with pytest.raises(StudioError):
        await competitor
    assert studio.state == "armed" and fake_mixer["values"] == profile("recording")
    await studio.command("disarm", {})


from test_stereo_return import stereo_peer


async def test_stereo_play_leaves_live_channels_and_restores_aux(config, fake_engine, fake_mixer, monkeypatch, stereo_peer):
    stereo_peer['device']='Test'
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), fake_engine)
    await record(studio)
    # Supply a saved-preview path; rendering itself is covered by native tests.
    manifest = studio.storage.manifest(**studio.loaded)
    directory = studio.storage.generation(**studio.loaded, manifest=manifest)
    with wave.open(str(directory / "mix.wav"), "wb") as preview:
        preview.setparams((2, 3, manifest["sample_rate"], 0, "NONE", ""))
        preview.writeframes(bytes(manifest["frames"] * 6))
    monkeypatch.setattr(studio, "preview_path", lambda *args, **kwargs: directory / "mix.wav")
    switches=len(fake_mixer['switches'])
    await studio.command("play", {"mode": "stereo"})
    assert studio.routing["mode"] == "recording" and len(fake_mixer['switches'])==switches
    assert studio.stereo_return.active
    assert fake_engine.calls[-1][1]["tracks"][0]["outputs"] == [17, 18]
    await studio.command("stop", {})
    assert not studio.stereo_return.active
