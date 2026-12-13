"""Capture handoff and lost engine replies, using only simulated audio and routing."""
import asyncio
from dataclasses import replace

import pytest

from conftest import write_audio
from studio.engine import Engine
from studio.service import Studio
from studio.storage import StudioError, read_json
from test_click_recording import arm as arm_click, playing
from test_service import PAYLOAD, record
from test_song_record_start import CombinedEngine, prepared, start_payload
from test_stereo_return import stereo_peer


class EngineLink:
    """Fail requests before delivery or drop the reply after the engine acted."""

    def __init__(self, engine):
        self.engine = engine
        self.drop = None
        self.block = set()
        self.stuck = False
        self.replies = {}
        self.polls = 0

    async def call(self, command, **values):
        if command == "status":
            self.polls += 1
        if command in self.block:
            raise StudioError(f"Audio engine unavailable: {command} not delivered")
        if command == "stop" and self.stuck:
            # "ok" alone is insufficient if the writer is still running.
            return await self.engine.call("status")
        reply = await self.engine.call(command, **values)
        if command == self.drop:
            self.block.add("stop")
            raise StudioError(f"Audio engine unavailable: lost {command} reply")
        return {**reply, **self.replies.get(command, {})}


async def wait_for_polls(studio, link, count=1):
    target = link.polls + count
    async with asyncio.timeout(4):
        while link.polls < target:
            await asyncio.sleep(.01)
        # Wait until the monitor has processed the reply.
        async with studio.lock:
            return studio.snapshot(display=True)


def attempt_path(studio, attempt):
    return studio.storage.generation(attempt["session"], attempt["take"], attempt) / "attempt.json"


def assert_guarded(studio, attempt):
    status = studio.snapshot(display=True)
    assert status["state"] == "reconciling"
    assert "stop" in status["error"].lower()
    assert read_json(attempt_path(studio, attempt))["status"] == "recording"


async def retry_stop(studio, link, attempt):
    link.drop = None
    link.block.clear()
    link.stuck = False
    link.replies.clear()
    result = await studio.command("stop", {})
    assert result["state"] == "idle" and result["engine"]["mode"] == "idle"
    assert result["active"] is None and "interrupt" in result["error"].lower()
    assert result["capture_interrupted"]
    assert read_json(attempt_path(studio, attempt))["status"] == "incomplete"
    target = {key: attempt[key] for key in ("session", "take", "generation")}
    info = await studio.command("recovery-info", target)
    assert info["frames"] == 4800


@pytest.mark.parametrize("failure", ["unavailable", "still-recording"])
async def test_restart_defers_recovery_until_writer_stops(config, fake_engine, failure):
    previous = Studio(config, fake_engine)
    await record(previous)
    saved = previous.storage.manifest("Band", "take-0001")
    await previous.command("arm", {**PAYLOAD, "mode": "overwrite", "take": "take-0001"})
    attempt = (await previous.command("start", {}))["active"]
    link = EngineLink(fake_engine)
    if failure == "unavailable":
        link.block.add("stop")
    else:
        link.stuck = True
    studio = Studio(config, link)
    await studio.startup()
    try:
        status = await wait_for_polls(studio, link, 3)
        assert status["engine"]["mode"] == "recording"
        assert_guarded(studio, attempt)
        for command, payload in (
            ("arm", PAYLOAD), ("rename", {"session": "Band", "name": "Other"}),
            ("recover-take", {**attempt, "confirmed": True}),
            ("appliance", {"action": "restart", "confirmed": True}),
        ):
            with pytest.raises(StudioError):
                await studio.command(command, payload)
        await retry_stop(studio, link, attempt)
        assert studio.storage.manifest("Band", "take-0001") == saved
    finally:
        await studio.close()


@pytest.mark.parametrize("service,expected", [
    ("inactive", "idle"), ("failed", "idle"), ("active", "reconciling"), ("unknown", "reconciling"),
])
async def test_boot_without_mounted_drive_needs_independent_offline_proof(
        config, fake_engine, monkeypatch, service, expected):
    link = EngineLink(fake_engine)
    link.block.update(("stop", "status"))
    studio = Studio(replace(config, require_mount=True), link)

    async def status(operation):
        if operation == "recovery_status":
            return {"ok": True, "services": {"engine": service}}
        return {"ok": True}

    monkeypatch.setattr(studio.appliance, "call", status)
    monkeypatch.setattr(studio.storage, "recover", lambda: pytest.fail("Unverified recovery"))
    await studio.startup()
    try:
        assert studio.state == expected
        current = await wait_for_polls(studio, link, 2)
        assert current["state"] == expected and not current["engine_online"]
        assert "not mounted" in current["storage_error"]
    finally:
        await studio.close()


@pytest.mark.parametrize("state", ["recording", "reconciling"])
async def test_graceful_restart_preserves_overwrite_and_reports_interruption(config, fake_engine, state):
    link = EngineLink(fake_engine)
    previous = Studio(config, link)
    await record(previous)
    saved = previous.storage.manifest("Band", "take-0001")
    await previous.command("arm", {**PAYLOAD, "mode": "overwrite", "take": "take-0001"})
    attempt = (await previous.command("start", {}))["active"]
    if state == "reconciling":
        link.block.add("stop")
        with pytest.raises(StudioError):
            await previous.command("stop", {})
        link.block.clear()
    assert previous.state == state
    await previous.close()
    assert fake_engine.mode == "idle"

    studio = Studio(config, link)
    await studio.startup()
    try:
        assert studio.storage.manifest("Band", "take-0001") == saved
        assert studio.snapshot(display=True)["capture_interrupted"]
        assert read_json(attempt_path(studio, attempt))["status"] == "incomplete"
        assert (await studio.command("recovery-info", attempt))["frames"] == 4800
    finally:
        await studio.close()


async def test_restart_reports_interrupted_capture_even_when_first_stop_succeeds(config, fake_engine):
    previous = Studio(config, fake_engine)
    await previous.command("arm", PAYLOAD)
    attempt = (await previous.command("start", {}))["active"]
    studio = Studio(config, fake_engine)
    await studio.startup()
    try:
        status = studio.snapshot(display=True)
        assert status["state"] == "idle" and "interrupt" in (status["error"] or "").lower()
        assert read_json(attempt_path(studio, attempt))["status"] == "incomplete"
        assert (await studio.command("recovery-info", attempt))["frames"] == 4800
        assert status["capture_interrupted"]
        assert not (await studio.command("arm", PAYLOAD))["capture_interrupted"]
    finally:
        await studio.close()


@pytest.mark.parametrize("action", ["record", "song-record", "song-start"])
async def test_lost_start_keeps_attempt_and_returns_until_confirmed_stop(config, stereo_peer, action):
    if action == "song-record":
        studio, run = await playing(config, stereo_peer)
        await arm_click(studio, run)
        command, payload = "start", {"run_id": run["run_id"]}
    elif action == "song-start":
        stereo_peer["allow_usb"] = True
        studio = Studio(replace(config, mixer_ip="127.0.0.1"), CombinedEngine())
        ready = await prepared(studio)
        command, payload = "songs", start_payload(ready["token"])
    else:
        studio = Studio(config, CombinedEngine())
        await studio.command("arm", PAYLOAD)
        command, payload = "start", {}
    link = studio.engine = EngineLink(studio.engine)
    link.drop = action
    with pytest.raises(StudioError, match="lost .* reply"):
        await studio.command(command, payload)
    path, = studio.storage.root.glob("*/take-*/gen-*/attempt.json")
    attempt = read_json(path)
    assert_guarded(studio, attempt)
    assert studio.snapshot()["active"]["generation"] == attempt["generation"]
    if action != "record":
        assert studio.click_recording.active and studio.click_return.active
    await retry_stop(studio, link, attempt)
    assert not studio.click_recording.active and not studio.click_return.active


@pytest.mark.parametrize("failure", ["not-delivered", "lost-reply", "still-recording"])
async def test_unconfirmed_stop_never_commits_or_orphans_capture(config, fake_engine, failure):
    link = EngineLink(fake_engine)
    studio = Studio(config, link)
    await studio.command("arm", PAYLOAD)
    attempt = (await studio.command("start", {}))["active"]
    if failure == "not-delivered":
        link.block.add("stop")
    elif failure == "lost-reply":
        link.drop = "stop"
        link.block.add("status")
    else:
        # Even a valid checkpoint of the expected length is not proof of closure.
        write_audio(attempt_path(studio, attempt).parent, attempt["channels"])
        link.stuck = True
    with pytest.raises(StudioError):
        await studio.command("stop", {})
    assert_guarded(studio, attempt)
    assert not (studio.storage.take_path("Band", "take-0001") / "take.json").exists()
    await retry_stop(studio, link, attempt)


@pytest.mark.parametrize("fault", ["link-loss", "different-generation"])
async def test_monitor_preserves_writer_when_ownership_is_lost(config, fake_engine, fault):
    link = EngineLink(fake_engine)
    studio = Studio(config, link)
    await studio.startup()
    try:
        await studio.command("arm", PAYLOAD)
        attempt = (await studio.command("start", {}))["active"]
        link.block.add("stop")
        if fault == "link-loss":
            link.block.add("status")
        else:
            link.replies["status"] = {"capture_generation": "gen-" + "f" * 32}
        await wait_for_polls(studio, link)
        assert_guarded(studio, attempt)
        link.block.discard("status")
        status = await wait_for_polls(studio, link)
        assert status["engine"]["mode"] == "recording"
        assert_guarded(studio, attempt)
        await retry_stop(studio, link, attempt)
    finally:
        await studio.close()


async def test_stop_rejects_unowned_writer_immediately_even_before_first_poll(config, fake_engine):
    previous = Studio(config, fake_engine)
    await previous.command("arm", PAYLOAD)
    attempt = (await previous.command("start", {}))["active"]
    link = EngineLink(fake_engine)
    link.stuck = True
    studio = Studio(config, link)
    with pytest.raises(StudioError):
        await studio.command("stop", {})
    assert studio.snapshot()["engine"]["mode"] == "recording"
    assert_guarded(studio, attempt)
    await retry_stop(studio, link, attempt)


async def test_monitor_detects_unowned_capture_while_controller_is_idle(config, fake_engine):
    link = EngineLink(fake_engine)
    studio = Studio(config, link)
    await studio.startup()
    try:
        other = Studio(config, fake_engine)
        await other.command("arm", PAYLOAD)
        link.block.add("stop")
        attempt = (await other.command("start", {}))["active"]
        status = await wait_for_polls(studio, link)
        assert status["engine"]["mode"] == "recording"
        assert_guarded(studio, attempt)
        await retry_stop(studio, link, attempt)
    finally:
        await studio.close()


@pytest.mark.parametrize("command", ["record", "stop"])
async def test_conflicting_generation_never_commits_even_with_matching_frames(config, fake_engine, command):
    link = EngineLink(fake_engine)
    studio = Studio(config, link)
    await studio.command("arm", PAYLOAD)
    link.replies[command] = {"capture_generation": "gen-" + "f" * 32}
    if command == "stop":
        await studio.command("start", {})
    with pytest.raises(StudioError):
        await studio.command("start" if command == "record" else "stop", {})
    assert studio.state == "idle" and "interrupt" in studio.error.lower()
    path, = studio.storage.root.glob("*/take-*/gen-*/attempt.json")
    assert read_json(path)["status"] == "incomplete"
    assert not (path.parent.parent / "take.json").exists()


async def test_native_identifies_capture_until_joined_even_after_stop(config, native_process):
    engine = Engine(config.socket)
    studio = Studio(config, engine)
    await studio.command("arm", PAYLOAD)
    attempt = (await studio.command("start", {}))["active"]
    async with asyncio.timeout(3):
        while (status := await engine.call("status"))["frames"] == 0:
            await asyncio.sleep(.01)
    assert status.get("capture_generation") == attempt["generation"]
    stopped = await studio.command("stop", {})
    assert stopped["engine"]["capture_generation"] == attempt["generation"]
    assert not stopped["capture_interrupted"]
    await studio.command("arm", PAYLOAD)
    assert not (await engine.call("status"))["capture_generation"]
    await studio.command("disarm", {})


async def test_normal_stop_publishes_engine_idle_without_waiting_for_a_poll(config, fake_engine):
    link = EngineLink(fake_engine)
    studio = Studio(config, link)
    await studio.startup()
    try:
        await studio.command("arm", PAYLOAD)
        attempt = (await studio.command("start", {}))["active"]
        assert (await wait_for_polls(studio, link))["engine"]["mode"] == "recording"
        result = await studio.command("stop", {})
        assert result["state"] == "idle" and result["engine"]["mode"] == "idle"
        saved = studio.storage.manifest("Band", "take-0001")
        assert saved["generation"] == attempt["generation"] and saved["status"] == "complete"
    finally:
        await studio.close()
