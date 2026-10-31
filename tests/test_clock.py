import asyncio
from unittest.mock import AsyncMock

import pytest

from studio.service import Studio
from studio.storage import StudioError


TIME = {"unix_ms": 1793044800000, "confirmed": True}


@pytest.mark.parametrize("state", ["armed", "recording", "playing", "paused", "backing-up", "maintenance"])
async def test_clock_cannot_change_during_transport_or_maintenance(config, fake_engine, state):
    studio = Studio(config, fake_engine)
    studio.state = state
    studio.appliance.call = AsyncMock()
    with pytest.raises(StudioError):
        await studio.command("clock", TIME)
    studio.appliance.call.assert_not_awaited()


@pytest.mark.parametrize("payload", [{}, {"unix_ms": 1793044800000}, {"unix_ms": True, "confirmed": True}])
async def test_clock_requires_explicit_confirmation(config, fake_engine, payload):
    studio = Studio(config, fake_engine)
    studio.appliance.call = AsyncMock()
    with pytest.raises(StudioError):
        await studio.command("clock", payload)
    studio.appliance.call.assert_not_awaited()


@pytest.mark.parametrize("condition", ["download", "render", "return-live"])
async def test_clock_waits_for_recording_files_and_live_routing(config, fake_engine, monkeypatch, condition):
    studio = Studio(config, fake_engine)
    if condition == "download":
        studio.storage.pins["test"] = 1
    elif condition == "render":
        studio.render_request = {"state": "queued"}
    else:
        monkeypatch.setattr(studio, "_live_candidate", lambda: {"saved": True})
    studio.appliance.call = AsyncMock()
    with pytest.raises(StudioError):
        await studio.command("clock", TIME)
    studio.appliance.call.assert_not_awaited()


async def test_clock_failure_releases_recording_controls(config, fake_engine):
    studio = Studio(config, fake_engine)
    studio.appliance.call = AsyncMock(side_effect=StudioError("Clock failed"))
    with pytest.raises(StudioError, match="Clock failed"):
        await studio.command("clock", TIME)
    assert studio.state == "idle" and not studio.lock.locked()


async def test_disconnecting_browser_keeps_transport_blocked_until_clock_finishes(config, fake_engine):
    studio = Studio(config, fake_engine)
    started, finished = asyncio.Event(), asyncio.Event()

    async def change(op, **values):
        assert op == "clock" and values["unix_ms"] == TIME["unix_ms"]
        assert type(values["requested_ns"]) is int
        started.set()
        await finished.wait()

    studio.appliance.call = change
    command = asyncio.create_task(studio.command("clock", TIME))
    await asyncio.wait_for(started.wait(), 2)
    command.cancel()
    await asyncio.sleep(0)
    assert studio.state == "maintenance" and studio.lock.locked()
    with pytest.raises(StudioError, match="Maintenance"):
        await studio.command("arm", {})
    finished.set()
    with pytest.raises(asyncio.CancelledError):
        await command
    assert studio.state == "idle" and not studio.lock.locked()


async def test_clock_success_returns_updated_status(config, fake_engine):
    studio = Studio(config, fake_engine)

    async def change(op, **values):
        assert studio.state == "maintenance"
        studio.appliance.state = {"available": True, "clock": {"unix_ms": values["unix_ms"], "source": "device"}}

    studio.appliance.call = change
    result = await studio.command("clock", TIME)
    assert result["state"] == "idle"
    assert result["appliance"]["clock"]["unix_ms"] == TIME["unix_ms"]
