"""XRSM-112. Offline LAN observations and control freshness, with no live network."""
import asyncio
from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace
import time

import pytest

from studio import console, room, room_transport, service
from studio.appliance import Appliance
from studio.room import Room, level_paths
from studio.room_transport import RoomTransport
from studio.service import Studio
from studio.storage import StudioError
from test_recovery import load
from test_room_control import Console, request


class Clock:
    """Move only the desk clocks forward. Keep asyncio deadlines on real time."""
    offset = 0

    def monotonic(self):
        return time.monotonic() + self.offset


class MemoryTransport(RoomTransport):
    def __init__(self, host, expected, peer):
        super().__init__(host, expected)
        self.peer = peer

    async def open(self):
        self.peer.opens += 1
        self.transport = SimpleNamespace(close=lambda: None)
        await self.verify_identity()

    def send(self, path, value=None):
        if path in ("/xremote", "/meters"):
            return
        if not self.transport or self.peer.down:
            raise OSError("Simulated mixer link loss")
        if value is not None:
            self.peer.writes.append((path, value))
            self.peer.values[path] = [value]
        self.values[path] = list(self.peer.values[path])
        self.counts[path] = self.counts.get(path, 0) + 1


@pytest.fixture
async def rig(config, fake_engine, monkeypatch):
    clock = Clock()
    for module in (console, room, room_transport):
        monkeypatch.setattr(module, "time", clock)
    monkeypatch.setattr(console, "discover", lambda *a: pytest.fail("Do not probe a real LAN"))
    peer = Console()
    peer.down, peer.opens = False, 0
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), fake_engine)
    studio.room = Room(studio, lambda ip, expected: MemoryTransport(ip, expected, peer))
    try:
        yield studio, peer, clock
    finally:
        await studio.room.close()


async def stop_polling(controls):
    controls.task.cancel()
    await asyncio.gather(controls.task, return_exceptions=True)


async def until(predicate):
    async with asyncio.timeout(2):
        while not predicate():
            await asyncio.sleep(.02)


async def test_names_refresh_cannot_renew_an_expired_desk_identity(rig):
    studio, _, clock = rig
    studio.console.online("Test console")
    clock.offset += 2.6
    studio.console.online()  # Names only. No desk identity returned.
    clock.offset += .5
    view = studio.snapshot(display=True)["console"]
    assert view["state"] == "stale" and view["last_read_age_ms"] >= 3000


@pytest.mark.parametrize("dest", ["main", "6"])
async def test_expired_controls_need_new_levels_and_epoch_even_with_fresh_meters(rig, dest):
    studio, peer, clock = rig
    controls = studio.room
    initial = await controls.command({"destination": dest})
    await stop_polling(controls)
    clock.offset += 3.1
    controls.client.meter_at = clock.monotonic()
    controls.client.last_write = clock.monotonic()
    assert controls.meter_frame()["fresh"]
    status = studio.snapshot(display=True)
    assert not status["room"][dest]["ready"] and not controls.view(dest)["ready"]
    assert status["room"][dest]["read_age_ms"] >= 3000
    assert status["console"]["state"] == "stale"
    assert status["console"]["last_read_age_ms"] >= 3000

    move = request(initial, action="level", kind="input", target=1, db=-15, commit=True)
    with pytest.raises(StudioError):
        await controls.command(move)
    peer.values[level_paths(dest)[0]] = [0.]
    fresh = await controls.command({"destination": dest})
    assert fresh["ready"] and fresh["epoch"] != initial["epoch"]
    assert fresh["actual_db"][0] == -90 and 0 <= fresh["read_age_ms"] < 3000
    with pytest.raises(StudioError):
        await controls.command(move)
    assert not peer.writes


async def test_stale_queued_drag_cannot_be_replayed_by_a_late_sender(rig):
    studio, peer, clock = rig
    controls = studio.room
    view = await controls.command({})
    await stop_polling(controls)
    await controls.command(request(view, action="level", kind="input", target=1, db=-15))
    assert controls.client.pending and controls.leases.active("main")
    clock.offset += 3.1
    # The sender itself has to expire a stale batch, even if nobody read status.
    with pytest.raises((OSError, StudioError)):
        await controls.client.flush()
    assert not peer.writes and not controls.client.pending
    assert not controls.view("main")["ready"] and not controls.leases.active("main")


@pytest.mark.parametrize("kind", ["input", "master"])
async def test_long_drag_stays_fresh_from_its_own_verified_reads(rig, kind):
    studio, peer, clock = rig
    controls = studio.room
    view = await controls.command({})
    await stop_polling(controls)
    for db in range(-11, -19, -1):
        clock.offset += .9
        view = await controls.command(request(view, action="level", kind=kind, target=1, db=db))
        await controls.client.flush()
        assert controls.view("main")["ready"]
    assert len(peer.writes) == 8
    view = await controls.command(request(view, action="level", kind=kind, target=1, db=-18, commit=True))
    assert view["ready"] and not controls.leases.active("main")


async def test_stop_owns_the_pending_drag_while_waiting_for_desk_readback(rig, monkeypatch):
    studio, peer, _ = rig
    controls = studio.room
    studio.state = "songs"
    studio.click_return.backup = {"device": "Test console", "values": {}}
    view = await controls.command({})
    original = controls.client._check_batch

    async def delayed(batch):
        await original(batch)
        # Let the poller run during the Stop transaction's verified flush.
        await asyncio.sleep(.08)

    monkeypatch.setattr(controls.client, "_check_batch", delayed)
    await controls.command(request(view, action="level", kind="input", target=1, db=-14))
    observed = []
    await studio._click_operation(lambda *_: observed.append(list(peer.writes)))
    assert len(observed) == 1 and observed[0] == peer.writes and len(peer.writes) == 1
    assert not controls.client.pending and not controls.rooms["main"]["dirty"]


async def test_delayed_drag_cannot_be_renewed_by_a_different_identity_read(rig):
    studio, peer, clock = rig
    controls = studio.room
    view = await controls.command({})
    await stop_polling(controls)
    clock.offset += 2
    await controls.command(request(view, action="level", kind="master", db=-15))
    clock.offset += 1.1
    await controls.client.verify_identity()
    assert not controls.view("main")["ready"]
    with pytest.raises(StudioError):
        await controls.client.flush()
    assert not peer.writes and not controls.client.pending


async def test_read_only_heartbeat_continues_while_recording_without_a_room(rig, monkeypatch):
    studio, peer, _ = rig
    studio.state = studio.engine.mode = "recording"
    monkeypatch.setattr(service, "read_identity", lambda ip: {"device": "Test desk"})
    task = asyncio.create_task(studio._poll_names())
    try:
        await until(lambda: studio.snapshot(display=True)["console"]["state"] == "online")
        assert studio.console.expected == "Test desk" and not studio.engine.calls and not peer.writes
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_room_outage_overrides_background_console_status_without_stopping_audio(rig):
    studio, peer, _ = rig
    controls = studio.room
    view = await controls.command({})
    await stop_polling(controls)
    studio.state = studio.engine.mode = "recording"
    studio.active = {"generation": "gen-test"}
    await controls.command(request(view, action="level", kind="master", db=-22))
    peer.down = True
    with pytest.raises(OSError):
        await controls.client.verify_identity()
    # A separate successful status probe cannot revive the failed Room transport.
    studio.console.online(view["identity"])
    state = studio.snapshot(display=True)
    assert state["console"]["state"] == "offline"
    assert not state["room"]["main"]["ready"] and not controls.client.pending
    assert not controls.leases.active("main")
    assert state["state"] == "recording" and state["active"] == {"generation": "gen-test"}
    assert not studio.engine.calls and not peer.writes


async def test_repeated_readers_share_bounded_backoff_until_a_fresh_snapshot(rig):
    studio, peer, clock = rig
    controls = studio.room
    peer.down = True
    delays = []
    for attempt in range(7):
        for _ in range(3):
            with pytest.raises((OSError, StudioError)):
                await controls.command({"destination": "main"})
        assert peer.opens == attempt + 1
        status = studio.snapshot(display=True)["console"]
        assert status["state"] == "offline"
        delays.append(status["retry_seconds"])
        assert 0 < delays[-1] <= 30
        clock.offset += delays[-1] + .1
    assert delays == sorted(delays) and delays[0] < delays[-1]

    peer.down = False
    peer.values[level_paths("main")[1]] = [0.]
    new = await controls.command({"destination": "main"})
    status = studio.snapshot(display=True)["console"]
    assert new["ready"] and new["actual_db"][1] == -90
    assert status["state"] == "online" and status["device"] == new["identity"]
    assert status["retry_seconds"] == 0 and 0 <= status["last_read_age_ms"] < 3000
    assert not peer.writes


async def test_reader_reconnects_without_browser_write_and_rejects_replacement(rig):
    studio, peer, clock = rig
    controls = studio.room
    initial = await controls.command({"destination": "1"})
    peer.down = True
    controls.last_poll = 0
    await until(lambda: controls.error)
    assert not controls.view("1")["ready"]
    peer.down = False
    peer.values["/xinfo"][1] = "Wrong desk"
    opens = peer.opens
    clock.offset += 31
    await until(lambda: peer.opens > opens)
    assert not controls.view("1")["ready"] and not peer.writes

    peer.values["/xinfo"][1] = initial["identity"]
    peer.values[level_paths("1")[1]] = [0.]
    clock.offset += 31
    await until(lambda: controls.view("1")["ready"])
    new = controls.view("1")
    assert new["identity"] == initial["identity"] and new["epoch"] != initial["epoch"]
    assert new["actual_db"][1] == -90 and not peer.writes
    with pytest.raises(StudioError):
        await controls.command(request(initial, action="level", kind="master", db=-15, commit=True))
    assert not peer.writes


async def test_long_outage_rechecks_identity_even_after_destination_polling_lapses(rig):
    studio, peer, clock = rig
    controls = studio.room
    original = await controls.command({"destination":"main"})
    peer.down = True
    controls.last_poll = 0
    await until(lambda: controls.error)
    peer.down = False
    peer.values[level_paths("main")[0]] = [0.]
    clock.offset += 125
    await until(lambda: controls.console_status()["state"] == "online")
    fresh = await controls.command({"destination":"main"})
    assert fresh["ready"] and fresh["epoch"] != original["epoch"]
    assert fresh["actual_db"][0] == -90 and not peer.writes


async def test_failed_appliance_socket_drops_obsolete_link_and_address(tmp_path):
    helper = Appliance(tmp_path / "absent.sock")
    initial = dict(helper.state)
    with pytest.raises(StudioError):
        await helper.call("status")
    assert helper.state == initial  # An unchanged outage stays a compact frame.
    helper.state.update(available=True, links=[{"interface":"eth0","carrier":True}],
                        network=[{"interface":"eth0","address":"192.168.5.6"}])
    with pytest.raises(StudioError):
        await helper.call("status")
    assert not helper.state["available"]
    assert helper.state["links"] is None and not helper.state["network"]


@pytest.fixture
def appliance(tmp_path, monkeypatch):
    helper = load(Path("appliance-control.py"))
    monkeypatch.setattr(helper, "RELEASES", tmp_path / "no-releases")
    monkeypatch.setattr(helper, "clock_status", lambda: {})
    monkeypatch.setattr(helper, "releases_state", lambda: {})
    monkeypatch.setattr(helper, "studio_config", lambda: {})
    monkeypatch.setattr(helper, "recording_mount", lambda _: (_ for _ in ()).throw(OSError("No drive")))
    monkeypatch.setattr(helper, "unit_properties", lambda *args: {"ActiveState": "inactive"})
    monkeypatch.setattr(helper.socket, "gethostname", lambda: "studio-test")
    monkeypatch.setattr(helper.socket, "getaddrinfo", lambda *a: pytest.fail("No DNS dependency"))
    return helper


def inspect_network(appliance, monkeypatch, data):
    def run(args, **kwargs):
        if args[0] == "vcgencmd":
            raise FileNotFoundError
        assert args[0] == "ip" and "-j" in args and kwargs["timeout"] <= 2
        if data is None:
            raise OSError("Link information unavailable")
        return SimpleNamespace(stdout=json.dumps(data))
    monkeypatch.setattr(appliance.subprocess, "run", run)
    return appliance.status(), appliance.recovery_status()


@pytest.mark.parametrize("link,leased", [(False, False), (True, False), (False, True), (True, True)])
def test_link_and_lease_are_independent_of_web_drive_and_wan(appliance, monkeypatch, link, leased):
    address = {"family": "inet", "local": "192.168.6.10", "scope": "global"}
    interfaces = [
        {"ifname": "lo", "flags": ["UP", "LOOPBACK"], "addr_info": []},
        {"ifname": "eth0", "flags": ["UP", "LOWER_UP" if link else "NO-CARRIER"],
         "addr_info": [address] if leased else []},
    ]
    studio, recovery = inspect_network(appliance, monkeypatch, interfaces)
    for state in (studio, recovery):
        assert state["links"] == [{"interface": "eth0", "carrier": link}]
        expected = [{"interface": "eth0", "address": address["local"]}] if link and leased else []
        assert state["network"] == expected and state["hostname"] == "studio-test"
    assert recovery["services"]["web"] == "inactive" and recovery["drive"]["state"] == "unverified"


def test_never_advertise_tentative_expired_or_non_lan_addresses(appliance, monkeypatch):
    entries = [
        {"local": "127.0.0.1"}, {"local": "0.0.0.0"}, {"local": "169.254.1.2"},
        {"local": "192.168.6.11", "tentative": True}, {"local": "192.168.6.12", "valid_life_time": 0},
        {"local": "not-an-ip"}, {"local": "224.0.0.1"}, {"local": "fe80::1", "family": "inet6"},
        {"local": "192.168.6.13"},
    ]
    data = [{"ifname": "wlan0", "flags": ["UP", "LOWER_UP"],
             "addr_info": [{"family":"inet", "scope":"global", **a} for a in entries]}]
    for result in inspect_network(appliance, monkeypatch, data):
        assert result["network"] == [{"interface":"wlan0", "address":"192.168.6.13"}]


def test_network_inspection_failure_is_unknown_and_recovery_stays_available(appliance, monkeypatch):
    for result in inspect_network(appliance, monkeypatch, None):
        assert result["ok"] and result["links"] is None and result["network"] == []


@pytest.mark.parametrize("web", ["inactive", "unresponsive", "active"])
def test_recovery_exposes_only_current_controller_and_desk_observations(monkeypatch, web):
    recovery = load(Path("recovery/recovery-api.py"))
    links = [{"interface": "eth0", "carrier": True}]
    addresses = [{"interface": "eth0", "address": "192.168.6.10"}]
    monkeypatch.setattr(recovery, "appliance_call", lambda _: {
        "ok": True, "services": {"web": "inactive" if web == "inactive" else "active"},
        "links": links, "network": addresses, "hostname":"studio-test",
        "drive": {"state": "missing"}, "can_retry": False, "can_check": False,
    })
    observation = {"device": "Test desk", "state": "offline", "last_read_age_ms": 4450, "retry_seconds": 2}

    def status():
        assert web != "inactive"
        return ({"state": "idle", "session": "private", "console": {**observation, "error": "private"}}
                if web == "active" else None)

    monkeypatch.setattr(recovery, "studio_status", status)
    result = recovery.recovery_status()
    assert result["services"]["web"] == web
    assert result["links"] == links and result["network"] == addresses
    if web == "active":
        assert result["console"] == observation
    else:
        assert result["console"]["state"] == "unknown" and result["console"]["last_read_age_ms"] is None
    assert "private" not in json.dumps(result)
