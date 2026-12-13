"""Local files only. Exercise staging and the unprivileged, independent sampler."""
import hashlib
import json
import os
from pathlib import Path
import stat

import pytest

from test_recovery import load


NAME = "private_show_123"
LABEL = "Private session description"
RELEASE = {
    "studio/web.py": b"VERSION = 7\n",
    "studio/static/ui/index.html": b"homepage",
    "studio/static/ui/assets/app-123abc.js": b"new asset",
    "studio/static/style.css": b"stylesheet",
    "studio/audio_tools/tool.py": b"VERSION = 3\n",
    "build/xr18-engine": b"unused default engine",
}
HOST = {
    "appliance-control.py": "libexec/xr18-appliance.py",
    "share-control.py": "libexec/xr18-share-control.py",
    "recovery/studio-upstream.py": "libexec/xr18-studio-upstream.py",
    "recovery/recovery-api.py": "libexec/xr18-recovery-api.py",
    "recovery/xr18_build.py": "libexec/xr18_build.py",
    "recovery/xr18_support.py": "libexec/xr18_support.py",
    "recovery/xr18_history.py": "libexec/xr18_history.py",
    **{f"recovery/{item}": f"share/xr18-gateway/recovery/{item}"
       for item in ("index.html", "recovery.js", "recovery.css")},
}
GROUPS = {"backend", "engine", "ui", "recovery", "appliance", "share", "gateway"}


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def digest(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def stage(tmp_path, monkeypatch):
    manager = load(Path("manage-releases.py"))
    manager.control.RELEASES = tmp_path / "releases"
    source = tmp_path / "src"
    for filename, data in RELEASE.items():
        write(source / filename, data)
    for filename, installed in HOST.items():
        write(source / "deploy" / filename, filename.encode())
        write(tmp_path / "usr/local" / installed, filename.encode())
    binary = tmp_path / "old-engine"
    binary.write_bytes(b"previous engine")
    monkeypatch.setattr(manager.os, "chown", lambda *_: None)

    # Simulate a root-owned release directory only. Run real manifest checks.
    original_stat = Path.stat

    def as_admin(path, *args, **kwargs):
        actual = original_stat(path, *args, **kwargs)
        if path.is_relative_to(manager.control.RELEASES):
            fields = list(actual)
            fields[4] = 0
            return os.stat_result(fields)
        return actual

    monkeypatch.setattr(Path, "stat", as_admin)

    def create(name=NAME):
        previous = os.umask(0o077)
        try:
            manager.stage(source, name, LABEL, engine=binary)
        finally:
            os.umask(previous)
        return manager.control.RELEASES / name

    return create


def test_stage_exports_only_component_hashes_and_covers_them_in_manifest(stage, tmp_path):
    root = stage()
    record = root / "build.json"
    assert record.is_file()
    assert stat.S_IMODE(record.stat().st_mode) == 0o644
    manifest = json.loads((root / "release.json").read_text())
    assert manifest["files"]["build.json"] == digest(record.read_bytes())
    assert stat.S_IMODE(root.parent.stat().st_mode) == 0o755
    data = json.loads(record.read_text())
    assert data.keys() == {"schema", "state_format", "release_id", "components"}
    assert data["schema"] == data["state_format"] == 1
    assert data["release_id"] == digest(NAME.encode())
    assert set(data["components"]) == GROUPS
    assert data["components"]["engine"] == digest(b"previous engine")
    assert data["components"]["appliance"] == digest(b"appliance-control.py")
    for private in (NAME, LABEL, str(tmp_path), "audio_tools", "app-123abc.js"):
        assert private not in record.read_text()
    staged_again = json.loads((stage("another_name") / "build.json").read_text())
    assert staged_again["components"] == data["components"]
    assert staged_again["release_id"] != data["release_id"]


@pytest.fixture
def sampler(stage, tmp_path):
    root = stage()
    (tmp_path / "current").symlink_to(root)
    module = load(Path("recovery/xr18_build.py"))
    module.BASE = module.HOST_ROOT = tmp_path
    return module


def test_independent_report_handles_private_manifest_and_staged_releases(sampler, stage, tmp_path):
    (tmp_path / "current/release.json").unlink()
    report = sampler.build_report(idle=True)
    assert report["schema"] == 1
    assert report["state"] == "matched"
    assert report["release_id"] == digest(NAME.encode())
    assert set(report["components"]) == GROUPS
    for component in report["components"].values():
        assert component["state"] == "matched"
        assert len(component["sha256"]) == 64
        assert component["sha256"] == component["expected_sha256"]
    assert len(json.dumps(report)) < 2500
    for private in (NAME, LABEL, str(tmp_path), "studio/", "assets", ".py", "xr18-engine"):
        assert private not in json.dumps(report)
    other = stage("previous")
    (other / "studio/web.py").write_text("VERSION = 1")
    assert sampler.build_report(idle=True, release="previous")["state"] == "mixed"
    assert sampler.build_report(idle=True, release="../current")["state"] == "unknown"


@pytest.mark.parametrize(("relative", "component"), [
    ("current/studio/audio_tools/tool.py", "backend"),
    ("current/studio/static/ui/assets/app-123abc.js", "ui"),
    ("current/studio/static/style.css", "ui"),
    ("current/studio/extra.py", "backend"),
    ("current/xr18-engine", "engine"),
    ("usr/local/libexec/xr18-share-control.py", "share"),
    ("usr/local/libexec/xr18-appliance.py", "appliance"),
    ("usr/local/libexec/xr18-studio-upstream.py", "gateway"),
    ("usr/local/libexec/xr18_support.py", "recovery"),
    ("usr/local/libexec/xr18_history.py", "recovery"),
    ("usr/local/libexec/xr18_build.py", "recovery"),
    ("usr/local/share/xr18-gateway/recovery/recovery.js", "recovery"),
])
def test_mixed_revisions_are_attributed_to_the_changed_component(sampler, tmp_path, relative, component):
    (tmp_path / relative).write_bytes(b"replacement")
    report = sampler.build_report(idle=True)
    assert report["state"] == "mixed"
    changed = report["components"].pop(component)
    assert changed["state"] == "drift"
    assert changed["sha256"] != changed["expected_sha256"]
    assert {item["state"] for item in report["components"].values()} == {"matched"}


def test_legacy_observations_never_claim_verified_provenance(sampler, tmp_path):
    (tmp_path / "current/build.json").unlink()
    report = sampler.build_report(idle=True)
    assert report["state"] == "legacy"
    assert report["components"]["engine"] == {
        "state": "observed", "sha256": digest(b"previous engine"), "expected_sha256": None,
    }
    assert LABEL not in json.dumps(report)


def test_staging_without_host_sources_leaves_their_baseline_unknown(sampler, stage, tmp_path):
    (tmp_path / "src/deploy/share-control.py").unlink()
    stage("release-only")
    report = sampler.build_report(idle=True, release="release-only")
    assert report["state"] == "unknown"
    assert report["components"]["engine"]["state"] == "matched"
    assert report["components"]["share"]["state"] == "observed"
    assert report["components"]["share"]["expected_sha256"] is None


@pytest.mark.parametrize("bad_record", [b"{", b"[]", b"x" * 65536, b'{"schema":false}'])
def test_malformed_build_record_cannot_supply_private_fields(sampler, tmp_path, bad_record):
    (tmp_path / "current/build.json").write_bytes(bad_record)
    report = sampler.build_report(idle=True)
    assert report["state"] == "unknown"
    assert report["components"]["backend"]["state"] == "observed"


def test_replaced_record_does_not_authenticate_another_release(sampler, stage, tmp_path):
    other = stage("other")
    (tmp_path / "current/build.json").write_bytes((other / "build.json").read_bytes())
    report = sampler.build_report(idle=True)
    assert report["state"] == "mixed"
    assert report["release_id"] == digest(NAME.encode())


def test_unavailable_files_and_unsafe_targets_are_not_followed(sampler, tmp_path):
    private = tmp_path / "private"
    private.write_text(LABEL)
    share = tmp_path / "usr/local/libexec/xr18-share-control.py"
    share.unlink()
    share.symlink_to(private)
    (tmp_path / "current/xr18-engine").unlink()
    (tmp_path / "current/studio/more").symlink_to(tmp_path, target_is_directory=True)
    report = sampler.build_report(idle=True)
    assert report["state"] == "unknown"
    for group in ("share", "backend", "engine"):
        assert report["components"][group]["sha256"] is None
    assert digest(LABEL.encode()) not in json.dumps(report)
    assert report["components"]["gateway"]["state"] == "matched"
    (tmp_path / "current").unlink()
    (tmp_path / "current").symlink_to(tmp_path)
    report = sampler.build_report(idle=True)
    assert report["state"] == "unknown"
    assert report["release_id"] is None
    assert report["components"]["appliance"]["state"] == "observed"


def test_oversized_engine_yields_no_unbounded_read(sampler, tmp_path):
    with (tmp_path / "current/xr18-engine").open("wb") as binary:
        binary.truncate(256 * 1024 * 1024)
    report = sampler.build_report(idle=True)
    assert report["state"] == "unknown"
    assert report["components"]["engine"]["sha256"] is None


def test_defer_when_busy_and_abort_if_idle_check_is_revoked(sampler, monkeypatch):
    checks = 0

    def idle():
        nonlocal checks
        checks += 1
        return checks < 3

    report = sampler.build_report(idle=idle)
    assert checks == 3
    assert report["state"] == "deferred"
    assert all(not item["sha256"] for item in report["components"].values())
    monkeypatch.setattr(sampler, "release_token", lambda: pytest.fail("Unexpected filesystem probe"))
    monkeypatch.setattr(sampler.hashlib, "sha256", lambda *_: pytest.fail("Unexpected digest"))
    assert sampler.build_report()["state"] == "deferred"
    assert sampler.build_report(idle=False)["state"] == "deferred"


def test_release_token_tracks_current_and_host_updates_without_hashing(sampler, stage, tmp_path, monkeypatch):
    other = stage("other")
    monkeypatch.setattr(sampler.hashlib, "sha256", lambda *_: pytest.fail("Unexpected digest"))
    token = sampler.release_token()
    assert sampler.release_token() == token
    (tmp_path / "current").unlink()
    (tmp_path / "current").symlink_to(other)
    assert token != sampler.release_token()
    token = sampler.release_token()
    (tmp_path / "usr/local/libexec/xr18-appliance.py").write_bytes(b"new")
    assert token != sampler.release_token()


def test_lost_idle_authority_aborts_without_consulting_a_stale_cache(sampler):
    checks = 0

    def idle():
        nonlocal checks
        checks += 1
        if checks == 3:
            raise TimeoutError("controller unavailable")
        return True

    assert sampler.build_report(idle=idle)["state"] == "deferred"
    assert checks == 3


def test_sampler_tolerates_broken_or_looping_host_links(sampler, tmp_path):
    path = tmp_path / "usr/local/libexec/xr18-appliance.py"
    path.unlink()
    path.symlink_to(path)
    report = sampler.build_report(idle=True)
    assert report["state"] == "unknown"
    assert report["components"]["appliance"]["sha256"] is None
    assert report["components"]["recovery"]["state"] == "matched"


def test_sampler_discards_a_scan_spanning_two_releases(sampler, stage, tmp_path):
    other = stage("other")
    calls = 0

    def idle():
        nonlocal calls
        calls += 1
        if calls == 3:
            (tmp_path / "current").unlink()
            (tmp_path / "current").symlink_to(other)
        return True

    report = sampler.build_report(idle=idle)
    assert calls >= 3 and report["state"] == "unknown"
    assert report["release_id"] is None
    assert all(item["sha256"] is None for item in report["components"].values())


def test_staged_report_permits_only_simple_names(sampler, tmp_path):
    for invalid in ("../current", str(tmp_path / "releases" / NAME), NAME + "/"):
        assert sampler.build_report(idle=True, release=invalid)["state"] == "unknown"
