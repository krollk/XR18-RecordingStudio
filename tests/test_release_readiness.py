"""Release switching using real temporary journal files, simulated services and a virtual clock."""
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_appliance import appliance


OLD = {"current": "good", "previous": "older"}
NEW = {"current": "next", "previous": "good"}


@pytest.fixture
def rig(appliance, monkeypatch, tmp_path):
    helper = appliance
    helper.RELEASES.mkdir()
    for name in ("good", "older", "next"):
        (helper.RELEASES / name).mkdir()
    current = helper.BASE / "current"
    current.symlink_to(helper.RELEASES / "good")
    pending = helper.STATE / "pending.json"
    helper.persist(helper.STATE / "releases.json", OLD)
    config = tmp_path / "studio.toml"
    config.write_text('[studio]\nport = 8080\ndrive = "/mnt/test"\ndrive_uuid = "fixture-id"\nsocket = "/fake"\n')
    monkeypatch.setattr(helper, "Path", lambda path: config if str(path) == "/etc/xr18-studio.toml" else Path(path))
    monkeypatch.setattr(Path, "is_mount", lambda path: str(path) == "/mnt/test")
    sim = SimpleNamespace(helper=helper, current=current, pending=pending, elapsed=0., calls=[],
                          delay=0, fault="", rollback_failed=False, verified=[], checks=[], maintenance={})

    def sleep(seconds):
        sim.elapsed += seconds
        assert 0 < seconds <= 5 and sim.elapsed <= 190

    def verify(name):
        sim.verified.append(name)
        return helper.RELEASES / name

    def failing():
        return current.resolve().name == "next" and sim.elapsed < sim.delay

    def unit(unit, *names):
        sim.checks.append(unit)
        if failing() and unit == "xr18-engine.service" and sim.fault == "socket":
            return {"ActiveState": "failed", "FreezerState": "running"}
        if failing() and unit == "xr18-web.service":
            if sim.fault == "failed":
                return {"ActiveState": "failed", "FreezerState": "running"}
            if sim.fault == "frozen":
                return {"ActiveState": "active", "FreezerState": "frozen"}
        return {"ActiveState": "active", "FreezerState": "running"}

    def mount(config):
        assert config["drive_uuid"] == "fixture-id"
        sim.checks.append("identity")
        return Path(config["drive"]), Path("/fake-device"), "test.mount", "ext4"

    def inspect(drive, device, filesystem):
        assert (drive, device, filesystem) == (Path("/mnt/test"), Path("/fake-device"), "ext4")
        sim.checks.append("drive")
        return ("wrong-volume", "Unexpected drive") if failing() and sim.fault == "drive" else ("ready", "Mounted")

    def run(*args):
        assert args[0] == "systemctl" and args[1] in ("start", "stop")
        assert json.loads(pending.read_text()) == {"old": OLD, "target": "next"}
        sim.calls.append((current.resolve().name, args[1]))
        if sim.calls[-1] == ("good", "start") and sim.rollback_failed:
            raise OSError("Simulated rollback start failure")
        return ""

    def status(url, timeout):
        assert url == "http://127.0.0.1:8080/api/status" and 0 < timeout <= 3
        if failing() and sim.fault == "slow":
            raise ConnectionRefusedError()
        if failing() and sim.fault == "timeout":
            sim.elapsed += timeout
            raise TimeoutError()
        payload = {"state": "idle", "engine_online": True, "engine": {"mode": "idle", "error": ""},
                   "armed": None, "active": None, "storage_error": None, "render": {"state": "idle"},
                   "soundcheck": {"return_available": False, "active": False, "recovery_required": False}}
        if sim.maintenance and not (sim.calls and sim.calls[-1] == ("good", "start")):
            payload.update(state="maintenance")
            payload.update(sim.maintenance)
        if failing():
            payload.update({
                "storage": {"storage_error": "Drive is unavailable"},
                "pending": {"engine": {"mode": "starting"}},
                "offline": {"engine_online": False},
                "incomplete": {"engine": {}, "soundcheck": {}},
                "controller-song": {"engine": {"mode": "idle", "song_recording": True}},
                "transport": {"active": {"generation": "candidate-take"}},
                "armed": {"armed": {"mode": "new"}},
                "soundcheck": {"soundcheck": {"return_available": True}},
                "recover": {"soundcheck": {"recovery_required": True}},
                "reconciling": {"state": "reconciling"},
            }.get(sim.fault, {}))
        return io.StringIO(json.dumps(payload))

    class Engine:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def settimeout(self, seconds):
            assert 0 < seconds <= 3

        def connect(self, path):
            assert path == "/fake"
            sim.checks.append("socket")
            if failing() and sim.fault in ("socket", "socket-unknown"):
                raise ConnectionRefusedError()

        def sendall(self, data):
            assert json.loads(data) == {"command": "status"}

        def makefile(self, _):
            busy = failing() and sim.fault == "writer"
            state = {"ok": True, "mode": "recording" if busy else "idle",
                     "song_recording": failing() and sim.fault == "draining",
                     "error": "Engine fault" if failing() and sim.fault == "engine-error" else ""}
            return io.BytesIO(json.dumps(state).encode() + b"\n")

    monkeypatch.setattr(helper, "recording_mount", mount)
    monkeypatch.setattr(helper, "inspect_mount", inspect)
    monkeypatch.setattr(helper, "verify_release", verify)
    monkeypatch.setattr(helper, "run", run)
    monkeypatch.setattr(helper, "time", SimpleNamespace(monotonic=lambda: sim.elapsed, sleep=sleep))
    monkeypatch.setattr(helper, "unit_properties", unit)
    monkeypatch.setattr(helper.urllib.request, "urlopen", status)
    monkeypatch.setattr(helper, "socket", SimpleNamespace(socket=lambda *_: Engine(), AF_UNIX=1))
    return sim


@pytest.mark.parametrize("fault", ["slow", "pending", "offline", "socket", "storage", "drive", "failed",
                                   "draining", "engine-error", "controller-song", "frozen", "incomplete", "writer", "armed", "transport", "soundcheck", "recover", "reconciling"])
def test_activation_waits_for_controller_writer_and_drive(rig, fault):
    rig.delay = 35 if fault == "slow" else 3
    rig.fault = fault
    rig.helper.switch_release("next")
    assert rig.delay <= rig.elapsed < 90
    assert {"drive", "identity", "socket", "xr18-web.service", "xr18-engine.service"} <= set(rig.checks)
    assert "good" in rig.verified
    assert rig.current.resolve().name == "next" and rig.helper.releases_state() == NEW
    assert rig.calls == [("good", "stop"), ("next", "start")]
    assert not rig.pending.exists()


@pytest.mark.parametrize("fault", ["slow", "timeout", "failed", "frozen", "drive", "storage", "offline", "socket", "pending", "engine-error"])
def test_permanent_start_failure_rolls_back_after_bounded_window(rig, fault):
    rig.delay, rig.fault = 300, fault
    with pytest.raises(ValueError, match="ready"):
        rig.helper.switch_release("next")
    assert 90 <= rig.elapsed <= 94
    assert rig.current.resolve().name == "good" and rig.helper.releases_state() == OLD
    assert rig.calls == [("good", "stop"), ("next", "start"), ("next", "stop"), ("good", "start")]
    assert not rig.pending.exists()


def test_failed_rollback_leaves_the_original_recovery_intent(rig):
    rig.delay, rig.fault, rig.rollback_failed = 300, "timeout", True
    with pytest.raises(OSError, match="rollback start"):
        rig.helper.switch_release("next")
    assert rig.current.resolve().name == "good" and rig.helper.releases_state() == OLD
    assert json.loads(rig.pending.read_text()) == {"old": OLD, "target": "next"}


def test_late_sync_failure_restores_the_durable_release_record(rig, monkeypatch):
    write = rig.helper.persist

    def late_failure(path, value):
        write(path, value)
        if path.name == "releases.json" and value == NEW:
            raise OSError("Directory sync failed after replacement")

    monkeypatch.setattr(rig.helper, "persist", late_failure)
    with pytest.raises(OSError, match="Directory sync"):
        rig.helper.switch_release("next")
    assert rig.current.resolve().name == "good" and rig.helper.releases_state() == OLD
    assert not rig.pending.exists()


@pytest.mark.parametrize("state", [{"armed": {"mode": "new"}}, {"active": {"generation": "active-take"}},
                                   {"soundcheck": {"recovery_required": True}}, {"soundcheck": {"active": True}},
                                   {"state": "recording"}, {"render": {"state": "rendering"}}])
def test_maintenance_requires_stopped_transport_and_cleared_returns(rig, state):
    rig.maintenance = state
    with pytest.raises(ValueError):
        rig.helper.require_idle()
    assert not rig.calls and not rig.pending.exists()


@pytest.mark.parametrize("fault", ["unmounted", "ambiguous", "corrupt", "occupied"])
def test_preflight_never_touches_a_service_without_a_recovery_path(rig, fault, monkeypatch):
    h = rig.helper
    if fault == "unmounted":
        monkeypatch.setattr(h, "inspect_mount", lambda *_: ("wrong-volume", "Wrong drive"))
    elif fault == "ambiguous":
        def ambiguous(config):
            raise h.MountProblem("ambiguous", "Multiple drives match")
        monkeypatch.setattr(h, "recording_mount", ambiguous)
    elif fault == "corrupt":
        verify = h.verify_release

        def damaged(name):
            if name == "good":
                raise ValueError("Damaged fallback")
            return verify(name)
        monkeypatch.setattr(h, "verify_release", damaged)
    else:
        rig.maintenance = {"state": "recording"}
    with pytest.raises(ValueError):
        h.switch_release("next")
    assert not rig.calls and not rig.pending.exists()
    assert rig.current.resolve().name == "good" and h.releases_state() == OLD


@pytest.mark.parametrize("fault", ["writer", "draining", "soundcheck", "socket-unknown"])
def test_busy_timeout_and_helper_restart_preserve_in_flight_transport(rig, fault):
    h = rig.helper
    rig.delay, rig.fault = 500, fault
    with pytest.raises(ValueError, match="deferred"):
        h.switch_release("next")
    assert rig.calls == [("good", "stop"), ("next", "start")]
    assert rig.current.resolve().name == "next" and rig.pending.exists()
    assert h.visible_releases() == {**NEW, "activation_pending": True}
    # A helper daemon restart with the same journal must also defer.
    with pytest.raises(ValueError, match="deferred"):
        h.recover_pending()
    assert rig.calls == [("good", "stop"), ("next", "start")]
    assert rig.pending.exists()
    rig.delay = 0
    h.recover_pending()
    assert not rig.pending.exists()
    assert h.releases_state() == OLD and rig.current.resolve().name == "good"
    assert rig.calls[-2:] == [("next", "stop"), ("good", "start")]


def test_setup_rollback_after_writer_becomes_idle_uses_the_pending_target(rig, monkeypatch):
    h = rig.helper
    rig.delay, rig.fault = 400, "writer"
    with pytest.raises(ValueError, match="deferred"):
        h.switch_release("next")
    rig.delay = 0
    rig.maintenance = {"state": "maintenance"}
    queued = []

    def timer(delay, callback, *, args):
        return SimpleNamespace(start=lambda: queued.append(lambda: callback(*args)))

    monkeypatch.setattr(h.threading, "Timer", timer)
    monkeypatch.setattr(h, "status", h.visible_releases)
    with pytest.raises(ValueError, match="pending"):
        h.handle({"op": "update", "release": "older"})
    preview = h.handle({"op": "rollback", "release": ""})
    assert preview["previous"] == "good"
    assert h.LOCK.locked()
    queued.pop()()
    assert h.JOB["state"] == "complete" and not h.LOCK.locked()
    assert rig.current.resolve().name == "good" and h.releases_state() == OLD
    assert not rig.pending.exists()


def test_queued_setup_activation_rechecks_both_mount_and_transport(rig, monkeypatch):
    h = rig.helper
    rig.maintenance = {"state": "maintenance"}
    queued = []

    def timer(delay, callback, *, args):
        return SimpleNamespace(start=lambda: queued.append(lambda: callback(*args)))

    monkeypatch.setattr(h.threading, "Timer", timer)
    monkeypatch.setattr(h, "status", h.visible_releases)
    h.handle({"op": "update", "release": "next"})
    monkeypatch.setattr(h, "inspect_mount", lambda *_: ("wrong-volume", "The drive changed"))
    queued.pop()()
    assert h.JOB["state"] == "failed" and not h.LOCK.locked()
    assert not rig.calls and not rig.pending.exists()
