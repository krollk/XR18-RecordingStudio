"""Independent support history using synthetic observations and temporary files."""
import hashlib
import json
import os
import stat

import pytest

from deploy.recovery import xr18_history as history


BOOT = "private-boot-ID"
FACTS = dict(web="active", engine="active", sharing="inactive", gateway="active",
             helper="online", link="up", address="present", usb="present",
             console="online", capture="idle", routing="live", drive="available",
             power="healthy", audio="ok", transport="idle", activation="none")


@pytest.fixture
def path(tmp_path):
    return tmp_path / "history.json"


def test_sanitized_restart_and_new_boot(path):
    monitor = history.History(path)
    assert monitor.report() == {"version": 1, "storage": "empty", "boots": []}
    assert history.clean_facts(FACTS) == FACTS
    raw = {**FACTS, "title": "private-title", "gateway": "private-host", "link": ["up"],
           "capture": 1, "audio": None, "drive": "unavailable", "activation": "rolled_back"}
    safe = history.clean_facts(raw)
    assert safe == {**FACTS, "gateway": "unknown", "link": "unknown", "capture": "unknown",
                    "audio": "unknown", "drive": "unavailable", "activation": "rolled_back"}
    monitor.observe(BOOT, 300, raw)
    monitor = history.History(path)
    assert monitor.report()["storage"] == "ready"
    assert monitor.report()["boots"] == [
        {"first_ms": 300, "last_ms": 300, "initial": safe, "facts": safe, "incidents": []}]
    monitor.observe(BOOT, 400, FACTS)
    assert len(history.History(path).report()["boots"]) == 1
    monitor = history.History(path)
    monitor.observe("second-boot", 10, FACTS)
    report = history.History(path).report()
    older, latest = report["boots"]
    assert older["first_ms"] == 300 and older["last_ms"] == 400
    assert older["facts"] == FACTS and older["initial"] == safe
    assert latest["last_ms"] == latest["first_ms"] == 10 and latest["incidents"] == []
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert "private-" not in json.dumps(report) + path.read_text()
    assert hashlib.sha256(b"second-boot").hexdigest() not in json.dumps(report)


def test_flapping_is_bounded_without_losing_first_transition(path, monkeypatch):
    original = os.replace
    writes = []

    def replace(*args):
        writes.append(args)
        original(*args)

    monkeypatch.setattr(os, "replace", replace)
    monitor = history.History(path)
    for i in range(31):
        monitor.observe(BOOT, i * 1_000, {**FACTS, "web": "failed" if i % 2 else "active"})
    assert len(writes) == 2
    assert monitor.report()["storage"] == "pending"
    monitor.observe(BOOT, 61_000, FACTS)
    assert len(writes) == 3
    boot = history.History(path).report()["boots"][0]
    assert boot["incidents"] == [{"component": "web", "from": "active", "first_state": "failed",
                                  "state": "active", "at_ms": 1_000, "last_ms": 30_000, "changes": 30}]
    monitor.observe(BOOT, 61_001, FACTS)
    monitor.observe(BOOT, 960_999, FACTS)
    assert len(writes) == 3
    monitor.observe(BOOT, 961_000, FACTS)
    assert len(writes) == 4


def test_boot_and_event_limits_survive_restart(path):
    monitor = history.History(path)
    for boot in range(10):
        for i in range(41):
            at = boot + i * 60_000
            monitor.observe(str(boot), at, {**FACTS, "capture": "interrupted" if i % 2 else "idle"})
    assert path.stat().st_size < 65_536
    boots = history.History(path).report()["boots"]
    assert [item["first_ms"] for item in boots] == list(range(2, 10))
    for boot in boots:
        assert len(boot["incidents"]) == 32
        assert boot["incidents"][0]["at_ms"] == boot["first_ms"] + 60_000
        assert boot["incidents"][-1]["last_ms"] == boot["last_ms"]


def test_regressed_invalid_samples_and_client_mutations_do_not_change_history(path):
    monitor = history.History(path)
    monitor.observe(BOOT, 500, FACTS)
    expected = monitor.report()
    for t in (100, -1, True, 2**63, float("nan"), "private-time"):
        monitor.observe(BOOT, t, {"web": "failed"})
    for boot in ("", None, "x" * 512):
        monitor.observe(boot, 600, FACTS)
    monitor.report()["boots"][0]["facts"]["web"] = "private-host"
    assert monitor.report() == expected


@pytest.mark.parametrize("malformed", [b"not-json", b"[", b"[" * 5000, b"x" * 65537, b"{}", b"null"])
def test_rebuild_invalid_file_without_leaking_or_repeatedly_reading_it(path, malformed):
    path.write_bytes(malformed)
    monitor = history.History(path)
    assert monitor.report()["storage"] == "invalid" and not monitor.report()["boots"]
    monitor.observe(BOOT, 10, FACTS)
    assert monitor.report()["storage"] == "invalid"
    assert history.History(path).report()["storage"] == "ready"


@pytest.mark.parametrize("field,value", [
    ("state", "private-state"), ("from", []), ("component", "private-host"),
    ("at_ms", False), ("last_ms", 500000), ("changes", -1), ("extra", "private-note"),
])
def test_private_or_corrupt_reloaded_fields_are_never_reflected(path, field, value):
    monitor = history.History(path)
    monitor.observe(BOOT, 0, FACTS)
    monitor.observe(BOOT, 1, {**FACTS, "web": "unresponsive"})
    stored = json.loads(path.read_text())
    stored["boots"][0]["incidents"][0][field] = value
    path.write_text(json.dumps(stored))
    report = history.History(path).report()
    assert report["storage"] == "invalid" and report["boots"] == []


@pytest.mark.parametrize("failure", ["file", "replace", "directory"])
def test_atomic_failure_backoff_and_retry_even_without_new_incident(path, failure, monkeypatch):
    monitor = history.History(path)
    monitor.observe(BOOT, 10, FACTS)
    previous = path.read_bytes()
    sync, replace = os.fsync, os.replace
    steps = []

    def trip(step):
        steps.append(step)
        if step == failure:
            raise OSError("private-path on disk")

    def write(fd):
        trip("directory" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file")
        sync(fd)

    def publish(*args):
        trip("replace")
        replace(*args)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", write)
        patch.setattr(os, "replace", publish)
        for t in range(20, 60_020, 500):
            monitor.observe(BOOT, t, {**FACTS, "audio": "overrun"})
        order = ["file", "replace", "directory"]
        assert steps == order[:order.index(failure) + 1]
        assert monitor.report()["storage"] == "unavailable"
        assert "private-path" not in json.dumps(monitor.report())
        assert list(path.parent.iterdir()) == [path]
        assert (path.read_bytes() == previous) is (failure != "directory")
        assert history.History(path).report()["storage"] == "ready"
    monitor.observe(BOOT, 60_020, {**FACTS, "audio": "overrun"})
    assert monitor.report()["storage"] == "ready"
    assert history.History(path).report() == monitor.report()


def test_report_never_reopens_file(path):
    monitor = history.History(path)
    monitor.observe(BOOT, 0, FACTS)
    first = monitor.report()
    path.unlink()
    assert monitor.report() == first and not path.exists()


def test_unreadable_file_is_retried_without_overwriting_prior_history(path, monkeypatch):
    history.History(path).observe(BOOT, 100, FACTS)
    previous = path.read_bytes()
    attempts = []

    def unavailable(file):
        attempts.append(file)
        raise PermissionError("temporary access failure")

    with monkeypatch.context() as patch:
        patch.setattr(history, "_load", unavailable)
        monitor = history.History(path)
        for at in range(200, 60_200, 100):
            monitor.observe(BOOT, at, FACTS)
        assert monitor.report()["storage"] == "unavailable"
        assert path.read_bytes() == previous and len(attempts) <= 2
    monitor.observe(BOOT, 60_200, {**FACTS, "power": "low"})
    restored = history.History(path).report()
    assert restored["storage"] == "ready"
    assert restored["boots"][0]["first_ms"] == 100
    assert restored["boots"][0]["incidents"][0]["state"] == "low"


def test_interrupted_save_keeps_prior_document_until_retry(path):
    history.History(path).observe(BOOT, 10, FACTS)
    partial = path.parent / ".history.json.tmp"
    partial.write_bytes(b'{"private-path":')
    monitor = history.History(path)
    assert monitor.report()["storage"] == "ready"
    monitor.observe(BOOT, 11, {**FACTS, "drive": "missing"})
    assert not partial.exists()
    assert history.History(path).report() == monitor.report()


def test_history_refuses_symlink(path):
    target = path.parent / "real.json"
    history.History(target).observe(BOOT, 10, FACTS)
    original = target.read_bytes()
    path.symlink_to(target)
    monitor = history.History(path)
    monitor.observe(BOOT, 20, FACTS)
    assert monitor.report() == {"version": 1, "storage": "unavailable", "boots": []}
    assert target.read_bytes() == original and path.is_symlink()


def test_full_history_with_longest_states_and_large_counters_fits_limit(path):
    facts = {key: max((*options, "unknown"), key=len) for key, options in history.STATES.items()}
    start = 2**53 - 32 * 60_000
    events = []
    for i in range(32):
        at = start + i * 60_000
        events.append(dict(component="activation", at_ms=at, last_ms=at + 59_999,
                           first_state="rolled_back", state="rollback_failed",
                           changes=2**31 - 2, **{"from": "rollback_failed"}))
    boot = dict(first_ms=start, last_ms=2**53 - 1, initial=facts, facts=facts, incidents=events)
    history._save(path, "a" * 64, [boot] * 8)
    assert path.stat().st_size < 65_536
    assert history.History(path).report()["boots"] == [boot] * 8
