"""Mounted backup selection uses synthetic disks only."""
import asyncio
import json
from pathlib import Path
import threading
from types import SimpleNamespace

import pytest

from studio import backups
from studio.backups import Backups
from studio.service import Studio
from studio.storage import StudioError, atomic_json, read_json


@pytest.fixture
def picker(config, fake_engine, monkeypatch):
    app = Studio(config, fake_engine)
    b = app.backups
    rows = {}

    def add(path, device, uuid, filesystem="exfat", flags="rw", source="/dev/test"):
        rows[path] = dict(target=path, device=device, uuid=uuid, fstype=filesystem,
                          source=source, options=flags)

    add("/", 1, "system")
    add(str(config.drive), 2, "recorder")
    add("/mnt/old", 3, "drive-a")
    add("/media/user/Another drive", 4, "drive-b")
    add("/media/primary", 2, "alias")
    add("/media/pi", 1, "alias")
    add("/mnt/readonly", 5, "ro-drive", flags="ro")
    add("/mnt/nas", 6, None, "cifs", source="//private:password@nas/share")
    add("/mnt/denied", 7, "no-access")
    add("/mnt/unmounted", 8, None, "autofs")
    add("/mnt-other/private", 9, "other")

    def inspect(path):
        assert str(path) not in ("/mnt/unmounted", "/mnt-other/private")
        return rows.get(str(path), rows["/"])

    def mounts(command, **kwargs):
        assert command[0] == "findmnt" and "--list" in command and kwargs["timeout"] <= 5
        return SimpleNamespace(stdout=json.dumps({"filesystems": list(rows.values())}))

    monkeypatch.setattr(b, "inspect", inspect)
    monkeypatch.setattr(backups, "subprocess", SimpleNamespace(run=mounts, SubprocessError=Exception))
    monkeypatch.setattr(backups, "disk_id", lambda info: info["device"])
    monkeypatch.setattr(backups.os, "access", lambda path, *a, **kw: str(path) != "/mnt/denied")
    monkeypatch.setattr(backups.shutil, "disk_usage", lambda _: SimpleNamespace(free=500, total=1000))
    return app, b, rows


def selection(result, path):
    return next(x for x in result["destinations"] if x["path"] == path)


async def test_picker_shows_only_real_mounts_and_never_exposes_network_source(picker):
    app, b, rows = picker
    info = await app.command("backup-destinations", {})
    assert info["revision"] == b.status()["revision"]
    assert {x["path"] for x in info["destinations"] if x["eligible"]} == {
        "/mnt/old", "/media/user/Another drive", "/mnt/nas"}
    assert not b.settings_path.exists()
    assert "/mnt/unmounted" not in json.dumps(info)
    for path in ("/mnt/readonly", "/media/pi", "/media/primary", "/mnt/denied"):
        item = selection(info, path)
        assert item["reason"] and not item["token"]
    nas = selection(info, "/mnt/nas")
    assert nas["kind"] == "network" and nas["free_bytes"] == 500 and nas["total_bytes"] == 1000
    status = await app.command("backup-settings", {
        "path": nas["path"], "enabled": True, "token": nas["token"], "revision": info["revision"]})
    assert status["available"] and status["identity"]["fstype"] == "cifs"
    assert status["total_bytes"] == 1000 and status["free_bytes"] == 500
    assert "private" not in json.dumps([status, info])
    assert selection(b.destinations(), "/mnt/nas")["saved"]


def test_replaced_disk_and_stale_browser_cannot_silently_rebind(picker):
    app, b, rows = picker
    info = b.destinations()
    token = selection(info, "/mnt/old")["token"]
    b.configure("/mnt/old", True, token=token, revision=info["revision"])
    revision = b.status()["revision"]
    assert revision != info["revision"]
    saved = read_json(b.settings_path)
    with pytest.raises(StudioError):
        b.configure("/mnt/old", False, token=token, revision=info["revision"])
    with pytest.raises(StudioError):
        b.configure("/mnt/nas", True, revision=revision)
    rows["/mnt/old"]["uuid"] = "new-disk"
    assert not b.refresh()["available"]
    assert not selection(b.destinations(), "/mnt/old")["saved"]
    for picked in (token, None):
        with pytest.raises(StudioError):
            b.configure("/mnt/old", True, revision=revision, token=picked)
    assert read_json(b.settings_path) == saved == b.settings
    del rows["/mnt/old"]
    assert not b.configure("/mnt/old", False, revision=revision)["enabled"]
    assert b.settings["identity"] == saved["identity"]


def test_old_results_cannot_follow_a_new_drive(picker, monkeypatch):
    app, b, rows = picker
    b.configure("/mnt/old", True)
    atomic_json(b.job_path, {"state": "complete", "message": "old proof"})
    restarted = Backups(b.storage, b.state_dir, inspector=b.inspect)
    assert restarted.status()["job"]["state"] == "idle"
    monkeypatch.setattr(b, "create", lambda: {"snapshot": "fixture"})
    b.job = {"state": "running"}
    assert b.status()["job"]["state"] == "running"
    b.run("create", {})
    assert b.status()["job"]["state"] == "complete"
    assert Backups(b.storage, b.state_dir).status()["job"]["state"] == "complete"
    b.configure("/mnt/nas", True)
    assert b.status()["job"]["state"] == "idle"
    assert Backups(b.storage, b.state_dir).status()["job"]["state"] == "idle"


async def test_busy_or_concurrent_picker_never_blocks_control(picker, monkeypatch):
    app, b, _ = picker
    started = threading.Event()
    release = threading.Event()
    calls = []

    def stall():
        calls.append(1)
        started.set()
        release.wait(3)
        return {"destinations": [], "revision": b.status()["revision"]}

    monkeypatch.setattr(b, "destinations", stall)
    app.state = "recording"
    with pytest.raises(StudioError):
        await app.command("backup-destinations", {})
    assert not calls
    app.state = "idle"
    requests = [asyncio.create_task(app.command("backup-destinations", {})) for _ in range(2)]
    try:
        assert await asyncio.to_thread(started.wait, 1)
        await asyncio.sleep(.02)
        assert not app.lock.locked() and calls == [1]
    finally:
        release.set()
    for request in requests:
        assert (await request)["destinations"] == []


def test_bad_saved_identity_does_not_break_status_or_rebind(picker):
    _, b, _ = picker
    atomic_json(b.settings_path, {"path": "/mnt/old", "enabled": True,
                                  "identity": {"source": "old"}})
    restarted = Backups(b.storage, b.state_dir, inspector=b.inspect)
    status = restarted.refresh()
    assert not status["available"] and status["identity"] is None
    assert not selection(restarted.destinations(), "/mnt/old")["saved"]


async def test_timeout_keeps_one_worker_until_probe_returns(picker, monkeypatch):
    app, b, _ = picker
    release = threading.Event()
    calls = []
    wait_for = asyncio.wait_for

    def stall():
        calls.append(1)
        release.wait(3)
        return {"destinations": [], "revision": b.revision}

    async def short_wait(task, timeout):
        assert 0 < timeout <= 5
        return await wait_for(task, .05)

    monkeypatch.setattr(b, "destinations", stall)
    monkeypatch.setattr(asyncio, "wait_for", short_wait)
    try:
        for _ in range(2):
            with pytest.raises(StudioError, match="timed out"):
                await app.command("backup-destinations", {})
        assert calls == [1] and not app.backup_scan.done()
        assert not app.lock.locked()
    finally:
        release.set()
    assert (await app.backup_scan)["destinations"] == []
