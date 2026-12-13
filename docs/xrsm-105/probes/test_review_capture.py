"""XRSM-105 characterization probes for the Studio service and take store.

Run with the project's pytest fixtures. Uses a temporary drive, FakeEngine
(synthetic WAVs on stop), loopback HTTP/WS and a loopback UDP XR18 double.
Assertions describe the reviewed build, including observed failure states.
They are not release acceptance criteria or evidence of real audio continuity.
"""
import asyncio
import errno
from dataclasses import replace
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from studio import console, service, storage
from studio.room_transport import RoomTransport
from studio.web import SOCKETS, STUDIO, create_app
from test_room_control import Console
from test_service import PAYLOAD, record

TAKE = {"session": PAYLOAD["session"], "take": "take-0001"}
LOOPBACK = "127.0.0.1"


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    async def skip_external_poll(self):
        pass

    def no_discovery(*args, **kwargs):
        pytest.fail("Unexpected mixer discovery")

    monkeypatch.setattr(console, "discover", no_discovery)
    for poll in ("_poll_sharing", "_poll_backups", "_poll_health"):
        monkeypatch.setattr(service.Studio, poll, skip_external_poll)


async def wait_until(condition, timeout=4):
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(.02)


async def post(client, action, payload=None, expected=200):
    async with client.post("/api/" + action, json=payload or {},
                           headers={"X-Studio-Client": "1"}) as response:
        body = await response.json()
        assert response.status == expected, body
        return body


def saved_files(studio):
    """Compare both the selected take and the original WAV contents."""
    directory = studio.storage.generation(**TAKE)
    waves = {p: p.read_bytes() for p in directory.glob("*.wav")}
    assert len(waves) == len(PAYLOAD["channels"])
    return {**waves, directory.parent / "take.json": (directory.parent / "take.json").read_bytes()}


async def begin_overwrite(studio):
    await record(studio)
    original = saved_files(studio)
    studio.engine.frames *= 2  # distinguish an accidental replacement
    await studio.command("arm", {**PAYLOAD, **TAKE, "mode": "overwrite"})
    await studio.command("start", {})
    return original, {**TAKE, "generation": studio.active["generation"]}


async def test_browser_transport_lost_during_capture(config, fake_engine):
    transports = []

    @web.middleware
    async def observe(request, handler):
        if request.path == "/ws":
            transports.append(request.transport)
        return await handler(request)

    app = create_app(config, fake_engine)
    app.middlewares.insert(0, observe)
    async with TestClient(TestServer(app, host=LOOPBACK)) as client:
        studio = app[STUDIO]
        await post(client, "arm", PAYLOAD)
        active = (await post(client, "start"))["active"]
        ws = await client.ws_connect("/ws")
        assert (await ws.receive_json(timeout=2))["active"] == active
        offset = len(fake_engine.calls)
        transports[0].abort()  # no WebSocket close handshake
        await wait_until(lambda: not app[SOCKETS])
        fake_engine.frames *= 2
        await wait_until(lambda: studio.engine_status.get("frames") == fake_engine.frames)
        status = await (await client.get("/api/status")).json()
        assert status["state"] == "recording" and status["active"] == active
        back = await client.ws_connect("/ws")
        snapshot = await back.receive_json(timeout=2)
        assert snapshot["state"] == "recording" and snapshot["active"] == active
        assert snapshot["engine"]["frames"] == fake_engine.frames
        assert {op for op, _ in fake_engine.calls[offset:]} == {"status"}
        await post(client, "stop")
        saved = studio.storage.manifest(**TAKE)
        assert saved["generation"] == active["generation"] and saved["frames"] == fake_engine.frames
        await back.close()


class DroppableConsole(Console):
    drop = False
    lost = 0

    def datagram_received(self, data, addr):
        if self.drop:
            self.lost += 1
        else:
            super().datagram_received(data, addr)


async def test_room_udp_blackout_and_readback_during_capture(config, fake_engine, fake_mixer, monkeypatch):
    peer = DroppableConsole()
    fake_mixer["device"] = peer.values["/xinfo"][1]
    monkeypatch.setattr(service, "read_names", lambda ip: [])
    monkeypatch.setattr(service, "read_routing", lambda ip: dict(fake_mixer))
    app = create_app(replace(config, mixer_ip=LOOPBACK), fake_engine)
    studio = app[STUDIO]
    transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
        lambda: peer, local_addr=(LOOPBACK, 0))
    try:
        port = transport.get_extra_info("sockname")[1]
        studio.room.factory = lambda host, expected: RoomTransport(LOOPBACK, expected, port)
        async with TestClient(TestServer(app, host=LOOPBACK)) as client:
            await post(client, "arm", PAYLOAD)
            active = (await post(client, "start"))["active"]
            initial = await post(client, "room", {"destination": "main"})
            assert initial["ready"]
            offset = len(fake_engine.calls)
            peer.drop = True
            await wait_until(lambda: studio.room.error, timeout=7)
            assert peer.lost and "did not answer" in studio.room.error
            status = await (await client.get("/api/status")).json()
            assert status["room"]["main"]["ready"] is False
            # Observation: general console status retains its last verified state.
            assert status["console"]["state"] == "online"
            assert status["state"] == "recording" and status["active"] == active
            assert status["engine"]["mode"] == "recording"
            peer.drop = False
            restored = await post(client, "room", {"destination": "main", "refresh": True})
            assert restored["ready"] and restored["identity"] == initial["identity"]
            assert restored["epoch"] > initial["epoch"]
            assert {op for op, _ in fake_engine.calls[offset:]} == {"status"}
            assert not peer.writes and len(fake_mixer["switches"]) == 1
            await post(client, "stop")
            assert studio.storage.manifest(**TAKE)["generation"] == active["generation"]
    finally:
        transport.close()


async def test_reserve_exhausted_mid_overwrite(config, fake_engine, monkeypatch):
    app = create_app(replace(config, reserve_bytes=1024), fake_engine)
    async with TestClient(TestServer(app, host=LOOPBACK)) as client:
        studio = app[STUDIO]
        original, target = await begin_overwrite(studio)
        usage = storage.shutil.disk_usage(config.drive)
        with monkeypatch.context() as patch:
            patch.setattr(storage.shutil, "disk_usage", lambda path: usage._replace(free=1023))
            await wait_until(lambda: studio.state == "idle")
            status = await (await client.get("/api/status")).json()
        assert "reserve" in status["error"] and status["active"] is None
        assert fake_engine.mode == "idle" and saved_files(studio) == original
        attempt, = studio.storage.takes(TAKE["session"])[0]["attempts"]
        assert attempt["generation"] == target["generation"] and attempt["status"] == "incomplete"


@pytest.mark.parametrize("persistent", [False, True], ids=["manifest-only", "also-attempt-marker"])
async def test_enospc_before_manifest_replace(config, fake_engine, monkeypatch, persistent):
    app = create_app(config, fake_engine)
    async with TestClient(TestServer(app, host=LOOPBACK)) as client:
        studio = app[STUDIO]
        original, target = await begin_overwrite(studio)
        real_open = Path.open
        failed = []

        def full_disk(path, mode="r", *args, **kwargs):
            names = (".take.json.", ".attempt.json.") if persistent else (".take.json.",)
            if mode == "x" and path.is_relative_to(config.drive) and path.name.startswith(names):
                failed.append(path.name)
                raise OSError(errno.ENOSPC, "No space left on device")
            return real_open(path, mode, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(Path, "open", full_disk)
            error = await post(client, "stop", expected=503)
        assert "No space" in error["error"] and len(failed) == (2 if persistent else 1)
        assert studio.state == fake_engine.mode == "idle" and saved_files(studio) == original
        attempt, = studio.storage.takes(TAKE["session"])[0]["attempts"]
        assert attempt["generation"] == target["generation"]
        assert attempt["status"] == ("recording" if persistent else "incomplete")
        if persistent:
            await post(client, "recovery-info", target, expected=409)
    async with TestClient(TestServer(create_app(config, fake_engine), host=LOOPBACK)) as restarted:
        recovered = await post(restarted, "recovery-info", target)
        assert recovered["frames"] == fake_engine.frames
        assert saved_files(restarted.app[STUDIO]) == original


async def test_sync_error_after_manifest_replace_characterizes_ambiguous_commit(config, fake_engine, monkeypatch):
    """A 503 can coincide with the replacement already selected on disk."""
    app = create_app(config, fake_engine)
    async with TestClient(TestServer(app, host=LOOPBACK)) as client:
        studio = app[STUDIO]
        original, target = await begin_overwrite(studio)
        take_dir = studio.storage.take_path(**TAKE)
        real_sync = storage.sync_dir

        def fail_sync(path):
            if path == take_dir:
                raise OSError(errno.EIO, "Injected directory sync failure")
            real_sync(path)

        with monkeypatch.context() as patch:
            patch.setattr(storage, "sync_dir", fail_sync)
            error = await post(client, "stop", expected=503)
        assert "sync failure" in error["error"]
        item, = studio.storage.takes(TAKE["session"])
        attempt, = item["attempts"]
        assert item["status"] == "complete" and attempt["status"] == "incomplete"
        assert item["generation"] == attempt["generation"] == target["generation"]
        assert all(path.read_bytes() == data for path, data in original.items() if path.suffix == ".wav")
    # This is a service restart on the same filesystem, not a power-cycle.
    async with TestClient(TestServer(create_app(config, fake_engine), host=LOOPBACK)) as restarted:
        item, = restarted.app[STUDIO].storage.takes(TAKE["session"])
        assert item["generation"] == target["generation"] and not item["attempts"]
        assert all(not path.exists() for path in original if path.suffix == ".wav")


async def test_graceful_web_shutdown_finalises_capture(config, fake_engine):
    app = create_app(config, fake_engine)
    async with TestClient(TestServer(app, host=LOOPBACK)) as client:
        await post(client, "arm", PAYLOAD)
        active = (await post(client, "start"))["active"]
        assert fake_engine.mode == "recording"
    assert fake_engine.mode == "idle"
    async with TestClient(TestServer(create_app(config, fake_engine), host=LOOPBACK)) as restarted:
        status = await (await restarted.get("/api/status")).json()
        item, = restarted.app[STUDIO].storage.takes(TAKE["session"])
        assert status["state"] == "idle" and not item["attempts"]
        assert item["generation"] == active["generation"] and item["status"] == "complete"


async def test_new_owner_stops_orphan_and_recovers_copy(config, fake_engine):
    # Construct the lost owner's state without background tasks or graceful close.
    original, target = await begin_overwrite(service.Studio(config, fake_engine))
    assert fake_engine.mode == "recording"
    offset = len(fake_engine.calls)
    async with TestClient(TestServer(create_app(config, fake_engine), host=LOOPBACK)) as restarted:
        studio = restarted.app[STUDIO]
        assert fake_engine.calls[offset][0] == "stop" and fake_engine.mode == studio.state == "idle"
        assert saved_files(studio) == original
        attempt, = studio.storage.takes(TAKE["session"])[0]["attempts"]
        assert attempt["status"] == "incomplete" and attempt["error"] == "Service stopped before commit"
        assert attempt["generation"] == target["generation"]
        info = await post(restarted, "recovery-info", target)
        assert info["frames"] == fake_engine.frames
        recovered = await post(restarted, "recover-take", {**target, "confirmed": True})
        assert recovered["take"] == "take-0002" and recovered["status"] == "complete"
        assert recovered["frames"] == info["frames"] and saved_files(studio) == original
        assert studio.storage.takes(TAKE["session"])[0]["attempts"] == [attempt]


async def test_startup_stop_unavailable_then_engine_returns_recording(config, fake_engine, monkeypatch):
    """Characterize the case where the orphan cannot be stopped on the first try."""
    original, target = await begin_overwrite(service.Studio(config, fake_engine))
    call = fake_engine.call
    commands = []

    async def miss_first_stop(command, **values):
        commands.append(command)
        if commands == ["stop"]:
            raise storage.StudioError("Audio engine unavailable: injected startup interruption")
        return await call(command, **values)

    monkeypatch.setattr(fake_engine, "call", miss_first_stop)
    async with TestClient(TestServer(create_app(config, fake_engine), host=LOOPBACK)) as restarted:
        studio = restarted.app[STUDIO]
        await wait_until(lambda: commands.count("status") >= 3)
        status = await (await restarted.get("/api/status")).json()
        assert status["state"] == "idle" and status["active"] is None
        assert status["engine_online"] and status["engine"]["mode"] == "recording"
        assert "startup interruption" in status["error"] and commands.count("stop") == 1
        attempt, = studio.storage.takes(TAKE["session"])[0]["attempts"]
        assert attempt["generation"] == target["generation"] and attempt["status"] == "incomplete"
        assert saved_files(studio) == original
        await post(restarted, "stop")
        assert fake_engine.mode == "idle"
