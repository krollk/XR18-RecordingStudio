"""XRSM-105 characterization probes, for a scratch copy with the Studio test suite.

These assertions document observed behavior, including undesirable outcomes.
A passing probe named "reproduces" means the issue was reproduced.
No real mixer, recording, playback engine, or device discovery is used.
"""
import asyncio
import copy
import time
from dataclasses import replace
from pathlib import Path

import pytest

from studio import service
from studio.room import Room, level_paths, master_path
from studio.room_math import from_wire
from studio.room_transport import RoomTransport
from studio.routing import RoutingFailure, parse, profile
from studio.storage import StudioError, atomic_json, read_json
from test_room_control import Console, request


class Peer(Console):
    """The existing loopback console, with selective packet loss and a write log."""

    def __init__(self):
        super().__init__()
        self.offline = False
        self.silent_reads = set()
        self.dropped = []
        self.accepted = []

    def datagram_received(self, data, addr):
        path, args = parse(data)
        if self.offline or (not args and path in self.silent_reads):
            self.dropped.append((path, args))
            return
        if args and path not in ("/meters", "/xremote"):
            self.accepted.append((self.values["/xinfo"][1], path, from_wire(args[0])))
        super().datagram_received(data, addr)


@pytest.fixture
async def desk(config, fake_engine):
    peer = Peer()
    host = "127.0.0.1"
    transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
        lambda: peer, local_addr=(host, 0)
    )
    port = transport.get_extra_info("sockname")[1]
    studio = service.Studio(replace(config, mixer_ip=host), fake_engine)
    studio.console.online(peer.values["/xinfo"][1])
    room = Room(studio, lambda ip, expected: RoomTransport(ip, expected, port))
    studio.room = room
    # Start just after a status poll. The initial connect still reads /xinfo.
    room.last_poll = room.last_identity = time.monotonic()
    try:
        yield room, peer
    finally:
        await room.close()
        transport.close()


def move(view, db, *, commit=True, kind="input"):
    target = "master" if kind == "master" else 1
    return request(view, action="level", kind=kind, target=target, db=db, commit=commit)


async def test_loss_during_drag_then_reconnect_discards_gesture(desk):
    room, peer = desk
    initial = await room.command({"destination": "main"})
    peer.offline = True
    dragging = await room.command(move(initial, -20, commit=False))
    # Make the next scheduled identity check due. Leave transport retries intact.
    room.last_identity = room.last_poll = time.monotonic() - 6
    await asyncio.wait_for(room.task, timeout=6)
    assert any(path == level_paths("main")[0] and args for path, args in peer.dropped)
    assert sum(path == "/xinfo" for path, _ in peer.dropped) == 3
    assert "did not answer" in room.error
    assert room.epoch != initial["epoch"] and not room.leases.active("main")
    assert not room.client.pending and room.client.transport is None
    assert not room.view("main")["ready"]
    peer.offline = False
    peer.values["/xinfo"][1] = "Replacement"
    with pytest.raises(StudioError, match="different mixer"):
        await room.command({"destination": "main"})
    peer.values["/xinfo"][1] = initial["identity"]
    fresh = await room.command({"destination": "main"})
    assert fresh["ready"] and fresh["actual_db"][0] == -10
    with pytest.raises(StudioError, match="connection changed"):
        await room.command(move(dragging, -18))
    assert not peer.accepted


async def test_reproduces_write_to_changed_identity_before_poll(desk):
    room, peer = desk
    initial = await room.command({"destination": "main"})
    dragging = await room.command(move(initial, -15, commit=False))
    # A different /xinfo name now answers at the same address, with identical levels.
    peer.values["/xinfo"][1] = "Replacement"
    committed = await room.command(move(dragging, -20))
    assert peer.accepted == [("Replacement", level_paths("main")[0], -20)]
    assert committed["ready"] and committed["identity"] == initial["identity"]
    assert committed["actual_db"][0] == -20
    room.last_identity = room.last_poll = time.monotonic() - 6
    await asyncio.wait_for(room.task, timeout=4)
    assert "identity changed" in room.error
    assert room.client.transport is None and room.epoch != initial["epoch"]
    with pytest.raises(StudioError, match="different mixer"):
        await room.command({"destination": "main"})
    assert len(peer.accepted) == 1


@pytest.mark.parametrize("dest", ["main", "1", "2", "3", "4", "5", "6"])
async def test_reproduces_external_cut_undone_by_unrelated_input_after_master(desk, dest):
    room, peer = desk
    initial = await room.command({"destination": dest})
    first, second = level_paths(dest)[:2]
    # Another controller takes input 2 fully down before the master commit.
    peer.values[second] = [0.0]
    master = await room.command(move(initial, -15, kind="master"))
    assert peer.accepted == [(initial["identity"], master_path(dest), -15)]
    assert master["actual_db"][1] == -90 and master["value"]["bases"][1] == -10
    # The user adjusts only input 1. Check every write received by the UDP peer.
    adjusted = await room.command(move(master, -20))
    assert [(path, db) for _, path, db in peer.accepted[1:]] == [(first, -20), (second, -10)]
    assert adjusted["ready"] and adjusted["actual_db"][:2] == [-20, -10]
    assert peer.values[second] == [0.5]


async def test_external_cut_without_master_commit_is_preserved(desk):
    room, peer = desk
    initial = await room.command({"destination": "main"})
    first, second = level_paths("main")[:2]
    peer.values[second] = [0.0]
    with pytest.raises(StudioError, match="did not confirm"):
        await room.command(move(initial, -20))
    recovered = await room.command({"destination": "main"})
    assert recovered["ready"] and recovered["actual_db"][:2] == [-20, -90]
    assert peer.accepted == [(initial["identity"], first, -20)]
    assert peer.values[second] == [0.0]


async def test_accepted_write_missing_readback_reconciles_without_replay(desk):
    room, peer = desk
    initial = await room.command({"destination": "main"})
    first = level_paths("main")[0]
    # Accept the write and its ordinary echo, then drop explicit read responses.
    peer.silent_reads.add(first)
    with pytest.raises(OSError, match="did not answer"):
        await room.command(move(initial, -20))
    assert peer.dropped == [(first, [])] * 3
    assert not room.view("main")["ready"] and not room.rooms["main"]["dirty"]
    assert not room.client.pending and not room.leases.active("main")
    assert from_wire(peer.values[first][0]) == -20
    peer.silent_reads.clear()
    recovered = await room.command({"destination": "main"})
    assert recovered["ready"] and recovered["value"]["bases"][0] == -20
    assert peer.accepted == [(initial["identity"], first, -20)]


async def test_external_edit_to_same_channel_between_drag_and_release(desk):
    room, peer = desk
    initial = await room.command({"destination": "main"})
    first = level_paths("main")[0]
    dragging = await room.command(move(initial, -15, commit=False))
    await room.client.flush()
    assert peer.accepted == [(initial["identity"], first, -15)]
    peer.values[first] = [0.0]
    with pytest.raises(StudioError, match="did not confirm"):
        await room.command(move(dragging, -15))
    assert not room.view("main")["ready"] and not room.leases.active("main")
    recovered = await room.command({"destination": "main"})
    assert recovered["ready"] and recovered["value"]["bases"][0] == -90
    assert peer.values[first] == [0.0] and len(peer.accepted) == 1


async def test_reproduces_usb_route_after_play_failure_and_checks_return_live(
    config, fake_engine, fake_mixer, monkeypatch
):
    studio = service.Studio(replace(config, mixer_ip="127.0.0.1"), fake_engine)
    # A readable manifest pointing at a missing track. No audio files are created.
    selected = {"session": "Fixture", "take": "take-0001"}
    directory = studio.storage.take_path(**selected)
    directory.mkdir(parents=True)
    atomic_json(directory / "take.json", {
        "generation": "gen-" + "a" * 32, "frames": 4800, "sample_rate": 48000,
        "channels": [{"input": 1, "name": "Fixture"}],
    })
    fake_mixer["values"]["/ch/01/config/insrc"] = 3
    original = copy.deepcopy(fake_mixer["values"])
    monkeypatch.setattr(service, "read_routing", lambda ip: copy.deepcopy(fake_mixer))
    original_call = fake_engine.call
    calls = []

    async def fail_play(command, **kwargs):
        calls.append(command)
        if command == "play":
            assert not Path(kwargs["tracks"][0]["path"]).exists()
            assert fake_mixer["values"] == profile("playback")
            assert read_json(studio.live_path)["values"] == original
            raise StudioError("Injected track open failure")
        return await original_call(command, **kwargs)

    monkeypatch.setattr(fake_engine, "call", fail_play)
    with pytest.raises(StudioError, match="Injected track open failure"):
        await studio.command("play", selected)
    assert calls == ["play", "stop"]
    state = studio.snapshot()
    assert state["state"] == fake_engine.mode == "idle"
    assert state["routing"]["mode"] == "playback"
    assert state["soundcheck"]["active"] and state["soundcheck"]["return_available"]
    assert fake_mixer["values"] == profile("playback")
    saved = read_json(studio.live_path)
    assert saved == {"device": fake_mixer["device"], "values": original}

    # Reconstruct Studio from the temporary state, without starting system pollers.
    restarted = service.Studio(studio.config, fake_engine)
    assert restarted.snapshot()["soundcheck"]["return_available"]
    with monkeypatch.context() as patch:
        def fail_restore(*args):
            raise RoutingFailure("Injected restore verification failure")
        patch.setattr(service, "apply_routing", fail_restore)
        with pytest.raises(StudioError, match="Injected restore verification failure"):
            await restarted.command("return-live", {})
    assert restarted.snapshot()["routing"]["mode"] == "unknown"
    assert read_json(studio.live_path) == saved

    # A later retry restores custom live inputs, preserving external USB send changes.
    fake_mixer["values"]["/routing/usb/01/src"] = 4
    retry = service.Studio(studio.config, fake_engine)
    restored = await retry.command("return-live", {})
    assert fake_mixer["values"] == {**original, "/routing/usb/01/src": 4}
    assert not restored["soundcheck"]["return_available"]
    assert read_json(studio.live_path) is None
