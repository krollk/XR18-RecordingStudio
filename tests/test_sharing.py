import asyncio
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

from aiohttp.test_utils import TestClient, TestServer
import pytest

from studio.sharing import Sharing
from studio.storage import StudioError
from studio.web import create_app
from test_service import PAYLOAD


@pytest.fixture
async def sharing_server(config):
    state = {"ok": True, "enabled": True, "active": True, "error": None}

    async def handle(reader, writer):
        request = json.loads(await reader.readline())
        if request["op"] == "set":
            state["enabled"] = state["active"] = request["enabled"]
        writer.write(json.dumps(state).encode() + b"\n")
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_unix_server(handle, config.sharing_socket)
    yield state
    server.close()
    await server.wait_closed()


async def test_sharing_settings_sync_browsers_and_preserve_transport(config, fake_engine, sharing_server):
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        headers = {"X-Studio-Client": "1"}
        assert (await client.post("/api/sharing", json={"enabled": False})).status == 403
        assert (await client.post("/api/sharing", json={"enabled": "yes"}, headers=headers)).status == 400
        await client.post("/api/arm", json=PAYLOAD, headers=headers)
        await client.post("/api/start", json={}, headers=headers)
        response = await client.post("/api/sharing", json={"enabled": False}, headers=headers)
        status = await response.json()
        assert response.status == 200 and status["state"] == "recording"
        assert status["sharing"]["available"] and not status["sharing"]["enabled"]
        assert fake_engine.mode == "recording"
        ws = await client.ws_connect("/ws")
        assert not (await ws.receive_json())["sharing"]["active"]
        await ws.close()
        response = await client.post("/api/sharing", json={"enabled": True}, headers=headers)
        assert (await response.json())["sharing"]["active"]
        await client.post("/api/stop", json={}, headers=headers)
    # A fresh service observes the system's saved preference rather than resetting it.
    await Sharing(config.sharing_socket).set_enabled(False)
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        response = await client.post("/api/sharing", json={"enabled": False}, headers=headers)
        assert not (await response.json())["sharing"]["enabled"]


async def test_missing_helper_and_failed_change_report_actual_state(config, sharing_server):
    client = Sharing(config.sharing_socket)
    sharing_server.update(ok=False, error="Drive is missing", enabled=True, active=False)
    with pytest.raises(StudioError, match="Drive is missing"):
        await client.refresh()
    assert client.state["available"] and client.state["enabled"] and not client.state["active"]
    client = Sharing(config.sharing_socket + ".missing")
    with pytest.raises(StudioError, match="unavailable"):
        await client.set_enabled(True)
    assert not client.state["available"]


def test_privileged_helper_only_controls_the_fixed_share_service(monkeypatch):
    spec = importlib.util.spec_from_file_location("share_control", Path("deploy/share-control.py"))
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    calls = []
    current = {"enabled": True}

    def run(args, **kwargs):
        calls.append(args)
        assert args[0] == "systemctl" and args[-1] == "smbd.service"
        if args[1] in ("enable", "disable"):
            assert args[2] == "--now"
            current["enabled"] = args[1] == "enable"
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        value = ("enabled" if current["enabled"] else "disabled") if args[1] == "is-enabled" else ("active" if current["enabled"] else "inactive")
        return SimpleNamespace(returncode=0, stdout=value, stderr="")

    monkeypatch.setattr(helper.subprocess, "run", run)
    monkeypatch.setattr(helper, "policy", lambda: {"read_only":True, "legacy_discovery":False, "nets":[]})
    monkeypatch.setattr(helper, "avahi_state", lambda: "unknown")
    monkeypatch.setattr(helper, "local_network", lambda _: ("unknown", []))
    for bad in [{"op": "set", "enabled": "yes"}, {"op": "set", "enabled": True, "unit": "ssh"}, {"op": "restart"}, []]:
        with pytest.raises(ValueError):
            helper.handle(bad)
    assert calls == []
    assert not helper.handle({"op": "set", "enabled": False})["active"]
    assert helper.handle({"op": "set", "enabled": True})["enabled"]
