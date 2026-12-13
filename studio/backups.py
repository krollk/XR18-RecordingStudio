"""Opt-in, independently verified snapshots on a separately mounted filesystem."""
from dataclasses import replace
import contextlib
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import threading
from uuid import uuid4

from .edits import Document, digest
from .storage import Storage, StudioError, atomic_json, component, read_json, sync_dir, track_filename, utcnow
from .reference_stems import PCM_RECIPE, read_manifest, reproducible_pcm


NETWORK_FS = ("cifs", "nfs", "nfs4", "smb3")


def mount_info(path):
    try:
        result = subprocess.run(["findmnt", "--json", "--target", str(path), "--output", "TARGET,SOURCE,FSTYPE,UUID,OPTIONS"],
                                capture_output=True, text=True, timeout=5, check=True)
    except subprocess.SubprocessError as error:
        raise StudioError("Backup storage is missing or not responding. Check the drive or NAS mount") from error
    mount = json.loads(result.stdout)["filesystems"][0]
    mount["device"] = os.stat(path).st_dev
    return mount


def physical_device(device):
    path = Path(f"/sys/dev/block/{os.major(device)}:{os.minor(device)}").resolve()
    return str(path.parent if (path / "partition").exists() else path)


def disk_id(info):
    source = info.get("source", "").split("[")[0]
    if source.startswith("/dev/"):
        try:
            return physical_device(os.stat(source).st_rdev)
        except FileNotFoundError:
            pass
    return physical_device(info["device"])


def relative(value):
    if not isinstance(value, str) or "\\" in value:
        raise StudioError("Invalid backup file path")
    path = PurePosixPath(value)
    if path.is_absolute() or not path.parts or any(p in (".", "..") for p in path.parts):
        raise StudioError("Invalid backup file path")
    return path


def safe(root, name):
    path = root
    for part in relative(name).parts:
        path /= part
        if path.is_symlink():
            raise StudioError("Backup folders must not contain symbolic links")
    return path


class Backups:
    DIRECTORY = "xr18-studio-backups"

    def __init__(self, storage, state_dir, inspector=mount_info):
        self.storage, self.state_dir, self.inspect = storage, state_dir, inspector
        self.settings_path = state_dir / "backup-settings.json"
        self.job_path = state_dir / "backup-job.json"
        self.settings = {"enabled": False, "path": "", "identity": None}
        self.error = None
        try:
            if self.settings_path.exists():
                self.settings.update(read_json(self.settings_path))
        except (OSError, ValueError, TypeError) as error:
            self.settings["enabled"] = False
            self.error = f"Cannot read backup settings: {error}"
        self.availability = {"available": False, "message": self.error or "Backups are not configured", "checked_at": None}
        self.job = {"state": "idle"}
        if self.job_path.exists():
            try:
                self.job = read_json(self.job_path)
                if self.job.get("state") == "running":
                    self.job = {"state": "interrupted", "message": "The previous operation was interrupted. Unfinished snapshots are not verified backups."}
            except (OSError, ValueError):
                pass
        self.cancel = threading.Event()

    @property
    def revision(self):
        return digest(self.settings)

    def job_destination(self):
        # Include the mount path and identity, but not the enabled toggle.
        return digest([self.settings["path"], self.settings.get("identity")])

    def status(self):
        job = dict(self.job)
        bound = job.pop("destination_key", None)
        if job.get("state") != "running" and (bound or job.get("state") == "complete"):
            if bound != self.job_destination():
                job = {"state": "idle"}
        identity = self.settings.get("identity")
        # A network mount source can include credentials. Keep it on the Pi.
        fs = identity.get("fstype") if isinstance(identity, dict) else None
        public = {"fstype": fs} if isinstance(fs, str) else None
        return {"enabled": self.settings["enabled"], "path": self.settings["path"],
                "identity": public, "revision": self.revision, **self.availability, "job": job}

    def destinations(self):
        # List the kernel mount table, never walk user folders or mount disks.
        # Recheck each candidate with exactly the same policy as the writer.
        revision = self.revision
        try:
            mounts = subprocess.run(["findmnt", "--json", "--list", "--output", "TARGET,FSTYPE"],
                                    check=True, capture_output=True, text=True, timeout=3)
            rows = json.loads(mounts.stdout)["filesystems"]
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            raise StudioError("Could not list mounted drives. Refresh and try again.") from exc
        choices = {}
        for row in rows:
            target, fs = row.get("target"), row.get("fstype")
            if not target or not fs or fs == "autofs":
                continue
            path = Path(target)
            if not (path.is_relative_to("/mnt") or path.is_relative_to("/media")) or target in choices:
                continue
            item = {"path": target, "name": path.name, "filesystem": fs, "token": "",
                    "kind": "network" if fs in NETWORK_FS else "drive", "saved": False,
                    "eligible": False, "reason": "", "total_bytes": None, "free_bytes": None}
            choices[target] = item
            try:
                _, device, identity = self.destination(target, binding=False)
                if identity["fstype"] != fs:
                    raise StudioError("Storage changed. Refresh the drive list.")
                space = shutil.disk_usage(path)
                item.update(eligible=True, total_bytes=space.total, free_bytes=space.free,
                            token=digest([target, device, identity]),
                            saved=target == self.settings["path"] and identity == self.settings.get("identity"))
            except StudioError as exc:
                item["reason"] = str(exc)
            except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError):
                item["reason"] = "Storage is unavailable. Check the connection."
        if revision != self.revision:
            raise StudioError("Backup settings changed. Refresh the drive list.")
        return {"revision": revision, "destinations": sorted(choices.values(), key=lambda item: (
            not item["saved"], not item["eligible"], item["path"]))}

    def destination(self, path=None, binding=True):
        path = Path(path or self.settings["path"])
        if not path.is_absolute() or path == Path("/") or not any(path.is_relative_to(p) for p in (Path("/mnt"), Path("/media"))):
            raise StudioError("Choose an existing drive or NAS mount under /mnt or /media")
        if path.resolve() != path or path.is_symlink():
            raise StudioError("Use the actual mount path, without symbolic links")
        info = self.inspect(path)
        if Path(info["target"]) != path or "rw" not in info["options"].split(","):
            raise StudioError("Backup destination is missing, unmounted or read-only")
        # Reject both partitions of the same physical disk, including the Pi SD.
        network = info["fstype"] in NETWORK_FS
        if not network:
            devices = [self.inspect(Path("/"))]
            if self.storage.drive.exists():
                devices.append(self.inspect(self.storage.drive))
            # A displaced recording stick can be mounted under another name.
            recording = self.storage.config.drive_uuid
            if (not info.get("uuid") or info["uuid"] == recording
                    or any(disk_id(info) == disk_id(d) for d in devices)):
                raise StudioError("Use a separate backup drive or NAS, not the recording drive or Pi system card")
        identity = {"source": info["source"] if network else info["uuid"], "fstype": info["fstype"]}
        if binding and self.settings.get("identity") != identity:
            raise StudioError("The mounted storage is not the configured backup destination. Save the destination again to use it")
        if not os.access(path, os.W_OK | os.X_OK):
            raise StudioError("The recorder cannot write to this mount. Give xr18-studio write access")
        return path, info["device"], identity

    @contextlib.contextmanager
    def mounted(self):
        path, device, _ = self.destination()
        # Anchor all writes to an open mount directory. A detach cannot redirect
        # subsequent writes into the empty mountpoint on the Pi system card.
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            if os.fstat(fd).st_dev != device:
                raise StudioError("Backup storage changed while opening it")
            root = Path(f"/proc/self/fd/{fd}")
            yield root
        finally:
            os.close(fd)

    def refresh(self):
        settings = self.settings
        try:
            if not settings["path"]:
                raise StudioError(self.error or "Backups are not configured")
            path, _, _ = self.destination()
            space = shutil.disk_usage(path)
            availability = {"available": True, "message": "Backup storage is available",
                            "free_bytes": space.free, "total_bytes": getattr(space, "total", None),
                            "checked_at": utcnow()}
        except (OSError, ValueError, KeyError, subprocess.SubprocessError, StudioError) as error:
            availability = {"available": False, "message": str(error), "checked_at": utcnow()}
        if settings is self.settings:
            self.availability = availability
        return self.status()

    def configure(self, path, enabled, *, token=None, revision=None):
        if type(enabled) is not bool or not isinstance(path, str) or len(path)>1024:
            raise StudioError("Enter a backup mount and choose whether backups are enabled", 400)
        path = path.rstrip("/")
        if revision is not None and revision != self.revision:
            raise StudioError("Backup settings changed on another device. Refresh and try again.")
        identity = self.settings.get("identity") if path == self.settings["path"] else None
        if token is not None:
            if not path or revision is None:
                raise StudioError("Choose a backup drive from the current list.")
            actual, device, identity = self.destination(path, binding=False)
            if path != str(actual) or token != digest([path, device, identity]):
                raise StudioError("Storage changed. Refresh and choose the drive again.")
        elif revision is not None:
            # A toggle must never bind a replacement volume at the old path.
            if path != self.settings["path"] or (enabled and not identity):
                raise StudioError("Choose a backup drive first.")
            if enabled:
                self.destination(path)
        elif enabled or (path and identity is None):
            # Older clients can still save an offline disabled path.
            try:
                _, _, identity = self.destination(path, binding=False)
            except (StudioError, OSError, ValueError, subprocess.SubprocessError):
                if enabled:
                    raise
        settings = {"path": path, "enabled": enabled, "identity": identity}
        self.state_dir.mkdir(parents=True, exist_ok=True)
        atomic_json(self.settings_path, settings)
        self.availability = {"available": False, "message": "Checking backup storage", "checked_at": None}
        self.settings = settings
        return self.refresh()

    def cancelled(self):
        if self.cancel.is_set():
            raise InterruptedError("Operation cancelled. Incomplete snapshots are not verified backups")

    def hash_file(self, path):
        digest = hashlib.sha256()
        with path.open("rb") as source:
            while chunk := source.read(1024*1024):
                self.cancelled()
                digest.update(chunk)
        return digest.hexdigest()

    def copy_file(self, source, target):
        self.cancelled()
        before = source.stat()
        target.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        with source.open("rb") as reader, target.open("xb") as writer:
            while chunk := reader.read(1024*1024):
                self.cancelled()
                writer.write(chunk)
                digest.update(chunk)
                self.job["copied_bytes"] = self.job.get("copied_bytes", 0) + len(chunk)
            writer.flush()
            os.fsync(writer.fileno())
        after = source.stat()
        if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
            raise StudioError("A source file changed during backup; retry when other file transfers have finished")
        if self.hash_file(target) != digest.hexdigest():
            raise StudioError("Backup verification failed: copied data does not match the source")
        return {"sha256": digest.hexdigest(), "bytes": before.st_size}, (before.st_ino, before.st_size, before.st_mtime_ns)

    def state_files(self):
        # Allow only document folders. Pairing secrets and operational state
        # are siblings of these directories, never inputs to a rescue.
        files = {}
        for directory in ("personal-mixes", "room-control"):
            root = safe(self.state_dir, directory)
            if not root.exists():
                continue
            for path in sorted(root.iterdir()):
                if path.suffix != ".json":
                    continue
                if path.is_symlink() or not path.is_file():
                    raise StudioError("Invalid Room or profile document in the backup source")
                files[f".{directory}/{path.name}"] = path
        return files

    def inventory(self, *, state_only=False):
        files, takes = self.state_files(), []
        if state_only:
            return files, takes
        self.storage.check()
        for session in self.storage.sessions():
            for item in self.storage.takes(session):
                if item.get("status") == "uncertain":
                    raise StudioError(f"Resolve the uncertain recording {session} / {item['take']} before backup")
                if item.get("status") != "complete":
                    continue
                manifest = self.storage.manifest(session, item["take"])
                directory = self.storage.generation(session, item["take"], manifest)
                names = [track_filename(c) for c in manifest["channels"]]
                names += [n for n in ("annotations.json", ".annotations.history.json", "mix.json", ".mix.history.json") if (directory / n).exists()]
                paths = [self.storage.take_path(session, item["take"]) / "take.json", *(directory / n for n in names)]
                takes.append(manifest)
                for path in paths:
                    files[path.relative_to(self.storage.root).as_posix()] = self.storage.safe(path)
        for name in (".playlists.json", "..playlists.history.json", ".shows.json", "..shows.history.json", ".songs.json", "..songs.history.json"):
            path = self.storage.safe(self.storage.root / name)
            if path.exists():
                files[name] = path
        references=self.storage.safe(self.storage.root/'.song-references')
        if references.is_dir():
            paths = [*references.glob('*/*'), *references.glob('*/workspaces/*/*/map-*.json')]
            for path in sorted(paths):
                if path.is_file() and not path.is_symlink() and (path.name in ('reference.webm','manifest.json') or path.name.startswith('map-')):
                    files[path.relative_to(self.storage.root).as_posix()]=self.storage.safe(path)
        versions = self.storage.safe(self.storage.root / '.song-versions')
        # Only committed generations belong in backups. Work-in-progress, cloud
        # staging and playback-rate derivatives are deliberately excluded.
        for manifest_path in references.glob('*/stems/*/manifest.json'):
            if not re.fullmatch('[a-f0-9]{64}', manifest_path.parent.name):
                continue
            root = manifest_path.parent
            try:
                manifest = read_manifest(self.storage, root, {
                    'audio_sha256': root.parent.parent.name, 'generation': root.name,
                })
                optional = ([{'name': PCM_RECIPE}] if reproducible_pcm(self.storage, root, manifest)
                            else manifest['chunks'])
            except (OSError, ValueError, KeyError, TypeError, OverflowError) as error:
                raise StudioError('A retained stem generation is incomplete or damaged.', 422) from error
            for entry in [*manifest['files'].values(), *optional, {'name': 'manifest.json'}]:
                name = entry['name']
                if Path(name).name != name:
                    raise StudioError('Invalid stem asset in backup.', 422)
                path = self.storage.safe(manifest_path.parent / name)
                if not path.is_file():
                    raise StudioError('A retained stem generation is incomplete.', 422)
                files[path.relative_to(self.storage.root).as_posix()] = path
        for pattern in ('entries/*/*.json', 'references/*.json', 'legacy-journals/*.json'):
            for path in sorted(versions.glob(pattern)):
                if path.is_file() and not path.is_symlink():
                    files[path.relative_to(self.storage.root).as_posix()] = self.storage.safe(path)
        return files, takes

    def create(self, *, state_only=False):
        files, takes = self.inventory(state_only=state_only)
        if not files:
            raise StudioError("No saved documents or recordings in the selected backup scope")
        with self.mounted() as mount:
            root = safe(mount, self.DIRECTORY)
            root.mkdir(exist_ok=True)
            total = sum(p.stat().st_size for p in files.values())
            if shutil.disk_usage(mount).free < total + max(self.storage.config.reserve_bytes, 64*1024*1024):
                raise StudioError("Not enough space for a complete backup and safety reserve")
            key = uuid4().hex
            partial = safe(root, ".partial-" + key)
            partial.mkdir()
            self.job.update(total_bytes=total, copied_bytes=0, message="Copying and reading back every file")
            scope = "state-only" if state_only else "full"
            manifest = {"id": key, "created_at": utcnow(), "takes": takes, "files": {}, "scope": scope}
            fingerprints = {}
            for name, source in files.items():
                info, fingerprints[name] = self.copy_file(source, safe(partial / "files", name))
                manifest["files"][name] = info
            manifest["coverage"] = self._coverage({name: partial / "files" / name for name in files}, takes)
            current_files, current_takes = self.inventory(state_only=state_only)
            if set(current_files) != set(files) or current_takes != takes:
                raise StudioError("The library changed during backup. Retry when file transfers have finished")
            for name, source in files.items():
                stat = source.stat()
                if (stat.st_ino, stat.st_size, stat.st_mtime_ns) != fingerprints[name]:
                    raise StudioError("The library changed during backup")
            self.cancelled()
            manifest["verified_at"] = utcnow()
            atomic_json(partial / "snapshot.json", manifest)
            for folder, _, _ in os.walk(partial, topdown=False):
                sync_dir(Path(folder))
            os.rename(partial, root / key)
            sync_dir(root)
            return {"snapshot": key, "verified_at": manifest["verified_at"], "takes": len(takes),
                    "bytes": total, "scope": scope, "coverage": manifest["coverage"]}

    def snapshot(self, mount, key):
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key):
            raise StudioError("Invalid backup snapshot", 400)
        root = safe(mount, self.DIRECTORY + "/" + key)
        value = read_json(safe(root, "snapshot.json"))
        if (value.get("id") != key or not value.get("verified_at") or not value.get("files")
                or value.get("scope", "full") not in ("full", "state-only")):
            raise StudioError("Snapshot is incomplete")
        directory = safe(root, "files")
        for name, info in value["files"].items():
            safe(directory, name)
            if not re.fullmatch(r"[a-f0-9]{64}", info["sha256"]) or type(info["bytes"]) is not int or info["bytes"]<0:
                raise StudioError("Invalid backup manifest")
        return root, value

    def list(self):
        with self.mounted() as mount:
            root = safe(mount, self.DIRECTORY)
            if not root.exists():
                return []
            snapshots = []
            for directory in root.iterdir():
                if re.fullmatch(r"[0-9a-f]{32}", directory.name):
                    _, value = self.snapshot(mount, directory.name)
                    fields = ("id", "created_at", "verified_at", "takes", "scope", "coverage", "restored_at")
                    snapshots.append({k: value[k] for k in fields if k in value})
            return sorted(snapshots, key=lambda s:s["created_at"], reverse=True)

    def _coverage(self, files, takes, *, restored=None):
        """Count active documents from copied data, including journal edits."""
        from .personal_mix import text, validate_mix
        from .room_math import validate_controls
        from .songs import check_record

        counts = {"takes": len(takes), "songs": 0, "profiles": 0, "room_documents": 0}
        for name, path in files.items():
            if not name.startswith((".room-control/", ".personal-mixes/")):
                continue
            self.cancelled()
            if path.name.startswith("."):
                mirror = path.with_name(path.name[1:].removesuffix(".history.json") + ".json")
                if not path.name.endswith(".history.json") or not mirror.is_file():
                    raise StudioError("A saved profile or Room document is missing")
                continue
            value = Document(path, {}).read()["value"]
            if name.startswith(".room-control/"):
                if not isinstance(value, dict):
                    raise StudioError("Invalid saved Room document")
                # Older Room snapshots can contain just group layouts.
                if restored and re.fullmatch("[0-9a-f]{24}-(main|[1-6])", path.stem):
                    validate_controls(value)
                counts["room_documents"] += 1
            elif not value.get("deleted"):
                if not re.fullmatch("[a-f0-9]{32}", path.stem) or not isinstance(value["mixes"], list):
                    raise StudioError("Invalid saved profile")
                if restored:
                    text(value.get("name"))
                    for entry in value["mixes"]:
                        text(entry.get("name"), 40)
                        if not re.fullmatch("[a-zA-Z0-9_-]{1,64}", entry["id"]):
                            raise StudioError("Invalid saved personal mix")
                        validate_mix(entry["mix"])
                counts["profiles"] += 1

        mirror = files.get(".songs.json")
        empty = {"version": 1, "songs": []}
        if mirror is None and "..songs.history.json" in files:
            # The first save may have committed only the journal. Require its
            # recorded mirror baseline to match a new library before reopening.
            journal = files["..songs.history.json"]
            if read_json(journal).get("base_hash") != digest(empty):
                raise StudioError("The song library mirror is missing")
            mirror = journal.with_name(".songs.json")
        if mirror is not None:
            doc = Document(mirror, empty)
            songs = doc.read()["value"]["songs"]
            counts["songs"] = len(songs)
            if restored:
                for song in songs:
                    self.cancelled()
                    check_record(song)
                    self._check_reference(files, restored, song)
                self._check_versions(files, doc.version_index())

        if restored:
            selectors = set()
            for take in takes:
                self.cancelled()
                session, name = take["session"], take["take"]
                selector = f"{session}/{name}/take.json"
                if selector in selectors or restored.manifest(session, name) != take:
                    raise StudioError("Backup and restored take metadata disagree")
                selectors.add(selector)
                folder = restored.take_path(session, name)
                restored._validate_manifest(folder, take)
                restored._verify_audio(folder, take)
            if selectors != {name for name in files if name.endswith("/take.json")}:
                raise StudioError("A restored take was missing from the backup index")
        return counts

    @staticmethod
    def _check_reference(files, restored, song):
        from .reference_stems import load as load_stems
        from .song_reference_store import ReferenceStore

        source = (song.get("audio_quality") or {}).get("source_manifest") or {}
        if not source.get("audio_sha256") and not song.get("_reference_stems"):
            return
        store = ReferenceStore(restored, restored.drive / "state")
        folder, _ = store.asset(song)
        if f".song-references/{folder.name}/reference.webm" not in files:
            raise StudioError("A saved song needs an unavailable reference recording")
        mapping = store.map_path(song)
        if mapping.exists():
            store.validate_map(song, read_json(mapping))
        if song.get("_reference_stems"):
            load_stems(store, song)

    def _check_versions(self, files, index):
        # The song journal points to per-song chains and content-addressed
        # timing files. Reading the current song list alone misses broken undo.
        for song_id, key in index.get("heads", {}).items():
            seen = set()
            while key:
                self.cancelled()
                name = f".song-versions/entries/{digest(song_id)}/{key}.json"
                if key in seen or name not in files:
                    raise StudioError("A song checkpoint is missing or circular")
                seen.add(key)
                entry = read_json(files[name])
                if entry["id"] != key or entry["song"]["id"] != song_id:
                    raise StudioError("A song checkpoint has the wrong identity")
                for blob in (entry.get("reference") or {}).values():
                    sidecar = files.get(f".song-versions/references/{blob}.json")
                    if not sidecar or digest(read_json(sidecar)) != blob:
                        raise StudioError("A song checkpoint has missing or damaged timing data")
                key = entry["previous"]

    def verify(self, key):
        with self.mounted() as mount:
            root, value = self.snapshot(mount, key)
            scope = value.get("scope", "full")
            total = sum(i["bytes"] for i in value["files"].values())
            if shutil.disk_usage(mount).free < total + max(self.storage.config.reserve_bytes, 64*1024*1024):
                raise StudioError("Not enough space on the backup drive for a temporary restore and reserve")
            self.job.update(message="Testing restore on the backup drive", total_bytes=total, copied_bytes=0)
            # Never write into the live library, load pairings or start Studio.
            with TemporaryDirectory(prefix=".restore-", dir=root.parent) as scratch:
                sandbox = Path(scratch)
                restored = Storage(replace(self.storage.config, drive=sandbox, require_mount=False))
                copies = {}
                for name, expected in value["files"].items():
                    source = safe(root, "files/" + name)
                    if name.startswith((".personal-mixes/", ".room-control/")):
                        target = safe(sandbox / "state", name[1:])
                    else:
                        if scope == "state-only":
                            raise StudioError("Unexpected recording data in state-only backup")
                        target = safe(restored.root, name)
                    if not source.is_file() or source.stat().st_size != expected["bytes"]:
                        raise StudioError("Backup verification failed for a missing or changed file")
                    info, _ = self.copy_file(source, target)
                    if info != expected:
                        raise StudioError("Backup verification failed for a changed file")
                    if name.endswith("/reference.webm") and info["sha256"] != target.parent.name:
                        raise StudioError("Backup song reference does not match its original fingerprint")
                    copies[name] = target
                try:
                    coverage = self._coverage(copies, value["takes"], restored=restored)
                except (KeyError, TypeError, AttributeError, IndexError, ValueError) as error:
                    raise StudioError("Restored backup documents are incomplete or unreadable") from error
                if "coverage" in value and coverage != value["coverage"]:
                    raise StudioError("Restored data does not match the saved backup counts")
            self.cancelled()
            if read_json(safe(root, "snapshot.json")) != value:
                raise StudioError("Backup changed during the restore test")
            now = utcnow()
            result = {"scope": scope, "coverage": coverage, "verified_at": now, "restored_at": now}
            atomic_json(root / "snapshot.json", {**value, **result})
            return {"snapshot": key, **result}

    def restore(self, key, session, take, destination):
        component(destination)
        with self.mounted() as mount:
            root, snapshot = self.snapshot(mount, key)
            original = next((t for t in snapshot["takes"] if t["session"] == session and t["take"] == take), None)
            if not original:
                raise StudioError("Recording not found in this backup", 404)
            prefix = f"{component(session)}/{component(take)}/{original['generation']}/"
            from .storage import generation_name
            generation_name(original["generation"])
            names = [track_filename(c) for c in original["channels"]]
            names += [n for n in ("annotations.json", ".annotations.history.json", "mix.json", ".mix.history.json") if prefix+n in snapshot["files"]]
            self.storage.check(self.storage.config.reserve_bytes + sum(snapshot["files"][prefix+n]["bytes"] for n in names))
            for name in names:
                source = safe(root / "files", prefix+name)
                info = snapshot["files"][prefix+name]
                if source.stat().st_size != info["bytes"] or self.hash_file(source) != info["sha256"]:
                    raise StudioError("Backup is damaged; no recording has been restored")
            attempt = self.storage.begin({"mode":"new", "session":destination, "channels":original["channels"], "sample_rate":original["sample_rate"]})
            directory = self.storage.generation(destination, attempt["take"], attempt)
            mapping = {track_filename(old):track_filename(new) for old,new in zip(original["channels"],attempt["channels"])}
            try:
                for name in names:
                    info, _ = self.copy_file(safe(root / "files", prefix+name), self.storage.safe(directory / mapping.get(name,name)))
                    if info != snapshot["files"][prefix+name]:
                        raise StudioError("Backup changed during restore")
                self.cancelled()
                self.storage.commit(attempt, original["frames"])
                return {"session": destination, "take": attempt["take"], "restored": True}
            except Exception as error:
                self.storage.fail(attempt, error)
                raise

    def run(self, action, payload):
        destination_key = self.job_destination()
        self.job["destination_key"] = destination_key
        try:
            if not self.settings["enabled"]:
                raise StudioError("Enable backups in Setup first")
            self.state_dir.mkdir(parents=True, exist_ok=True)
            atomic_json(self.job_path, self.job)
            if action == "create":
                result = self.create()
            elif action == "create-state":
                result = self.create(state_only=True)
            elif action == "verify":
                result = self.verify(payload.get("snapshot"))
            elif action == "restore":
                result = self.restore(payload.get("snapshot"), payload.get("session"), payload.get("take"), payload.get("destination"))
            else:
                raise StudioError("Unknown backup action", 400)
            message = {"create": "Backup copied and read back. Test restore to check recovery.",
                       "create-state": "Profiles and Room settings copied. Recordings and songs are excluded.",
                       "verify": "Temporary restore verified on the backup drive.",
                       "restore": "Restored a verified recording copy."}
            self.job = {"state": "complete", "action": action, "message": message[action], "result": result, "at": utcnow()}
        except Exception as error:
            self.job = {"state": "cancelled" if isinstance(error, InterruptedError) else "failed", "action":action, "message":str(error), "at":utcnow()}
        finally:
            self.job["destination_key"] = destination_key
            atomic_json(self.job_path, self.job)
        return self.job
