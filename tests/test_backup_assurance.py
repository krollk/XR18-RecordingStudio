"""Disposable backup drills with synthetic data and a stand-in destination mount."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from studio import backups, edits
from studio.backups import Backups
from studio.edits import Document
from studio.personal_mix import PersonalMixes
from studio.service import Studio
from studio.storage import Storage, StudioError, atomic_json, read_json
from test_personal_mix import mix_value
from test_service import record
from test_songs import song


FULL = {"takes": 1, "songs": 1, "profiles": 1, "room_documents": 1}


def contents(folder):
    return {path.relative_to(folder): path.read_bytes()
            for path in folder.rglob("*") if path.is_file()}


@pytest.fixture
async def library(config, fake_engine, monkeypatch, tmp_path):
    state = tmp_path / "state"
    studio = Studio(replace(config, routing_backup=state / "routing.json"), fake_engine)
    await record(studio)
    value = song()
    saved = studio.songs.save({"songs": [value], "revision": studio.songs.read()["revision"]})
    studio.songs.versions.command({"action": "version-major", "song_id": value["id"], "revision": saved["revision"]})
    profiles = PersonalMixes(studio)
    profile = await profiles.manage({"action": "create", "name": "Fixture"})
    await profiles.member(profile["id"], {
        "action": "save", "revision": profile["revision"], "id": "test", "name": "Monitor", "mix": mix_value(),
    })
    atomic_json(profiles.credentials_path, {"tokens": {"never-include": {}}})
    room = state / "room-control"
    room.mkdir()
    doc = Document(room / ("a" * 24 + "-main.json"), {})
    doc.change(doc.read()["revision"], {"bases": [-10.] * 17, "groups": [], "gains": {}, "presets": [], "icons": {}})
    return configure_backup(studio, tmp_path, monkeypatch)


def configure_backup(studio, tmp_path, monkeypatch):
    mount = tmp_path / "backup"
    mount.mkdir()
    b = studio.backups
    monkeypatch.setattr(b, "destination", lambda *args, **kwargs: (
        mount, mount.stat().st_dev, {"source": "simulated", "fstype": "ext4"}))
    b.configure(str(mount), True)
    return b, mount


def create(b, mount):
    result = b.create()
    key = result["snapshot"]
    folder = mount / b.DIRECTORY / key
    return key, folder, read_json(folder / "snapshot.json")


@pytest.mark.parametrize("existing", [False, True], ids=["journal-only", "stale-mirror"])
def test_backup_uses_committed_songs_after_repeated_mirror_failures(config, fake_engine, monkeypatch, tmp_path, existing):
    studio = Studio(config, fake_engine)
    b, mount = configure_backup(studio, tmp_path, monkeypatch)
    current = studio.songs.read()
    if existing:
        current = studio.songs.save({"revision": current["revision"], "songs": [song()]})

    def fail_mirror(path, value, **kwargs):
        if path == studio.songs.document.path:
            raise OSError("No compatibility copy")
        atomic_json(path, value, **kwargs)

    monkeypatch.setattr(edits, "atomic_json", fail_mirror)
    for title in ("First", "Second"):
        current = studio.songs.save({"revision": current["revision"], "songs": [
            {**song(), "title": title}, {**song(), "id": "song-two"},
        ]})
    studio.songs.versions.command({"action": "version-major", "song_id": "song-one", "revision": current["revision"]})
    before = contents(b.storage.root)
    key, folder, snapshot = create(b, mount)
    assert (".songs.json" in snapshot["files"]) is existing
    assert snapshot["coverage"]["songs"] == 2
    doc = Document(folder / "files" / ".songs.json", {"version": 1, "songs": []})
    assert doc.read()["value"]["songs"] == current["songs"]
    assert doc.read()["revision"] == current["revision"]
    assert doc.version_index() == studio.songs.document.version_index()
    assert b.verify(key)["coverage"]["songs"] == 2
    assert contents(b.storage.root) == before


async def test_verification_reopens_disposable_copy_without_live_sources(library, monkeypatch, fake_engine):
    b, mount = library
    key, folder, snapshot = create(b, mount)
    assert any(name.startswith(".song-versions/entries/") for name in snapshot["files"])
    assert not any("credential" in name for name in snapshot["files"])
    assert not snapshot.get("restored_at")
    calls = list(fake_engine.calls)
    drive, state = contents(b.storage.root), contents(b.state_dir)
    original = b.copy_file
    copied = set()

    def copy(source, target):
        assert source.resolve().is_relative_to(folder / "files")
        assert target.resolve().is_relative_to(mount)
        assert not target.resolve().is_relative_to(folder)
        copied.add(source.resolve().relative_to(folder / "files").as_posix())
        return original(source, target)

    monkeypatch.setattr(b, "copy_file", copy)
    monkeypatch.setattr(b.storage, "check", lambda *args: pytest.fail("Used production storage during restore"))
    result = b.verify(key)
    assert copied == set(snapshot["files"])
    assert result["scope"] == "full" and result["coverage"] == FULL and result["restored_at"]
    assert snapshot["coverage"] == FULL and snapshot["scope"] == "full"
    row, = b.list()
    assert row["coverage"] == FULL and row["restored_at"] == result["restored_at"]
    assert contents(b.storage.root) == drive and contents(b.state_dir) == state
    assert list((mount / b.DIRECTORY).iterdir()) == [folder]
    assert fake_engine.calls == calls


async def test_legacy_snapshot_can_be_rehearsed_then_restored_as_a_new_take(library):
    b, mount = library
    key, folder, snapshot = create(b, mount)
    for field in ("scope", "coverage", "restored_at"):
        snapshot.pop(field, None)
    atomic_json(folder / "snapshot.json", snapshot)
    assert b.list()[0]["id"] == key
    result = b.verify(key)
    assert result["coverage"] == FULL and result["restored_at"]
    restored = b.restore(key, "Band", "take-0001", "New session")
    assert restored["restored"] and restored["session"] == "New session"


async def test_rescue_profiles_without_claiming_drive_coverage(library, monkeypatch):
    b, mount = library

    def absent(*args):
        raise StudioError("Recording drive absent")

    monkeypatch.setattr(b.storage, "check", absent)
    assert b.run("create", {})["state"] == "failed"
    job = b.run("create-state", {})
    assert job["state"] == "complete"
    result = job["result"]
    assert result["scope"] == "state-only"
    folder = mount / b.DIRECTORY / result["snapshot"]
    manifest = read_json(folder / "snapshot.json")
    assert manifest["takes"] == [] and manifest["files"]
    assert all(name.startswith((".room-control/", ".personal-mixes/")) for name in manifest["files"])
    assert not any(b"never-include" in data for data in contents(folder).values())
    verified = b.verify(result["snapshot"])
    assert verified["scope"] == "state-only"
    assert verified["coverage"] == {**FULL, "takes": 0, "songs": 0} and verified["restored_at"]


@pytest.mark.parametrize("damage", ["audio", "song", "song-mirror", "profile", "take", "checkpoint", "profile-file"])
async def test_hashes_alone_do_not_prove_a_restorable_library(library, damage):
    b, mount = library
    key, folder, snapshot = create(b, mount)
    files = snapshot["files"]
    if damage == "take":
        snapshot["takes"][0]["frames"] += 1
    elif damage == "song-mirror":
        # An established mirror disappeared, rather than never being written.
        del files[".songs.json"]
    elif damage in ("checkpoint", "profile-file"):
        prefix = ".song-versions/entries/" if damage == "checkpoint" else ".personal-mixes/"
        missing = [name for name in files if name.startswith(prefix)]
        assert missing
        for name in missing:
            del files[name]
    else:
        name = (next(n for n in files if n.endswith(".wav")) if damage == "audio" else
                ".songs.json" if damage == "song" else
                next(n for n in files if n.startswith(".personal-mixes/") and not Path(n).name.startswith(".")))
        path = folder / "files" / name
        if damage == "audio":
            path.write_bytes(path.read_bytes()[:-3])
        elif damage == "song":
            atomic_json(path, {"version": 1, "songs": [{"id": "broken"}]})
        else:
            atomic_json(path, {"name": "Fixture", "mixes": [{"id": "test", "name": "Test", "mix": {}}]})
        data = path.read_bytes()
        files[name] = {"bytes": len(data), "sha256": sha256(data).hexdigest()}
    atomic_json(folder / "snapshot.json", snapshot)
    with pytest.raises(StudioError):
        b.verify(key)
    assert not read_json(folder / "snapshot.json").get("restored_at")


@pytest.mark.parametrize("failure", ["space", "write", "cancel"])
async def test_failed_isolated_restore_cleans_scratch_and_never_publishes_success(library, monkeypatch, failure):
    b, mount = library
    key, folder, _ = create(b, mount)
    before, source = contents(mount), contents(b.storage.root)
    original = b.copy_file

    def interrupted(source, target):
        original(source, target)
        if failure == "cancel":
            b.cancel.set()
            b.cancelled()
        raise OSError("Simulated destination failure")

    if failure == "space":
        monkeypatch.setattr(backups.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
    else:
        monkeypatch.setattr(b, "copy_file", interrupted)
    job = b.run("verify", {"snapshot": key})
    assert job["state"] == ("cancelled" if failure == "cancel" else "failed")
    assert contents(mount) == before and contents(b.storage.root) == source
    assert list((mount / b.DIRECTORY).iterdir()) == [folder]


async def test_state_directory_link_is_not_silently_omitted_from_backup(library):
    b, mount = library
    path = b.state_dir / "personal-mixes"
    real = path.rename(b.state_dir / "elsewhere")
    path.symlink_to(real, target_is_directory=True)
    with pytest.raises(StudioError):
        b.create()
    assert b.list() == []


def test_missing_drive_does_not_allow_its_uuid_as_rescue_destination(config, tmp_path, monkeypatch):
    destination = Path("/mnt/fixture-backup")

    def inspect(path):
        return {"target": str(path), "device": 8 if path == destination else 1, "fstype": "ext4",
                "uuid": "recording-uuid" if path == destination else "system", "options": "rw"}

    monkeypatch.setattr(backups.os, "access", lambda *args: True)
    b = Backups(Storage(replace(config, drive_uuid="recording-uuid")), tmp_path / "state", inspector=inspect)
    with pytest.raises(StudioError):
        b.destination(str(destination), binding=False)


@pytest.mark.parametrize("damage", ["recording", "reference", "room", "profile"])
async def test_restored_documents_and_song_assets_need_their_original_identity(library, fake_engine, damage):
    from test_song_reference_store import fixture

    b, mount = library
    studio = Studio(b.storage.config, fake_engine)
    song_with_audio, mapping, _ = fixture(studio)
    studio.songs.reference.store.retain(song_with_audio)
    studio.songs.reference.store.import_map(song_with_audio, mapping)
    studio.songs.save({"songs": [song_with_audio], "revision": studio.songs.read()["revision"]})
    key, folder, snapshot = create(b, mount)
    assert b.verify(key)["coverage"] == FULL
    # Every byte below still matches its snapshot checksum. A successful
    # restore must also prove the audio and documents belong together.
    files = snapshot["files"]
    if damage == "recording":
        key_name = next(name for name in files if name.endswith("/reference.webm"))
        del files[key_name]
    else:
        prefix = {"reference": ".song-references/", "room": ".room-control/", "profile": ".personal-mixes/"}[damage]
        name = next(n for n in files if n.startswith(prefix) and
                    (n.endswith("/reference.webm") if damage == "reference" else not Path(n).name.startswith(".")))
        path = folder / "files" / name
        if damage == "reference":
            path.write_bytes(b"An unrelated recording")
        else:
            atomic_json(path, {"groups": [], "mixes": []})
        data = path.read_bytes()
        files[name] = {"bytes": len(data), "sha256": sha256(data).hexdigest()}
    atomic_json(folder / "snapshot.json", snapshot)
    with pytest.raises(StudioError):
        b.verify(key)
