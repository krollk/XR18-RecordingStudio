import asyncio
import copy
from dataclasses import replace
import socket
import struct
import threading

import pytest

from studio import service
from studio.mixer import osc_string
from studio.routing import RoutingClient, apply_routing, identify, parse, profile
from studio.service import Studio
from studio.storage import StudioError, read_json
from test_service import PAYLOAD


@pytest.fixture
def mixer_peer():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.settimeout(.05)
    state = {"values": profile("recording"), "writes": [], "reject": None,
             "drop_once": None, "missing": None, "errors": []}
    stopped = threading.Event()

    def run():
        while not stopped.is_set():
            try:
                packet, addr = sock.recvfrom(4096)
            except socket.timeout:
                continue
            try:
                path, values = parse(packet)
                if values:
                    assert path in state["values"] and len(values) == 1 and type(values[0]) is int
                    state["writes"].append((path, values[0]))
                    if path == state["drop_once"]:
                        state["drop_once"] = None
                        continue
                    if (path, values[0]) != state["reject"]:
                        state["values"][path] = values[0]
                    sock.sendto(packet, addr)  # Echo alone must not count as readback.
                elif path == "/xinfo":
                    sock.sendto(osc_string(path) + osc_string(",ssss") + b"".join(
                        osc_string(v) for v in ["127.0.0.1", "Mixer-test", "XR18V2", "1.26"]), addr)
                elif path != state["missing"]:
                    assert path in state["values"]
                    sock.sendto(osc_string(path) + osc_string(",i") + struct.pack(">i", state["values"][path]), addr)
            except Exception as error:
                state["errors"].append(error)
                break

    thread = threading.Thread(target=run)
    thread.start()
    yield sock.getsockname()[1], state
    stopped.set()
    thread.join(1)
    sock.close()
    assert not state["errors"]


def test_real_udp_switch_readback_retry_and_restore(mixer_peer):
    port, state = mixer_peer
    with RoutingClient("127.0.0.1", port, timeout=.08) as client:
        original = client.snapshot()
        state["drop_once"] = "/ch/01/preamp/rtnsw"
        client.write(profile("playback"))
        assert identify(client.snapshot()["values"]) == "playback"
        client.write(original["values"])
        assert client.snapshot() == original


def test_failed_write_rolls_back_and_prewrite_failure_sends_no_writes(mixer_peer, monkeypatch):
    port, state = mixer_peer
    original = copy.deepcopy(state["values"])
    real_client = RoutingClient
    import studio.routing as routing
    monkeypatch.setattr(routing, "RoutingClient", lambda host, *args: real_client(host, port, timeout=.06))
    saved = []
    state["reject"] = ("/ch/03/preamp/rtnsw", 1)
    with pytest.raises(OSError, match="Previous routing restored and verified"):
        apply_routing("127.0.0.1", profile("playback"), saved.append)
    assert saved[0]["values"] == original and state["values"] == original
    state["writes"].clear()

    def cannot_save(before):
        raise OSError("Backup disk is unwritable")

    with pytest.raises(OSError, match="unwritable"):
        apply_routing("127.0.0.1", profile("playback"), cannot_save)
    assert not state["writes"]
    with pytest.raises(OSError, match="different mixer"):
        apply_routing("127.0.0.1", profile("playback"), saved.append, "Other mixer")
    assert not state["writes"]


def test_partial_snapshot_cannot_be_used_for_write(mixer_peer, monkeypatch):
    port, state = mixer_peer
    import studio.routing as routing
    real_client = RoutingClient
    monkeypatch.setattr(routing, "RoutingClient", lambda host, *args: real_client(host, port, timeout=.03))
    state["missing"] = "/routing/usb/18/src"
    saved = []
    with pytest.raises(OSError, match="timed out"):
        apply_routing("127.0.0.1", profile("playback"), saved.append)
    assert not state["writes"] and not saved


def test_apply_writes_only_routing_changes_and_still_snapshots_repeats(mixer_peer, monkeypatch):
    port, state = mixer_peer
    import studio.routing as routing
    monkeypatch.setattr(routing, "RoutingClient", lambda host, *args: RoutingClient(host, port, timeout=.06))
    target = profile("playback")
    original = state["values"].copy()
    changes = {key: value for key, value in target.items() if original[key] != value}
    saved = []
    assert apply_routing("127.0.0.1", target, saved.append)["values"] == target
    assert dict(state["writes"]) == changes
    assert state["values"] == target
    assert saved[0]["values"] == original
    state["writes"].clear()
    assert apply_routing("127.0.0.1", target, saved.append)["values"] == target
    assert saved[1]["values"] == target
    assert not state["writes"]


async def test_service_persists_original_across_modes_and_restart(config, fake_engine, monkeypatch):
    cfg = replace(config, mixer_ip="127.0.0.1")
    original = {"device": "Mixer-test", "values": profile("recording")}
    original["values"]["/routing/usb/18/src"] = 1
    current = copy.deepcopy(original)

    def apply(ip, target, save, expected):
        assert expected in (None, "Mixer-test")
        save(copy.deepcopy(current))
        current["values"] = copy.deepcopy(target)
        return copy.deepcopy(current)

    monkeypatch.setattr(service, "apply_routing", apply)
    studio = Studio(cfg, fake_engine)
    await studio.command("routing", {"mode": "playback"})
    assert studio.routing["mode"] == "playback"
    assert read_json(cfg.routing_backup)["values"] == original["values"]
    await studio.command("routing", {"mode": "recording"})
    assert read_json(cfg.routing_backup)["values"] == original["values"]
    assert list(config.drive.iterdir()) == []
    restarted = Studio(cfg, fake_engine)
    assert restarted.routing["backup_available"]
    await restarted.command("routing", {"mode": "restore"})
    assert current == original and not restarted.routing["backup_available"]
    assert read_json(cfg.routing_backup) is None
    # Restoring this custom send must not silently grant Arm permission to replace it.
    with pytest.raises(StudioError, match="custom"):
        await restarted.command("arm", PAYLOAD)
    assert current == original
    monkeypatch.setattr(service, "read_routing", lambda ip: copy.deepcopy(current))
    preview = await restarted.command("prepare-arm", PAYLOAD)
    assert preview["changes"] == [{"path": "/routing/usb/18/src", "before": 1, "after": 17}]
    await restarted.command("arm", {**PAYLOAD, "confirmed": True, "routing_token": preview["token"]})
    with pytest.raises(StudioError):
        await restarted.command("routing", {"mode": "playback"})
    await restarted.command("disarm", {})


@pytest.mark.parametrize("transport", ["armed", "recording", "playing", "paused", "finalising"])
async def test_routing_rejected_during_transport(config, fake_engine, transport, monkeypatch):
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), fake_engine)
    monkeypatch.setattr(service, "apply_routing", lambda *args: pytest.fail("Must not write while transport is active"))
    studio.state = transport
    with pytest.raises(StudioError):
        await studio.command("routing", {"mode": "playback"})
    assert not config.routing_backup.exists()


async def test_route_change_serialises_competing_browser_and_finishes_on_cancellation(config, fake_engine, monkeypatch):
    cfg = replace(config, mixer_ip="127.0.0.1")
    studio = Studio(cfg, fake_engine)
    started, finish = threading.Event(), threading.Event()

    def apply(ip, target, save, expected):
        save({"device": "Mixer-test", "values": profile("recording")})
        started.set()
        finish.wait(2)
        return {"device": "Mixer-test", "values": target}

    monkeypatch.setattr(service, "apply_routing", apply)
    change = asyncio.create_task(studio.command("routing", {"mode": "playback"}))
    assert await asyncio.to_thread(started.wait, 1)
    assert studio.snapshot()["state"] == "routing"
    change.cancel()
    arm = asyncio.create_task(studio.command("arm", PAYLOAD))
    await asyncio.sleep(.02)
    assert not arm.done()
    finish.set()
    with pytest.raises(asyncio.CancelledError):
        await change
    await arm
    assert studio.routing["mode"] == "recording" and studio.routing["backup_available"]
    await studio.command("disarm", {})


async def test_unwritable_backup_or_network_error_is_visible_and_transport_recovers(config, fake_engine, monkeypatch):
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), fake_engine)

    def fail(*args):
        raise OSError("Mixer disconnected; restore not confirmed")

    monkeypatch.setattr(service, "apply_routing", fail)
    with pytest.raises(StudioError, match="disconnected"):
        await studio.command("routing", {"mode": "playback"})
    assert studio.state == "idle" and studio.routing["mode"] == "unknown"
    assert "disconnected" in studio.snapshot()["routing"]["error"]
    with pytest.raises(StudioError, match="disconnected"):
        await studio.command("arm", PAYLOAD)
    assert studio.state == "idle" and studio.armed is None
