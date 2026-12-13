"""Real release bytes, checksums, fsync journals and links. All services are simulated."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
import wave

import pytest

from test_appliance import appliance
from test_recovery import load


OLD = {"current": "stable", "previous": "earlier"}
NEW = {"current": "candidate", "previous": "stable"}
UNITS = {"engine": "xr18-engine.service", "web": "xr18-web.service",
         "sharing": "smbd.service", "gateway": "xr18-gateway.service"}


def files(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def seal(helper, name):
    root = helper.RELEASES / name
    hashes = {path: hashlib.sha256(data).hexdigest() for path, data in files(root).items()
              if path != "release.json"}
    helper.persist(root / "release.json", {"label": "private fixture", "files": hashes})


@pytest.fixture
def device(appliance, tmp_path, monkeypatch):
    h = appliance
    sim = SimpleNamespace(h=h, calls=[], clock=10., boot="fixture-boot", failure="", busy=False,
                          current=h.BASE / "current", pending=h.STATE / "pending.json")
    # Simulate uid 0 on the temporary release tree only. All path and mode
    # checks, manifest walks, checksums, journal files and symlinks are real.
    original_stat = Path.stat

    def stat(path, *args, **kwargs):
        info = original_stat(path, *args, **kwargs)
        if path.is_relative_to(h.RELEASES):
            values = list(info)
            values[4] = 0
            return os.stat_result(values)
        return info

    monkeypatch.setattr(Path, "stat", stat)
    manager = load(Path("manage-releases.py"))
    monkeypatch.setattr(manager, "control", h)
    monkeypatch.setattr(manager.os, "chown", lambda *_: None)
    for name in ("earlier", "stable", "candidate"):
        root = (h.RELEASES if name == "earlier" else tmp_path / "source") / name
        (root / "studio/static/ui").mkdir(parents=True)
        (root / "studio/static/ui/index.html").write_text(f"<title>{name}</title>")
        (root / "studio/web.py").write_text(f"RELEASE = {name!r}\n")
        (root / "xr18-engine").write_bytes(b"fixture-binary\0" + name.encode())
        if name != "earlier":
            manager.stage(root, name, "private fixture", engine=root / "xr18-engine")
            continue
        seal(h, name)  # Existing releases may predate build records.
        for path in (root, *root.rglob("*")):
            path.chmod(0o755 if path.is_dir() or path.name == "xr18-engine" else 0o644)
    h.select_release("stable")
    h.persist(h.STATE / "releases.json", OLD)
    sim.stable = files(sim.current)
    retained = sim.retained = tmp_path / "retained"
    drive = retained / "recordings"
    take = drive / "fixture/take-0001"
    (take / "gen-test").mkdir(parents=True)
    with wave.open(str(take / "gen-test/input1.wav"), "wb") as out:
        out.setparams((1, 3, 48000, 0, "NONE", "uncompressed"))
        out.writeframes(b"\x00\x01\x00" * 4800)
    h.persist(take / "take.json", {"generation": "gen-test", "frames": 4800})
    h.persist(drive / ".songs.json", {"version": 1, "songs": [{"id": "test-song"}]})
    (retained / "personal-mixes").mkdir()
    h.persist(retained / "personal-mixes/fixture.json", {"id": "fixture", "revision": "original"})
    h.persist(retained / "routing-backup.json", {"values": {"/ch/01/config/source": 1}})
    (retained / "studio.toml").write_text('[studio]\nsample_rate = 48000\n')
    sim.original = files(retained)

    def controller(config):
        candidate = sim.current.resolve().name == "candidate"
        return {"state": "idle", "engine_online": True, "engine": {"mode": "idle"},
                "soundcheck": {"return_available": sim.busy},
                "storage_error": "fixture drive error" if candidate and sim.failure else None}

    def service(*args):
        assert args[0] == "systemctl" and args[1] in ("stop", "start")
        assert sim.pending.exists()
        sim.calls.append((args[1], sim.current.resolve().name))
        if sim.calls[-1] == ("start", "stable") and sim.failure == "restore":
            raise OSError("private fixture service error")
        return ""

    def sleep(seconds):
        sim.clock += seconds
        assert sim.clock < 250

    monkeypatch.setattr(h, "boot_id", lambda: sim.boot)
    monkeypatch.setattr(h, "time", SimpleNamespace(monotonic=lambda: sim.clock, sleep=sleep))
    monkeypatch.setattr(h, "run", service)
    monkeypatch.setattr(h, "controller_status", controller)
    monkeypatch.setattr(h, "studio_config", lambda: {"drive": str(retained)})
    monkeypatch.setattr(h, "unit_properties", lambda *_: {"ActiveState": "active", "FreezerState": "running"})
    monkeypatch.setattr(h, "recording_mount", lambda _: (retained, tmp_path / "absent-device", "fake.mount", "ext4"))
    monkeypatch.setattr(h, "inspect_mount", lambda *_: ("ready", "fixture"))
    monkeypatch.setattr(h, "require_engine_idle", lambda *args, **kwargs: None)
    monkeypatch.setattr(h, "network_status", lambda: {"hostname": "private", "links": [], "network": []})
    return sim


def activation(sim):
    return sim.h.handle({"op": "recovery_status"})["activation"]


def assert_restored(sim):
    assert sim.current.resolve() == sim.h.verify_release("stable")
    assert files(sim.current) == sim.stable
    assert files(sim.retained) == sim.original
    assert sim.h.releases_state() == OLD and not sim.pending.exists()


def interrupted(sim, *, published=False):
    # Hard loss after changing the symlink, either side of writing releases.json.
    sim.h.persist(sim.pending, {"old": OLD, "target": "candidate"})
    sim.h.select_release("candidate")
    if published:
        sim.h.persist(sim.h.STATE / "releases.json", NEW)


def test_failed_activation_restores_verified_files_and_retained_state(device):
    device.failure = "startup"
    with pytest.raises(ValueError, match="Previous release restored"):
        device.h.switch_release("candidate")
    assert_restored(device)
    assert device.calls == [("stop", "stable"), ("start", "candidate"),
                            ("stop", "candidate"), ("start", "stable")]
    assert activation(device) == {"state": "rolled_back", "monotonic_ms": 100000, "same_boot": True}
    device.boot = "later-boot"
    assert activation(device) == {"state": "rolled_back", "monotonic_ms": 100000, "same_boot": False}


@pytest.mark.parametrize("published", [False, True])
def test_interrupted_activation_replays_the_previous_release(device, published):
    interrupted(device, published=published)
    assert activation(device)["state"] == "pending"
    device.h.recover_pending()
    assert_restored(device)
    assert activation(device)["state"] == "rolled_back"


def test_failed_restore_keeps_recovery_intent_until_a_safe_retry(device):
    device.failure = "restore"
    with pytest.raises(OSError, match="fixture service"):
        device.h.switch_release("candidate")
    assert device.pending.exists() and activation(device)["state"] == "rollback_failed"
    assert files(device.retained) == device.original
    device.failure = ""
    device.h.recover_pending()
    assert_restored(device)
    assert activation(device)["state"] == "rolled_back"


def test_busy_recovery_stays_pending_and_never_stops_a_service(device):
    interrupted(device)
    device.busy = True
    with pytest.raises(ValueError, match="deferred"):
        device.h.recover_pending()
    assert activation(device)["state"] == "pending"
    assert device.pending.exists() and not device.calls


@pytest.mark.parametrize("fault", [
    "checksum", "writable", "not-executable", "symlink", "state-format", "identity", "stale", "ledger",
    "bad-record", "private-engine", "private-directory", "private-file", "private-root",
])
def test_incompatible_or_uncertain_rollback_never_touches_services(device, fault):
    h = device.h
    interrupted(device)
    stable = h.RELEASES / "stable"
    if fault == "checksum":
        (stable / "xr18-engine").write_bytes(b"corrupt")
    elif fault == "writable":
        (stable / "studio/web.py").chmod(0o666)
    elif fault == "not-executable":
        (stable / "xr18-engine").chmod(0o644)
    elif fault == "private-engine":
        (stable / "xr18-engine").chmod(0o750)
    elif fault == "private-directory":
        (stable / "studio").chmod(0o700)
    elif fault == "private-file":
        (stable / "studio/web.py").chmod(0o600)
    elif fault == "private-root":
        stable.chmod(0o700)
    elif fault == "symlink":
        (stable / "studio/web.py").unlink()
        (stable / "studio/web.py").symlink_to(device.retained / "studio.toml")
    elif fault in ("state-format", "identity"):
        build = json.loads((stable / "build.json").read_text())
        build.update({"state_format": 2} if fault == "state-format" else {"release_id": "another"})
        h.persist(stable / "build.json", build)
        seal(h, "stable")
    elif fault == "stale":
        h.select_release("earlier")
    elif fault == "bad-record":
        # A forged previous pointer must not be copied into the live ledger.
        h.persist(device.pending, {"old": {**OLD, "previous": "../outside"}, "target": "candidate"})
        h.persist(h.STATE / "releases.json", NEW)
    else:
        h.persist(h.STATE / "releases.json", {"current": "earlier", "previous": ""})
    before = files(h.RELEASES), device.current.resolve(), h.releases_state()
    with pytest.raises(ValueError):
        h.recover_pending()
    assert not device.calls and device.pending.exists()
    assert before == (files(h.RELEASES), device.current.resolve(), h.releases_state())
    assert files(device.retained) == device.original
    assert activation(device)["state"] == "rollback_failed"


def test_unsupported_candidate_is_rejected_before_stopping_anything(device):
    h = device.h
    build = h.RELEASES / "candidate/build.json"
    h.persist(build, {**json.loads(build.read_text()), "state_format": 2})
    build.chmod(0o644)
    seal(h, "candidate")
    with pytest.raises(ValueError, match="retained-state format"):
        h.switch_release("candidate")
    assert_restored(device)
    assert not device.calls


def test_accepted_legacy_release_and_malformed_event_are_reported_safely(device):
    assert activation(device) == {"state": "none", "monotonic_ms": 0, "same_boot": False}
    device.h.switch_release("earlier")
    assert activation(device) == {"state": "accepted", "monotonic_ms": 10000, "same_boot": True}
    assert files(device.retained) == device.original
    receipt = device.h.STATE / "activation.json"
    assert "earlier" not in receipt.read_text()
    device.h.persist(receipt, {"state": "private", "monotonic_ms": -1, "reason": "private details"})
    assert activation(device) == {"state": "unknown", "monotonic_ms": 0, "same_boot": False}


@pytest.mark.parametrize("bad", [{"error": "private"}, {"monotonic_ms": True}, {"state": []},
                                 {"monotonic_ms": -1}, {"state": "private"}, {"boot": None}])
def test_receipt_is_strict_and_never_overrides_the_journal(device, bad):
    h = device.h
    h.persist(h.STATE / "activation.json", {"state": "accepted", "boot": device.boot, "monotonic_ms": 1, **bad})
    assert activation(device) == {"state": "unknown", "monotonic_ms": 0, "same_boot": False}
    interrupted(device)
    assert activation(device) == {"state": "pending", "monotonic_ms": 0, "same_boot": False}


def test_diagnostic_write_failure_never_prevents_safe_rollback(device, monkeypatch):
    persist = device.h.persist

    def full(path, value):
        if path.name == "activation.json":
            raise OSError("fixture disk full")
        persist(path, value)

    monkeypatch.setattr(device.h, "persist", full)
    device.failure = "startup"
    with pytest.raises(ValueError, match="Previous release restored"):
        device.h.switch_release("candidate")
    assert_restored(device)


@pytest.mark.parametrize("broken", [False, True])
def test_support_status_is_fixed_bounded_and_has_no_storage_probes(device, monkeypatch, broken):
    h = device.h
    calls = []

    def units(args, **options):
        calls.append(args)
        assert args[:2] == ["systemctl", "show"] and set(UNITS.values()) <= set(args)
        assert 0 < options["timeout"] <= 2
        if broken:
            raise subprocess.TimeoutExpired(args, 2)
        states = {"engine": "active", "web": "failed", "sharing": "private", "gateway": "activating"}
        return SimpleNamespace(stdout="\n\n".join(
            f"Id={name}\nActiveState={states[key]}\nDescription=private" for key, name in UNITS.items()))

    monkeypatch.setattr(h.subprocess, "run", units)
    monkeypatch.setattr(h, "recording_mount", lambda *_: pytest.fail("unexpected drive probe"))
    monkeypatch.setattr(h, "inspect_mount", lambda *_: pytest.fail("unexpected drive probe"))
    with pytest.raises(ValueError):
        h.handle({"op": "support_status", "release": "private"})
    result = h.handle({"op": "support_status"})
    expected = dict.fromkeys(UNITS, "unknown") if broken else {
        "engine": "active", "web": "failed", "sharing": "unknown", "gateway": "activating"}
    assert result == {"ok": True, "services": expected, "links": [], "network": [],
                      "activation": {"state": "none", "monotonic_ms": 0, "same_boot": False}}
    assert len(calls) == 1
