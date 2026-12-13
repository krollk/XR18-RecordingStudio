"""Bounded checks use only the local synthetic engine and temporary storage."""
import asyncio
import threading
import time

import pytest

from studio.room_transport import RoomTransport
from studio.service import Studio
from studio.storage import StudioError
from test_service import PAYLOAD


async def started(config, engine):
    s = Studio(config, engine)
    await s.command("arm", PAYLOAD)
    await s.command("start", {})
    return s


async def test_monitor_disk_stall_does_not_block_ready_room_sender(config, fake_engine, monkeypatch):
    s = await started(config, fake_engine)
    loop = asyncio.get_running_loop()
    sender = RoomTransport("127.0.0.1", "Desk")
    sender.last_identity = time.monotonic()  # A ready sender has a recent desk read.
    sent = loop.create_future()
    original = s.storage.check
    began = None

    async def verified():
        return None

    def send(path, value):
        sent.set_result(time.monotonic() - began)

    def delay(required=0):
        nonlocal began
        if began is None:
            began = time.monotonic()
            sender.queue("/ch/01/mix/fader", .5)
            loop.call_soon_threadsafe(lambda: asyncio.create_task(sender.flush()))
            time.sleep(.25)
        return original(required)

    monkeypatch.setattr(sender, "verify_identity", verified)
    monkeypatch.setattr(sender, "send", send)
    monkeypatch.setattr(s.storage, "check", delay)
    task = asyncio.create_task(s._monitor())
    try:
        elapsed = await asyncio.wait_for(sent, 3)
        print("250 ms injected, Room send %.1f ms" % (elapsed * 1000))
        assert elapsed < .1 and s.state == "recording"
        await asyncio.sleep(.28)
        assert fake_engine.mode == "recording"
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await s.command("stop", {})


async def test_busy_probe_drops_background_work_and_blocks_arm_on_deadline(config,fake_engine,monkeypatch):
    s = Studio(config, fake_engine)
    calls = []
    release = threading.Event()

    def stall(required=0):
        calls.append(required)
        release.wait(.4)
        return 10**9

    monkeypatch.setattr(s.storage, "check", stall)
    s.drive_timeout = .05
    try:
        await asyncio.gather(*(s._refresh_display_storage() for _ in range(12)))
        assert len(calls) == 1 and s.snapshot(display=True)["storage_error"]
        with pytest.raises(StudioError, match="drive"):
            await s.command("arm", PAYLOAD)
        assert not s.armed and len(calls) == 1
    finally:
        release.set()


async def test_capture_boundaries_fresh_and_off_loop(config, fake_engine, monkeypatch):
    s = Studio(config, fake_engine)
    calls = []
    owner = threading.get_ident()
    check = s.storage.check

    def checked(required=0):
        calls.append((required,threading.get_ident()))
        return check(required)

    monkeypatch.setattr(s.storage, "check", checked)
    for action, payload in (("arm",PAYLOAD),("start",{}),("stop",{})):
        calls.clear()
        await s.command(action,payload)
        assert calls and all(t != owner for _, t in calls), action


async def test_actual_drive_fault_during_capture_protects_attempt(config, fake_engine, monkeypatch):
    s = await started(config, fake_engine)
    check = s.storage.check
    tripped = False
    def fault(required=0):
        nonlocal tripped
        if not tripped:
            tripped = True
            raise StudioError("drive reserve exhausted")
        return check(required)
    monkeypatch.setattr(s.storage, "check", fault)
    task = asyncio.create_task(s._monitor())
    try:
        async with asyncio.timeout(3):
            while s.state != "idle":
                await asyncio.sleep(.01)
        assert s.capture_interrupted and fake_engine.mode == "idle"
        assert s.storage.takes("Band")[0]["attempts"][0]["status"] == "incomplete"
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
