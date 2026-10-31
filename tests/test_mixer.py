import asyncio
from dataclasses import replace
import socket
import threading

import pytest

from studio import service
from studio.mixer import osc_string, parse_strings, query, read_names
from studio.service import Studio
from studio.storage import StudioError
from test_service import PAYLOAD


def test_real_udp_queries_retry_and_stereo_labels():
    """A local OSC peer verifies query packets have no write arguments."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.settimeout(.05)
    port = sock.getsockname()[1]
    stopped = threading.Event()
    queries, failures = {}, []

    def peer():
        while not stopped.is_set():
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                continue
            try:
                path, values = parse_strings(data)
                assert values == [] and data == query(path)
                queries[path] = queries.get(path, 0) + 1
                if path == "/ch/02/config/name" and queries[path] == 1:
                    continue  # Simulate UDP loss; only missing paths should retry.
                values = ["127.0.0.1", "Test", "XR18V2", "1.26"] if path == "/xinfo" else [
                    "Aux" if path == "/rtn/aux/config/name" else "" if path == "/ch/07/config/name" else "Tom"]
                sock.sendto(b"invalid", addr)
                sock.sendto(osc_string(path) + osc_string("," + "s" * len(values)) + b"".join(osc_string(v) for v in values), addr)
            except Exception as error:
                failures.append(error)
                break

    thread = threading.Thread(target=peer)
    thread.start()
    try:
        names = read_names("127.0.0.1", port, timeout=.15)
        assert len(names) == 18
        assert names[0]["name"] == names[1]["name"] == "Tom"
        assert names[6]["name"] == "Input 7"
        assert [c["name"] for c in names[16:]] == ["Aux L", "Aux R"]
        assert queries["/ch/02/config/name"] == 2 and queries["/xinfo"] == 1
        assert not failures
    finally:
        stopped.set()
        thread.join(1)
        sock.close()


async def test_sync_freezes_labels_and_failure_keeps_last_snapshot(config, fake_engine, monkeypatch, fake_mixer):
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), fake_engine)
    labels = [{"input": i, "name": f"Mixer {i}"} for i in range(1, 19)]
    monkeypatch.setattr(service, "read_names", lambda ip: labels)
    await studio.command("refresh-names", {})
    assert studio.snapshot()["mixer"]["channels"] == labels
    assert list(config.drive.iterdir()) == []
    await studio.command("arm", {**PAYLOAD, "sync_names": True})
    assert studio.armed["channels"][0]["name"] == "Mixer 1"
    labels[0]["name"] = "Changed on mixer"
    assert studio.armed["channels"][0]["name"] == "Mixer 1"
    with pytest.raises(StudioError):
        await studio.command("refresh-names", {})
    await studio.command("start", {})
    await studio.command("stop", {})
    assert studio.storage.manifest("Band", "take-0001")["channels"][0]["name"] == "Mixer 1"

    def offline(ip):
        raise OSError("Mixer offline")

    monkeypatch.setattr(service, "read_names", offline)
    previous = studio.mixer["updated_at"]
    with pytest.raises(StudioError, match="offline"):
        await studio.command("refresh-names", {})
    assert studio.mixer["updated_at"] == previous
    assert studio.mixer["channels"] == labels
    await studio.command("arm", PAYLOAD)  # Label failure does not prevent separately verified routing.
    assert studio.armed["channels"] == PAYLOAD["channels"]
    await studio.command("disarm", {})


async def test_inflight_sync_cannot_change_armed_names_or_block_arm(config, fake_engine, monkeypatch, fake_mixer):
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), fake_engine)
    started, finish = threading.Event(), threading.Event()

    def slow(ip):
        started.set()
        finish.wait(2)
        return [{"input": i, "name": "Late label"} for i in range(1, 19)]

    monkeypatch.setattr(service, "read_names", slow)
    sync = asyncio.create_task(studio.command("refresh-names", {}))
    await asyncio.to_thread(started.wait, 1)
    try:
        await asyncio.wait_for(studio.command("arm", {**PAYLOAD, "sync_names": True}), .5)
        assert studio.armed["channels"] == PAYLOAD["channels"]
    finally:
        finish.set()
    with pytest.raises(StudioError):
        await sync
    assert studio.mixer["channels"] == []
    await studio.command("disarm", {})
