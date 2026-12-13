"""Opt-in, independently verified snapshots on a separately mounted filesystem."""
import contextlib
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import threading
from uuid import uuid4

from .storage import StudioError, atomic_json, component, read_json, sync_dir, track_filename, utcnow
from .reference_stems import PCM_RECIPE, read_manifest, reproducible_pcm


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

    def status(self):
        return {**self.settings, **self.availability, "job": dict(self.job)}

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
        devices = [self.inspect(self.storage.drive), self.inspect(Path("/"))]
        network = info["fstype"] in ("cifs", "nfs", "nfs4", "smb3")
        if not network and (not info.get("uuid") or any(disk_id(info) == disk_id(d) for d in devices)):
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
        try:
            if not self.settings["path"]:
                raise StudioError(self.error or "Backups are not configured")
            path, _, _ = self.destination()
            self.availability = {"available": True, "message": "Backup storage is available", "free_bytes": shutil.disk_usage(path).free, "checked_at": utcnow()}
        except (OSError, ValueError, KeyError, subprocess.SubprocessError, StudioError) as error:
            self.availability = {"available": False, "message": str(error), "checked_at": utcnow()}
        return self.status()

    def configure(self, path, enabled):
        if type(enabled) is not bool or not isinstance(path, str) or len(path)>1024:
            raise StudioError("Enter a backup mount and choose whether backups are enabled", 400)
        path = path.rstrip("/")
        identity = self.settings.get("identity") if path == self.settings["path"] else None
        if enabled or (path and identity is None):
            # An offline disabled path may be saved now and bound when enabled.
            # Bind an available disabled destination so startup can still check it.
            try:
                _, _, identity = self.destination(path, binding=False)
            except (StudioError, OSError, ValueError, subprocess.SubprocessError):
                if enabled:
                    raise
        self.settings = {"path": path, "enabled": enabled, "identity": identity}
        self.state_dir.mkdir(parents=True, exist_ok=True)
        atomic_json(self.settings_path, self.settings)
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

    def inventory(self):
        files, takes = {}, []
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
        room=self.state_dir/"room-control"
        if room.is_dir() and not room.is_symlink():
            for path in sorted(room.glob("*.json")):
                if path.is_file() and not path.is_symlink(): files[".room-control/"+path.name]=path
        profiles = self.state_dir / "personal-mixes"
        if profiles.is_dir() and not profiles.is_symlink():
            for path in sorted(profiles.glob("*.json")):
                if path.is_file() and not path.is_symlink(): files[".personal-mixes/" + path.name] = path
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

    def create(self):
        files, takes = self.inventory()
        if not files:
            raise StudioError("There are no saved recordings or songs to back up")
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
            manifest = {"id": key, "created_at": utcnow(), "takes": takes, "files": {}}
            fingerprints = {}
            for name, source in files.items():
                info, fingerprints[name] = self.copy_file(source, safe(partial / "files", name))
                manifest["files"][name] = info
            current_files, current_takes = self.inventory()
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
            return {"snapshot": key, "verified_at": manifest["verified_at"], "takes": len(takes), "bytes": total}

    def snapshot(self, mount, key):
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key):
            raise StudioError("Invalid backup snapshot", 400)
        root = safe(mount, self.DIRECTORY + "/" + key)
        value = read_json(safe(root, "snapshot.json"))
        if value.get("id") != key or not value.get("verified_at"):
            raise StudioError("Snapshot is incomplete")
        for name, info in value["files"].items():
            safe(root / "files", name)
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
                    snapshots.append({k: value[k] for k in ("id", "created_at", "verified_at", "takes")})
            return sorted(snapshots, key=lambda s:s["created_at"], reverse=True)

    def verify(self, key):
        with self.mounted() as mount:
            root, value = self.snapshot(mount, key)
            self.job.update(message="Reading back the saved snapshot", total_bytes=sum(i["bytes"] for i in value["files"].values()), copied_bytes=0)
            for name, info in value["files"].items():
                source = safe(root / "files", name)
                if source.stat().st_size != info["bytes"] or self.hash_file(source) != info["sha256"]:
                    raise StudioError(f"Backup verification failed for {name}")
                self.job["copied_bytes"] += info["bytes"]
            value["verified_at"] = utcnow()
            atomic_json(root / "snapshot.json", value)
            return {"snapshot": key, "verified_at": value["verified_at"]}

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
        try:
            if not self.settings["enabled"]:
                raise StudioError("Enable backups in Setup first")
            self.state_dir.mkdir(parents=True, exist_ok=True)
            atomic_json(self.job_path, self.job)
            if action == "create":
                result = self.create()
            elif action == "verify":
                result = self.verify(payload.get("snapshot"))
            elif action == "restore":
                result = self.restore(payload.get("snapshot"), payload.get("session"), payload.get("take"), payload.get("destination"))
            else:
                raise StudioError("Unknown backup action", 400)
            self.job = {"state": "complete", "action": action, "message": "Completed and verified", "result": result, "at": utcnow()}
        except Exception as error:
            self.job = {"state": "cancelled" if isinstance(error, InterruptedError) else "failed", "action":action, "message":str(error), "at":utcnow()}
        finally:
            atomic_json(self.job_path, self.job)
        return self.job
