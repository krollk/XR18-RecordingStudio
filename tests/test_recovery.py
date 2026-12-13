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


@pytest.mark.parametrize(("action", "operation"), [("retry-drive", "retry_drive"), ("check-drive", "check_drive")])
def test_recovery_drive_actions_require_same_origin_and_no_parameters(monkeypatch, action, operation):
    module = load(Path("recovery/recovery-api.py"))
    calls = []

    def call(op):
        calls.append(op)
        if op == "recovery_status":
            return {"ok": True, "services":{"web":"inactive","engine":"inactive"}, "can_retry":True, "can_check":True}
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
            connection.request("POST", f"/recovery/api/{action}", body, {**headers, **override})
            response = connection.getresponse()
            assert response.status == expected
            json.loads(response.read())
    assert calls == ["recovery_status", operation]


@pytest.mark.parametrize("action", ["retry-drive","check-drive"])
def test_drive_operations_refused_during_reconciliation(action,monkeypatch):
    module = load(Path("recovery/recovery-api.py"))
    def call(op):
        assert op == "recovery_status"
        return {"ok":True, "services":{"web":"active","engine":"inactive"}, "can_retry":True, "can_check":True}
    monkeypatch.setattr(module, "appliance_call", call)
    monkeypatch.setattr(module, "studio_status", lambda: {"state":"reconciling"})
    headers = {"Host":"studio.local","Origin":"https://studio.local","X-Studio-Client":"1","Content-Type":"application/json"}
    with recovery_http(module) as connection:
        connection.request("POST", f"/recovery/api/{action}", "{}", headers)
        response = connection.getresponse()
        assert response.status == 409
        assert "Stop" in json.loads(response.read())["error"]


def test_drive_check_reports_ntfs_metadata_mismatch_with_windows_steps(appliance):
    with pytest.raises(ValueError, match=r"record 3.*chkdsk X: /f.*Retry Drive"):
        appliance.drive_check_result("ntfs3", 1, "$MFTMirr does not match $MFT (record 3).\nInput/output error")


def test_drive_check_distinguishes_ext4_problems_from_operational_failure(appliance):
    assert "no filesystem errors" in appliance.drive_check_result("ext4", 0, "")
    with pytest.raises(ValueError, match="found filesystem errors"):
        appliance.drive_check_result("ext4", 4, "")
    with pytest.raises(ValueError, match="could not finish"):
        appliance.drive_check_result("ext4", 8, "")


def test_drive_check_refuses_parameters_and_serializes_with_retry(appliance):
    with pytest.raises(ValueError, match="Invalid appliance request"):
        appliance.handle({"op": "check_drive", "device": "/dev/sda"})
    with appliance.LOCK, pytest.raises(ValueError, match="Another maintenance operation"):
        appliance.handle({"op": "check_drive"})


@pytest.mark.parametrize("filesystem, detected, expected", [
    ("ntfs3", "ntfs", ["/usr/bin/ntfsfix", "--no-action"]),
    ("ext4", "ext4", ["/usr/sbin/e2fsck", "-f", "-n"]),
])
def test_drive_check_uses_an_exclusive_readonly_descriptor(appliance, monkeypatch, filesystem, detected, expected):
    target = Path("/dev/expected")
    device_info = SimpleNamespace(st_mode=stat.S_IFBLK, st_rdev=8)
    device = SimpleNamespace(resolve=lambda **_: target, stat=lambda: device_info)
    drive = SimpleNamespace(is_mount=lambda: False)
    monkeypatch.setattr(appliance, "studio_config", lambda: {})
    monkeypatch.setattr(appliance, "recording_mount", lambda _: (drive, device, "mnt-xr18.mount", filesystem))
    monkeypatch.setattr(appliance, "require_storage_services_offline", lambda: None)
    monkeypatch.setattr(appliance.Path, "is_file", lambda _: True)
    closed = []
    flags = appliance.os.O_RDONLY | appliance.os.O_EXCL | appliance.os.O_NOFOLLOW

    def open_device(path, mode):
        assert path == target and mode == flags, "Unsafe descriptor"
        return 18

    monkeypatch.setattr(appliance, "os", SimpleNamespace(
        O_RDONLY=appliance.os.O_RDONLY,
        O_EXCL=appliance.os.O_EXCL,
        O_NOFOLLOW=appliance.os.O_NOFOLLOW,
        open=open_device,
        fstat=lambda fd: device_info,
        close=closed.append,
    ))
    calls = []

    def checker(args, **kwargs):
        calls.append((args, kwargs["pass_fds"]))
        return SimpleNamespace(returncode=0, stdout=None)

    monkeypatch.setattr(appliance.subprocess, "run", checker)
    for mounted in (True, False):
        monkeypatch.setattr(appliance, "run", lambda *_: json.dumps({"blockdevices": [
            {"fstype": detected, "mountpoints": ["/other"] if mounted else []},
        ]}))
        if mounted:
            with pytest.raises(ValueError, match="mounted elsewhere"):
                appliance.check_drive()
            assert calls == []
        else:
            assert "read-only" in appliance.check_drive()
    assert calls == [([*expected, "/proc/self/fd/18"], (18,))]
    assert closed == [18, 18]


def test_drive_check_refuses_mounted_recording_path(appliance, monkeypatch):
    drive = SimpleNamespace(is_mount=lambda: True)
    monkeypatch.setattr(appliance, "studio_config", lambda: {})
    monkeypatch.setattr(appliance, "recording_mount", lambda _: (drive, None, "mnt-xr18.mount", "ntfs3"))
    monkeypatch.setattr(appliance, "require_storage_services_offline", lambda: pytest.fail("Mounted volume was accepted"))
    with pytest.raises(ValueError, match="requires the recording volume to be unmounted"):
        appliance.check_drive()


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


@pytest.mark.parametrize(("snapshot", "capture", "routing"), [
    ({"state":"idle","soundcheck":{"recovery_required":True,"error":"private"}}, "idle", "recover"),
    ({"state":"idle","soundcheck":{"active":True,"return_available":True}}, "idle", "return"),
    ({"state":"reconciling","soundcheck":{"active":False}}, "unconfirmed", "unknown"),
    ({"state":"idle","capture_interrupted":True,"routing":{"mode":"recording"},"soundcheck":{}}, "interrupted", "live"),
    ({"state":"recording","routing":{"mode":"custom"},"soundcheck":{}}, "busy", "unknown"),
    (None, "unknown", "unknown"),
])
def test_recovery_exposes_only_actionable_state(monkeypatch, snapshot, capture, routing):
    module = load(Path("recovery/recovery-api.py"))
    monkeypatch.setattr(module, "appliance_call", lambda op: {
        "ok":True, "services":{"web":"active"}, "can_retry":True, "can_check":True,
    })
    monkeypatch.setattr(module, "studio_status", lambda: {**snapshot, "session":"private"} if snapshot else None)
    with recovery_http(module) as connection:
        connection.request("GET", "/recovery/api/status")
        response = connection.getresponse()
        assert response.status == 200
        data = json.loads(response.read())
        assert data["capture"] == capture and data["routing"] == routing
        assert "private" not in json.dumps(data)
        if capture in ("busy", "unconfirmed", "unknown"):
            assert not data["can_retry"] and not data["can_check"]
        if not snapshot:
            assert data["services"]["web"] == "unresponsive"


def test_recovery_reads_bounded_local_status(tmp_path,monkeypatch):
    module = load(Path("recovery/recovery-api.py"))
    path = str(tmp_path / "studio.sock")
    monkeypatch.setattr(module,"STUDIO",path)
    requests = []
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(path)
        listener.listen()
        def serve():
            for content in (b'{"state":"idle"}',b'invalid',b'[]',b'{}' * 150000):
                with listener.accept()[0] as client:
                    requests.append(client.recv(512).split(b"\r\n")[0])
                    try:
                        client.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(content) + content)
                    except OSError:
                        pass
        worker = Thread(target=serve,daemon=True)
        worker.start()
        assert module.studio_status() == {"state":"idle"}
        for _ in range(3):
            assert module.studio_status() is None
        worker.join(2)
        assert requests == [b"GET /api/status HTTP/1.1"] * 4
