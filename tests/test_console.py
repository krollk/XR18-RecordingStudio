import asyncio
from dataclasses import replace
import socket
import threading

import pytest

from studio import console, service
from studio.console import ConsoleLink, discover
from studio.mixer import osc_string, parse_strings, query
from studio.routing import RoutingFailure, profile
from studio.service import Studio
from studio.storage import StudioError, atomic_json, read_json
from test_service import PAYLOAD, record


def test_interface_enumeration_uses_inet_socket_queries():
    import ipaddress
    for local, broadcast in console.interfaces():
        assert not ipaddress.IPv4Address(local).is_loopback
        assert ipaddress.IPv4Address(broadcast)


def test_discovery_uses_read_only_queries_and_retries_lost_identification():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0)); sock.settimeout(.05)
    stopped, packets = threading.Event(), []
    def peer():
        while not stopped.is_set():
            try:
                raw, address = sock.recvfrom(4096)
            except socket.timeout:
                continue
            packets.append(raw)
            if len(packets) == 1:
                continue
            sock.sendto(b"invalid", address)
            values = ["127.0.0.1", "Our XR18", "XR18V2", "1.26"]
            sock.sendto(osc_string("/xinfo") + osc_string(",ssss") + b"".join(map(osc_string,values)), address)
    thread = threading.Thread(target=peer); thread.start()
    try:
        result = discover("127.0.0.1", "Our XR18", timeout=.08, networks=[("127.0.0.1","127.0.0.1")], port=sock.getsockname()[1])
        assert result["device"] == "Our XR18" and result["ip"] == "127.0.0.1"
        assert len(packets) == 2 and all(p == query("/xinfo") for p in packets)
    finally:
        stopped.set(); thread.join(1); sock.close()


async def test_reconnect_persists_verified_address_and_recovers_after_restart(config, monkeypatch):
    path = config.routing_backup.with_name("console-connection.json")
    monkeypatch.setattr(console,"discover",lambda *a: {"ip":"192.168.0.50","device":"Our XR18","model":"XR18V2"})
    link = ConsoleLink("192.168.1.97",path,"Our XR18")
    assert await link.recover(OSError("old IP unreachable")) == "192.168.0.50"
    assert link.state["state"] == "online" and not list(config.drive.iterdir())
    restarted = ConsoleLink("192.168.1.97",path,"Our XR18")
    assert restarted.ip == "192.168.0.50" and restarted.expected == "Our XR18"


async def test_reconnect_backoff_and_explicit_retry(config, monkeypatch):
    calls = []
    def missing(*args):
        calls.append(args); raise OSError("XR18 not found")
    monkeypatch.setattr(console,"discover",missing)
    link = ConsoleLink("192.168.1.97",config.routing_backup.with_name("connection.json"))
    for _ in range(2):
        with pytest.raises(OSError): await link.recover(OSError("offline"))
    assert len(calls) == 1 and link.state["retry_seconds"] == 2
    with pytest.raises(OSError): await link.recover(force=True)
    assert len(calls) == 2 and link.state["retry_seconds"] == 4


async def test_reconnect_does_not_persist_wrong_console(config, monkeypatch):
    path = config.routing_backup.with_name("connection.json")
    link = ConsoleLink("192.168.1.97",path,"Our XR18")
    monkeypatch.setattr(console,"discover",lambda *a: {"ip":"192.168.0.50","device":"Different XR18"})
    with pytest.raises(OSError,match="identity"):
        await link.recover(force=True)
    assert link.ip == "192.168.1.97" and not path.exists()


async def test_service_reads_retry_on_new_console_address_without_routing_writes(config, fake_engine, monkeypatch):
    cfg = replace(config,mixer_ip="192.168.1.97")
    studio = Studio(cfg,fake_engine)
    calls = []
    def read(ip):
        calls.append(ip)
        if ip == cfg.mixer_ip: raise OSError("stale address")
        return {"device":"Our XR18","values":profile("recording")}
    monkeypatch.setattr(console,"discover",lambda *a: {"ip":"192.168.0.50","device":"Our XR18"})
    monkeypatch.setattr(service,"read_routing",read)
    await studio.refresh_routing()
    assert calls == ["192.168.1.97","192.168.0.50"]
    assert studio.snapshot()["console"]["state"] == "online"
    assert not studio.routing_backup and not fake_engine.calls


async def test_uncertain_routing_write_is_never_rediscovered_or_repeated(config, fake_engine, monkeypatch):
    studio = Studio(replace(config,mixer_ip="192.168.1.97"),fake_engine)
    def uncertain(*a): raise RoutingFailure("Restore was not confirmed")
    def forbidden(*a): raise AssertionError("Must not discover after an uncertain write")
    monkeypatch.setattr(service,"apply_routing",uncertain)
    monkeypatch.setattr(console,"discover",forbidden)
    with pytest.raises(StudioError,match="Restore"):
        await studio.command("routing",{"mode":"playback"})
    assert studio.state == "idle" and not fake_engine.calls


async def test_play_loads_the_explicit_selection_in_the_same_command(config, fake_engine):
    studio = Studio(config,fake_engine)
    await record(studio); await record(studio)
    assert studio.loaded["take"] == "take-0002"
    await studio.command("play",{"session":"Band","take":"take-0001","mode":"multitrack"})
    assert studio.loaded["take"] == "take-0001" and studio.state == "playing"
    assert all("take-0001" in t["path"] for t in fake_engine.calls[-1][1]["tracks"])


async def test_invalid_play_selection_does_not_play_the_previously_loaded_take(config, fake_engine):
    studio = Studio(config,fake_engine); await record(studio)
    before = len(fake_engine.calls)
    with pytest.raises(StudioError):
        await studio.command("play",{"session":"Band","take":"missing"})
    assert len(fake_engine.calls) == before and studio.state == "idle"


def test_ambiguous_same_name_discovery_does_not_select_first_peer(monkeypatch):
    class Peers:
        def __init__(self):
            self.addresses = iter(["127.0.0.2", "127.0.0.3"])
        def setsockopt(self, *args): pass
        def bind(self, *args): pass
        def setblocking(self, *args): pass
        def close(self): pass
        def sendto(self, data, addr):
            assert data == query("/xinfo")
        def recvfrom(self, size):
            ip = next(self.addresses, None)
            if ip is None:
                raise BlockingIOError
            data = b"".join(map(osc_string, ["/xinfo", ",sss", ip, "Desk", "XR18V2"]))
            return data, (ip, 10024)

    monkeypatch.setattr(console.socket, "socket", lambda *args: Peers())
    with pytest.raises(OSError, match="Multiple XR18"):
        discover("127.0.0.2", "Desk", timeout=.1, networks=[("127.0.0.1","127.0.0.255")])
