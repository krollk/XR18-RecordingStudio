from contextlib import contextmanager
from http.client import HTTPConnection
import importlib.util
import io
import json
from pathlib import Path
import socket
import stat
import subprocess
from threading import Thread
from types import SimpleNamespace
from urllib.error import URLError

from aiohttp import ClientSession, UnixConnector, web
import pytest


DEPLOY = Path(__file__).resolve().parents[1] / "deploy"


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, DEPLOY / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def appliance():
    return load(Path("appliance-control.py"))


@pytest.mark.parametrize("options", ["defaults,force", "defaults,ro", "bind"])
def test_retry_rejects_unsafe_mount_configuration(appliance, monkeypatch, options):
    config = {"drive": "/mnt/xr18", "drive_uuid": "ABCD"}
    monkeypatch.setattr(appliance, "run", lambda *_: "mnt-xr18.mount")
    monkeypatch.setattr(appliance, "unit_properties", lambda *_: {
        "What": "/dev/disk/by-uuid/ABCD", "Where": "/mnt/xr18", "Type": "ntfs3", "Options": options,
    })
    with pytest.raises(ValueError, match="safe mount options"):
        appliance.recording_mount(config)


@pytest.fixture
def simulated_drive(appliance, monkeypatch):
    device = SimpleNamespace(stat=lambda: SimpleNamespace(st_mode=stat.S_IFBLK))
    monkeypatch.setattr(appliance, "studio_config", lambda: {"port": 8080})
    monkeypatch.setattr(appliance, "recording_mount", lambda _: (Path("/mnt/xr18"), device, "mnt-xr18.mount", "ntfs3"))
    monkeypatch.setattr(appliance, "unit_properties", lambda *_: {"ActiveState": "inactive"})
    monkeypatch.setattr(appliance.urllib.request, "urlopen", lambda *_, **kw: io.StringIO('{"state":"idle"}'))
    return appliance


@pytest.mark.parametrize("state", ["wrong-volume", "missing", "read-only"])
def test_retry_ignores_invalid_drive(simulated_drive, monkeypatch, state):
    monkeypatch.setattr(simulated_drive, "inspect_mount", lambda *_: (state, state))
    monkeypatch.setattr(simulated_drive, "run", lambda *_: pytest.fail("Unexpected system mutation"))
    with pytest.raises(ValueError, match=state):
        simulated_drive.retry_drive()


def test_retry_ignores_active_engine(simulated_drive, monkeypatch):
    monkeypatch.setattr(simulated_drive, "inspect_mount", lambda *_: ("unmounted", "Unmounted"))
    monkeypatch.setattr(simulated_drive, "unit_properties", lambda *_: {"ActiveState": "active"})
    monkeypatch.setattr(simulated_drive, "run", lambda *_: pytest.fail("Unexpected system mutation"))
    with pytest.raises(ValueError, match="Stop the recording engine"):
        simulated_drive.retry_drive()


def test_retry_mount_failure_does_not_touch_services(simulated_drive, monkeypatch):
    monkeypatch.setattr(simulated_drive, "inspect_mount", lambda *_: ("unmounted", "Unmounted"))
    monkeypatch.setattr(simulated_drive, "mount_problem", lambda *_: ("needs-repair", "NTFS refused the mount"))
    calls = []

    def fail(*args):
        calls.append(args)
        raise subprocess.CalledProcessError(32, args)

    monkeypatch.setattr(simulated_drive, "run", fail)
    with pytest.raises(ValueError, match="NTFS refused"):
        simulated_drive.retry_drive()
    assert calls == [("systemctl", "start", "mnt-xr18.mount")]


@pytest.mark.parametrize("share_enabled", [True, False])
def test_retry_recovers_mounted_drive_with_web_stopped(simulated_drive, monkeypatch, share_enabled):
    checks = iter([("unmounted", "Unmounted"), ("ready", "Ready")])
    monkeypatch.setattr(simulated_drive, "inspect_mount", lambda *_: next(checks))

    def stopped(*_, **kw):
        raise URLError(ConnectionRefusedError())

    monkeypatch.setattr(simulated_drive.urllib.request, "urlopen", stopped)
    monkeypatch.setattr(simulated_drive.subprocess, "run", lambda *_, **kw: SimpleNamespace(returncode=0 if share_enabled else 1))
    calls = []
    monkeypatch.setattr(simulated_drive, "run", lambda *args: calls.append(args))
    assert "Recording drive mounted" in simulated_drive.retry_drive()
    assert calls == [("systemctl", "start", "mnt-xr18.mount"), ("systemctl", "restart", "xr18-web.service"),
                     ("systemctl", "start", "xr18-engine.service")] + (
                         [("systemctl", "start", "smbd.service")] if share_enabled else [])


@contextmanager
def recovery_http(module):
    with module.ThreadingHTTPServer(("127.0.0.1", 0), module.RecoveryHandler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
        try:
            yield connection
        finally:
            connection.close()
            server.shutdown()
            worker.join()


def test_recovery_retry_is_same_origin_and_has_no_parameters(monkeypatch):
    module = load(Path("recovery/recovery-api.py"))
    calls = []

    def call(op):
        calls.append(op)
        return {"ok": True}

    monkeypatch.setattr(module, "appliance_call", call)
    headers = {"Host": "studio.local:8443", "Origin": "https://studio.local:8443",
               "Content-Type": "application/json", "X-Studio-Client": "1"}
    with recovery_http(module) as connection:
        for body, override, expected in [
            ("{}", {"Origin": "https://other.local"}, 403),
            ("{}", {"X-Studio-Client": ""}, 403),
            ('{"force":true}', {}, 400),
            ("{}", {}, 202),
        ]:
            connection.request("POST", "/recovery/api/retry-drive", body, {**headers, **override})
            response = connection.getresponse()
            assert response.status == expected
            json.loads(response.read())
    assert calls == ["retry_drive"]


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="Needs Unix sockets")
async def test_gateway_only_trusts_client_addresses_on_the_private_socket(tmp_path):
    module = load(Path("recovery/studio-upstream.py"))

    async def properties(request):
        return web.json_response({"scheme": request.scheme, "remote": request.remote})

    app = web.Application(middlewares=[module.gateway_connection])
    app.router.add_get("/", properties)
    runner = web.AppRunner(app)
    await runner.setup()
    # Use a pre-bound public socket so aiohttp does not need to expose its private server state.
    with socket.socket() as listener:
        try:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            await web.SockSite(runner, listener).start()
            path = str(tmp_path / "gateway.sock")
            await web.UnixSite(runner, path).start()
            headers = {"X-XR18-Client-IP": "192.168.1.2"}
            async with ClientSession() as session, session.get(f"http://127.0.0.1:{port}/", headers=headers) as response:
                assert await response.json() == {"scheme": "http", "remote": "127.0.0.1"}
            async with ClientSession(connector=UnixConnector(path)) as session:
                async with session.get("http://studio/", headers=headers) as response:
                    assert await response.json() == {"scheme": "https", "remote": "192.168.1.2"}
                async with session.get("http://studio/") as response:
                    assert response.status == 400
        finally:
            await runner.cleanup()
