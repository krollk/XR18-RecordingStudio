"""Room history must never monopolize the event loop or outlive its revision."""
import asyncio
import threading
import time
from dataclasses import replace

import pytest

from studio.edits import Document, EditConflict
from studio.room import Room, master_path
from studio.room_transport import RoomTransport
from studio.service import Studio
from studio.storage import StudioError
from test_room_control import Console, request


class MemoryMixer(RoomTransport):
    """Exercise the actual sender, substituting an in-memory peer for UDP."""

    def __init__(self, host, expected):
        super().__init__(host, expected)
        self.peer = Console()
        self.dispatched = asyncio.get_running_loop().create_future()

    async def open(self):
        self.transport = self.peer
        await self.verify_identity()

    def close(self):
        self.transport = None
        super().close()

    async def read(self, paths):
        return {p: self.peer.values[p][:] for p in paths}

    def send(self, path, value=None):
        if path in ("/meters", "/xremote"):
            return
        self.peer.values[path] = [value]
        self.peer.writes.append((path, value))
        if path == master_path("6") and not self.dispatched.done():
            self.dispatched.set_result(time.monotonic())


@pytest.fixture
async def control(config, fake_engine):
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), fake_engine)
    studio.room = Room(studio, MemoryMixer)
    try:
        yield studio.room
    finally:
        await studio.room.close()


@pytest.mark.parametrize("action", ["read", "level", "create-scenario", "preview-undo", "apply-undo"])
async def test_ready_room_sender_is_not_delayed_by_history(control, monkeypatch, action):
    view = await control.command({"destination": "main"})
    if action in ("preview-undo", "apply-undo"):
        view = await control.command(request(view, action="icons", icons={"1": "kick"}))
    if action == "read":
        payload = {"destination": "main", "refresh": True}
        operation = "read"
    elif action == "preview-undo":
        payload = request(view, action=action)
        operation = "state"
    elif action == "apply-undo":
        preview = await control.command(request(view, action="preview-undo"))
        payload = request(view, action="apply", token=preview["token"])
        operation = "change"
    elif action == "level":
        payload = request(view, action=action, kind="input", target=1, db=-20, commit=True)
        operation = "change"
    else:
        payload = request(view, action=action, name="Morning")
        operation = "change"
    loop = asyncio.get_running_loop()
    normal = getattr(Document, operation)
    started = None

    def delayed(doc, *args, **kwargs):
        nonlocal started
        if started is None:
            started = time.monotonic()
            loop.call_soon_threadsafe(control.client.queue, master_path("6"), .2)
            time.sleep(.25)
        return normal(doc, *args, **kwargs)

    monkeypatch.setattr(Document, operation, delayed)
    result = await control.command(payload)
    sent = await asyncio.wait_for(control.client.dispatched, 1)
    print(f"{action} dispatch during a 250 ms history delay: {(sent - started)*1000:.1f} ms")
    assert sent - started < .1
    assert control.client.peer.values[master_path("6")] == [.2]
    if action == "level":
        assert result["actual_db"][0] == -20 and result["revision"] != view["revision"]


@pytest.mark.parametrize("cancel", [False, True], ids=["deadline", "cancelled"])
async def test_abandoned_save_is_bounded_and_requires_reread(control, monkeypatch, cancel):
    view = await control.command({"destination": "main"})
    loop = asyncio.get_running_loop()
    started, finished = asyncio.Event(), asyncio.Event()
    release = threading.Event()
    normal = Document.change

    def block(doc, *args, **kwargs):
        loop.call_soon_threadsafe(started.set)
        release.wait(1)
        try:
            return normal(doc, *args, **kwargs)
        finally:
            loop.call_soon_threadsafe(finished.set)

    monkeypatch.setattr(Document, "change", block)
    monkeypatch.setattr(control, "HISTORY_TIMEOUT", .1, raising=False)
    save = asyncio.create_task(control.command(request(view, action="icons", icons={"1": "kick"})))
    try:
        await asyncio.wait_for(started.wait(), 2)
        if cancel:
            save.cancel()
            with pytest.raises(asyncio.CancelledError):
                await save
        else:
            with pytest.raises(StudioError) as error:
                await save
            assert error.value.status == 503
        assert not finished.is_set()
        assert not control.view("main")["ready"] and not control.leases.active("main")
        with pytest.raises(StudioError) as busy:
            await control.command(request(view, action="icons", icons={"1": "bass"}))
        assert busy.value.status == 503
    finally:
        release.set()
        await asyncio.wait_for(finished.wait(), 2)
    async with asyncio.timeout(1):
        while True:
            try:
                fresh = await control.command({"destination": "main", "refresh": True})
                break
            except StudioError as error:
                assert error.status == 503
                await asyncio.sleep(.01)
    assert fresh["ready"] and fresh["revision"] != view["revision"]
    assert fresh["value"]["icons"] == {"1": "kick"}
    with pytest.raises(EditConflict):
        await control.command(request(view, action="icons", icons={"1": "bass"}))
    assert not control.client.peer.writes


async def test_connection_change_during_history_write_never_confirms_stale_view(control, monkeypatch):
    view = await control.command({"destination": "main"})
    loop = asyncio.get_running_loop()
    normal = Document.change

    def change_connection(doc, *args, **kwargs):
        loop.call_soon_threadsafe(control.suspend)
        return normal(doc, *args, **kwargs)

    monkeypatch.setattr(Document, "change", change_connection)
    with pytest.raises(StudioError, match="connection changed"):
        await control.command(request(view, action="level", kind="input", target=1, db=-20, commit=True))
    assert not control.view("main")["ready"] and not control.client.pending
    assert control.epoch != view["epoch"] and not control.leases.active("main")
    assert len(control.client.peer.writes) == 1
    fresh = await control.command({"destination": "main"})
    assert fresh["ready"] and fresh["actual_db"][0] == -20
    assert len(control.client.peer.writes) == 1
