import asyncio
from dataclasses import replace
import pytest
from studio.service import Studio, valid_channels, valid_mix
from studio.storage import StudioError
from conftest import write_audio

PAYLOAD = {"mode": "new", "session": "Band", "channels": [{"input": 1, "name": "Voice"}, {"input": 18, "name": "Keys"}]}


async def record(studio):
    await studio.command("arm", PAYLOAD)
    await studio.command("start", {})
    await studio.command("stop", {})


async def test_arm_is_read_only_and_requires_start(config, fake_engine):
    studio = Studio(config, fake_engine)
    before = list(config.drive.rglob("*"))
    await studio.command("arm", PAYLOAD)
    assert studio.state == "armed"
    assert list(config.drive.rglob("*")) == before
    with pytest.raises(StudioError):
        await studio.command("arm", PAYLOAD)
    await studio.command("disarm", {})
    assert list(config.drive.rglob("*")) == before
    with pytest.raises(StudioError, match="Arm"):
        await studio.command("start", {})


async def test_restart_requires_confirmation_idle_transport_and_live_routing(config, fake_engine, monkeypatch):
    studio = Studio(config, fake_engine)
    requests = []

    async def appliance(op, **payload):
        requests.append((op, payload["release"]))
        return {"ok": True}

    monkeypatch.setattr(studio.appliance, "call", appliance)
    command = {"action": "restart", "confirmed": True}
    with pytest.raises(StudioError, match="Review and confirm"):
        await studio.command("appliance", {"action": "restart"})
    studio.state = "armed"
    with pytest.raises(StudioError):
        await studio.command("appliance", command)
    studio.state = "idle"
    monkeypatch.setattr(studio, "_live_candidate", lambda: True)
    with pytest.raises(StudioError, match="Return Live"):
        await studio.command("appliance", command)
    assert not requests
    monkeypatch.setattr(studio, "_live_candidate", lambda: None)
    assert await studio.command("appliance", command) == {"ok": True}
    assert requests == [("restart", "")]
    assert studio.state == "maintenance"


async def test_load_does_not_arm_and_playback_mapping(config, fake_engine):
    studio = Studio(config, fake_engine)
    await record(studio)
    detail = await studio.command("load", {"session":"Band", "take":"take-0001"})
    assert detail["frames"] == 4800 and studio.state == "idle" and studio.armed is None
    await studio.command("play", {"mode":"multitrack"})
    tracks = fake_engine.calls[-1][1]["tracks"]
    assert [t["outputs"] for t in tracks] == [[1],[18]]
    with pytest.raises(StudioError):
        await studio.command("arm", PAYLOAD)
    await studio.command("pause", {})
    await studio.command("seek", {"seconds":0.05})
    await studio.command("play", {})
    assert studio.state == "playing"
    await studio.command("stop", {})


async def test_concurrent_starts_allocate_one_take(config, fake_engine):
    studio = Studio(config, fake_engine)
    await studio.command("arm", PAYLOAD)
    results = await asyncio.gather(studio.command("start", {}), studio.command("start", {}), return_exceptions=True)
    assert sum(isinstance(r, StudioError) for r in results) == 1
    assert len(list(studio.storage.root.glob("Band/take-*"))) == 1
    await studio.command("stop", {})


async def test_failed_overwrite_start_preserves_saved_audio(config, fake_engine):
    studio = Studio(config, fake_engine)
    await record(studio)
    previous = studio.storage.manifest("Band", "take-0001")
    await studio.command("arm", {**PAYLOAD,"mode":"overwrite","take":"take-0001"})
    fake_engine.fail_record = True
    with pytest.raises(StudioError, match="USB disconnected"):
        await studio.command("start", {})
    assert studio.storage.manifest("Band", "take-0001") == previous
    assert studio.state == "idle"


async def test_start_rechecks_storage(config, fake_engine):
    studio = Studio(config, fake_engine)
    await studio.command("arm", PAYLOAD)
    config.drive.rmdir()
    with pytest.raises(StudioError, match="absent"):
        await studio.command("start", {})
    assert not config.drive.exists()


async def test_disconnect_marks_attempt_incomplete(config, fake_engine):
    studio = Studio(config, fake_engine)
    await studio.startup()
    try:
        await record(studio)
        previous = studio.storage.manifest("Band", "take-0001")
        await studio.command("arm", {**PAYLOAD,"mode":"overwrite","take":"take-0001"})
        await studio.command("start", {})
        fake_engine.mode, fake_engine.error = "idle", "USB disconnected"
        await asyncio.sleep(.4)
        assert studio.state == "idle"
        assert studio.storage.manifest("Band", "take-0001") == previous
        assert studio.storage.takes("Band")[0]["attempts"][0]["status"] == "incomplete"
    finally:
        await studio.close()


async def test_restart_disarms_engine(config, fake_engine):
    fake_engine.mode = "recording"
    studio = Studio(config, fake_engine)
    await studio.startup()
    try:
        assert studio.state == "idle" and fake_engine.mode == "idle"
    finally:
        await studio.close()


async def test_full_drive_during_capture_keeps_old_take(config, fake_engine, monkeypatch):
    studio = Studio(config, fake_engine)
    await studio.startup()
    try:
        await record(studio)
        previous = studio.storage.manifest("Band", "take-0001")
        await studio.command("arm", {**PAYLOAD,"mode":"overwrite","take":"take-0001"})
        await studio.command("start", {})
        check = studio.storage.check
        # Non-zero reserve distinguishes capture checks from metadata reads.
        studio.config = replace(config, reserve_bytes=1024)
        def full(required=0):
            if required == 1024:
                raise StudioError("Recording drive reached its reserve")
            return check(required)
        monkeypatch.setattr(studio.storage, "check", full)
        await asyncio.sleep(.4)
        assert studio.state == "idle" and "reserve" in studio.error
        assert studio.storage.manifest("Band", "take-0001") == previous
    finally:
        await studio.close()


def test_validation_rejects_duplicate_channels_and_nonfinite_mix():
    with pytest.raises(StudioError):
        valid_channels([{"input":1,"name":"A"},{"input":1,"name":"B"}])
    with pytest.raises(StudioError):
        valid_mix({"master_db":float("nan"),"channels":[]}, {"channels":[]})

