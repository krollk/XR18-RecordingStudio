"""Recorder handoff tests with temporary files, no real audio or console."""
import asyncio
import contextlib
from dataclasses import replace

import pytest
from studio.service import Studio
from studio.storage import StudioError
from test_service import PAYLOAD


async def test_start_ack_lost_after_engine_accepts(config, fake_engine, monkeypatch):
    studio = Studio(config, fake_engine)
    await studio.command("arm", PAYLOAD)
    call = fake_engine.call

    async def lose_reply(command, **fields):
        result = await call(command, **fields)
        if command == "record":
            raise StudioError("Audio engine unavailable: injected lost reply")
        return result

    monkeypatch.setattr(fake_engine, "call", lose_reply)
    with pytest.raises(StudioError, match="injected lost reply"):
        await studio.command("start", {})
    assert fake_engine.mode == "recording"
    assert studio.state == "idle" and studio.active is None
    take, = studio.storage.takes(PAYLOAD["session"])
    assert take["attempts"][0]["status"] == "incomplete"
    monitor = asyncio.create_task(studio._monitor())
    try:
        async with asyncio.timeout(4):
            while sum(op == "status" for op, _ in fake_engine.calls) < 3:
                await asyncio.sleep(.05)
        status = studio.snapshot(display=True)
        assert status["engine_online"] and status["engine"]["mode"] == "recording"
        assert status["state"] == "idle" and status["active"] is None
    finally:
        monitor.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await monitor
        await studio.command("stop", {})


async def test_arm_replaces_custom_input_and_send_before_start(config, fake_engine, fake_mixer):
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), fake_engine)
    custom = {"/ch/01/config/insrc": 3, "/routing/usb/01/src": 4}
    fake_mixer["values"].update(custom)
    await studio.command("arm", PAYLOAD)
    assert fake_engine.mode == "monitoring"
    assert all(fake_mixer["values"][p] == 0 for p in custom)
    assert all(studio.routing_backup["values"][p] == n for p, n in custom.items())
    await studio.command("disarm", {})
    assert all(fake_mixer["values"][p] == 0 for p in custom)
