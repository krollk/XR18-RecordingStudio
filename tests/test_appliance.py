import importlib.util
import io
import json
import os
from types import SimpleNamespace
from pathlib import Path

import pytest

pytest.importorskip("pwd")


@pytest.fixture
def appliance(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("appliance_test", Path("deploy/appliance-control.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "STATE", tmp_path)
    monkeypatch.setattr(module, "BASE", tmp_path)
    monkeypatch.setattr(module, "RELEASES", tmp_path / "releases")
    return module


@pytest.mark.parametrize("value", [None, [], {"op": "shell"}, {"op": "shutdown", "command": "extra"}])
def test_helper_rejects_unlisted_operations(appliance, value):
    with pytest.raises(ValueError):
        appliance.handle(value)


@pytest.mark.parametrize(("op", "verb", "message"), [
    ("restart", "reboot", "Restart requested"),
    ("shutdown", "poweroff", "Shutdown requested"),
])
def test_power_actions_wait_for_acknowledgement_and_run_only_the_fixed_command(appliance, monkeypatch, op, verb, message):
    sent = []
    scheduled = []

    def idle(*, allow_stopped_engine):
        assert allow_stopped_engine
        return {}

    def timer(delay, callback, *, args):
        assert delay > 0
        return SimpleNamespace(start=lambda: scheduled.append(lambda: callback(*args)))

    monkeypatch.setattr(appliance, "require_idle", idle)
    monkeypatch.setattr(appliance.threading, "Timer", timer)
    monkeypatch.setattr(appliance, "status", lambda: {"ok": True, "job": dict(appliance.JOB)})
    monkeypatch.setattr(appliance, "run", lambda *args: sent.append(args))
    assert appliance.handle({"op": op})["job"]["state"] == "running"
    assert appliance.LOCK.locked() and not sent
    scheduled.pop()()
    assert sent == [("systemctl", verb)]
    assert appliance.JOB == {"state": "complete", "message": message}
    assert not appliance.LOCK.locked()


@pytest.mark.parametrize("engine_state", ["inactive", "failed", "activating", "active"])
def test_power_guard_requires_a_known_stopped_engine_if_its_socket_is_missing(appliance, monkeypatch, engine_state):
    class UnavailableSocket:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def settimeout(self, _):
            pass

        def connect(self, _):
            raise FileNotFoundError

    monkeypatch.setattr(appliance, "studio_config", lambda: {})
    monkeypatch.setattr(appliance.urllib.request, "urlopen", lambda *_, **__: io.StringIO('{"state":"maintenance"}'))
    monkeypatch.setattr(appliance.socket, "socket", lambda *_: UnavailableSocket())
    monkeypatch.setattr(appliance, "unit_properties", lambda *_: {"ActiveState": engine_state})
    if engine_state in {"inactive", "failed"}:
        assert appliance.require_idle(allow_stopped_engine=True) == {}
    else:
        with pytest.raises(FileNotFoundError):
            appliance.require_idle(allow_stopped_engine=True)


@pytest.mark.parametrize("value", ["../release", "/etc", ".hidden", "a/b", "", "a"*65])
def test_release_paths_cannot_escape_root(appliance, value):
    with pytest.raises(ValueError):
        appliance.release_path(value)


@pytest.fixture
def healthy_release(appliance, monkeypatch):
    (appliance.BASE / "current").symlink_to(appliance.BASE / "good")
    monkeypatch.setattr(appliance, "studio_config", lambda: {"port": 8080})
    monkeypatch.setattr(appliance, "unit_properties", lambda *_: {"ActiveState": "active", "FreezerState": "running"})
    monkeypatch.setattr(appliance, "recording_mount", lambda _: (Path("/mnt/test"), None, "test.mount", "ext4"))
    monkeypatch.setattr(appliance, "inspect_mount", lambda *_: ("ready", "Verified test drive"))
    monkeypatch.setattr(appliance, "require_engine_idle", lambda *args, **kwargs: None)
    state = {"state": "idle", "engine_online": True, "engine": {"mode": "idle"},
             "armed": None, "active": None, "storage_error": None, "render": {"state": "idle"},
             "soundcheck": {"return_available": False, "active": False, "recovery_required": False}}
    monkeypatch.setattr(appliance.urllib.request, "urlopen", lambda *args, **kwargs: io.StringIO(json.dumps(state)))
    return state


def test_failed_update_restores_previous_pointer_and_keeps_state(appliance, monkeypatch, healthy_release):
    old = {"current": "good", "previous": "older"}
    appliance.persist(appliance.STATE / "releases.json", old)
    selected, commands = [], []
    monkeypatch.setattr(appliance, "verify_release", lambda name: appliance.BASE / name)
    monkeypatch.setattr(appliance, "select_release", lambda name: selected.append(name))
    def run(*args):
        commands.append(args)
        if args == ("systemctl", "start", "xr18-engine", "xr18-web") and selected[-1] == "bad":
            raise OSError("Failed to start staged release")
        return ""
    monkeypatch.setattr(appliance, "run", run)
    with pytest.raises(OSError):
        appliance.switch_release("bad")
    assert selected == ["bad", "good"]
    assert json.loads((appliance.STATE / "releases.json").read_text()) == old
    assert not (appliance.STATE / "pending.json").exists()
    assert commands[-1] == ("systemctl", "start", "xr18-engine", "xr18-web")


def test_release_activation_waits_for_a_slow_cold_start(appliance, monkeypatch, healthy_release):
    old = {"current": "good", "previous": "older"}
    appliance.persist(appliance.STATE / "releases.json", old)
    elapsed = 0.0
    selected = []

    def sleep(seconds):
        nonlocal elapsed
        elapsed += seconds

    def get_status(*args, **kwargs):
        if selected and elapsed < 35:
            raise ConnectionRefusedError("Web service still starting")
        return io.StringIO(json.dumps(healthy_release))

    monkeypatch.setattr(appliance, "time", SimpleNamespace(monotonic=lambda: elapsed, sleep=sleep))
    monkeypatch.setattr(appliance, "verify_release", lambda name: appliance.BASE / name)
    monkeypatch.setattr(appliance, "select_release", selected.append)
    monkeypatch.setattr(appliance, "run", lambda *args: "")
    monkeypatch.setattr(appliance.urllib.request, "urlopen", get_status)

    appliance.switch_release("new")

    assert selected == ["new"] and 35 <= elapsed < 90
    assert appliance.releases_state() == {"current": "new", "previous": "good"}
    assert not (appliance.STATE / "pending.json").exists()


def test_release_verification_rejects_writable_or_corrupt_files(appliance, monkeypatch):
    folder = appliance.RELEASES / "test"
    folder.mkdir(parents=True)
    (folder / "xr18-engine").write_text("test")
    (folder / "release.json").write_text('{"files":{}}')
    folder.chmod(0o777)
    with pytest.raises(ValueError):
        appliance.verify_release("test")
    folder.chmod(0o755)
    # Even on a root test runner an incomplete manifest cannot be activated.
    with pytest.raises(ValueError):
        appliance.verify_release("test")


@pytest.mark.parametrize("fails", [False, True])
def test_eject_releases_all_recorder_mounts_and_restores_services_on_failure(appliance, monkeypatch, fails):
    calls = []
    monkeypatch.setattr(appliance, "recording_mount", lambda cfg: (Path(cfg["drive"]), None, "test.mount", "ntfs3"))
    monkeypatch.setattr(appliance, "inspect_mount", lambda *_: ("ready", "Verified test drive"))
    monkeypatch.setattr(Path, "is_mount", lambda self: True)
    monkeypatch.setattr(appliance.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0))
    def run(*args):
        calls.append(args)
        if args[0] == "findmnt":
            return "drive-id"
        if args[0] == "umount" and fails:
            raise OSError("busy")
        return ""
    monkeypatch.setattr(appliance, "run", run)
    config = {"drive": "/mnt/test-drive", "drive_uuid": "drive-id"}
    if fails:
        with pytest.raises(OSError):
            appliance.eject_drive(config)
        assert calls[-2:] == [("systemctl", "start", "xr18-engine", "xr18-web"), ("systemctl", "start", "smbd")]
    else:
        appliance.eject_drive(config)
        assert calls[-1] == ("systemctl", "start", "xr18-web")
    assert calls[1:4] == [("systemctl", "stop", "xr18-web", "smbd", "xr18-engine"), ("sync", "-f", "/mnt/test-drive"), ("umount", "--", "/mnt/test-drive")]


@pytest.mark.parametrize("value", [None, True, "1793044800000", 1793044800000.0, float("nan"), 0, 4102444800000])
def test_clock_rejects_invalid_time_before_privileged_operation(appliance, monkeypatch, value):
    monkeypatch.setattr(appliance, "require_idle", lambda **kw: pytest.fail("Invalid request reached idle guard"))
    with pytest.raises(ValueError):
        appliance.handle({"op": "clock", "unix_ms": value, "requested_ns": 1})


def test_clock_requires_idle_and_releases_lock_on_failure(appliance, monkeypatch):
    def busy(**kwargs):
        raise ValueError("Audio engine is not idle")
    monkeypatch.setattr(appliance, "require_idle", busy)
    monkeypatch.setattr(appliance, "set_clock", lambda *args: pytest.fail("Busy recorder changed the clock"))
    with pytest.raises(ValueError, match="not idle"):
        appliance.handle({"op": "clock", "unix_ms": 1793044800000, "requested_ns": 1})
    assert not appliance.LOCK.locked()


def test_clock_compensates_delay_without_disabling_ntp(appliance, monkeypatch):
    calls = []
    monkeypatch.setattr(appliance.time, "monotonic_ns", lambda: 3_000_000_000)
    monkeypatch.setattr(appliance.time, "clock_settime_ns", lambda *args: calls.append(args))
    monkeypatch.setattr(appliance, "run", lambda *args: pytest.fail("Must not change NTP configuration"))
    monkeypatch.setattr(appliance, "boot_id", lambda: "this-boot")
    appliance.set_clock(1793044800000, 1_000_000_000)
    assert calls == [(appliance.time.CLOCK_REALTIME, 1793044802000 * 1_000_000)]
    assert json.loads((appliance.STATE / "clock.json").read_text())["boot_id"] == "this-boot"


@pytest.mark.parametrize("requested_ns", [None, True, -1, 11_000_000_001])
def test_clock_expired_or_invalid_request_never_sets_time(appliance, monkeypatch, requested_ns):
    monkeypatch.setattr(appliance.time, "monotonic_ns", lambda: 11_000_000_000)
    monkeypatch.setattr(appliance.time, "clock_settime_ns", lambda *args: pytest.fail("Expired request changed clock"))
    with pytest.raises(ValueError):
        appliance.set_clock(1793044800000, requested_ns)


@pytest.mark.parametrize("synced, saved_boot, expected", [
    ("yes", "old-boot", "internet"), ("no", "this-boot", "device"), ("no", "old-boot", "unverified"),
])
def test_clock_source_does_not_survive_power_cycle(appliance, monkeypatch, synced, saved_boot, expected):
    monkeypatch.setattr(appliance, "run", lambda *a: f"Timezone=Europe/London\nNTP=yes\nNTPSynchronized={synced}")
    monkeypatch.setattr(appliance, "boot_id", lambda: "this-boot")
    appliance.persist(appliance.STATE / "clock.json", {"boot_id": saved_boot})
    result = appliance.clock_status()
    assert result["available"] and result["ntp_enabled"]
    assert result["source"] == expected
    assert result["timezone"] == "Europe/London"
