"""Measure how one delayed recording-drive check affects a ready Room sender.

Characterisation only. The peer, storage fault and recorder are all simulated.
"""
import asyncio
import contextlib
import threading
import time

import pytest

from studio.room_transport import RoomTransport
from studio.service import Studio


@pytest.mark.parametrize("delay", [0, 0.25])
async def test_drive_check_and_room_sender_share_loop(config, fake_engine, monkeypatch, delay):
    studio = Studio(config, fake_engine)
    await studio.command("arm", {"mode": "new", "session": "Review",
                                "channels": [{"input": 1, "name": "A"}]})
    await studio.command("start", {})
    loop = asyncio.get_running_loop()
    loop_thread = threading.get_ident()
    room = RoomTransport("127.0.0.1", "fake")
    sent = loop.create_future()
    timers = []
    check = studio.storage.check
    started = None

    def dispatch():
        room.queue("/ch/01/mix/fader", 0.5)
        timers.append(asyncio.create_task(room.flush()))

    def delay_one_check(required=0):
        nonlocal started
        if started is None:
            assert threading.get_ident() == loop_thread
            started = time.monotonic()
            loop.call_soon_threadsafe(dispatch)
            if delay:
                time.sleep(delay)
        return check(required)

    def observe(path, value):
        assert path == "/ch/01/mix/fader" and value == 0.5
        sent.set_result(time.monotonic() - started)

    monkeypatch.setattr(studio.storage, "check", delay_one_check)
    monkeypatch.setattr(room, "send", observe)
    task = asyncio.create_task(studio._monitor())
    try:
        elapsed = await asyncio.wait_for(sent, 3)
        await asyncio.gather(*timers)
        print(f"Injected {delay * 1000:.0f} ms, dispatch took {elapsed * 1000:.2f} ms")
        assert elapsed >= delay and fake_engine.mode == "recording"
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        await studio.command("stop", {})
