"""Take storage: one durable manifest selects the committed audio generation."""
import contextlib
import json
import os
from pathlib import Path
import re
import shutil
import ctypes
import errno
import unicodedata
import hashlib
from datetime import datetime, timezone
from uuid import uuid4


class StudioError(Exception):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def sync_dir(path):
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def atomic_json(path, value, *, compact=False):
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with tmp.open("x", encoding="utf-8") as f:
            if compact:
                # Materialize one bounded metadata document using the fast
                # encoder, avoiding per-token writes and indentation work.
                f.write(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")))
            else:
                json.dump(value, f, ensure_ascii=False, allow_nan=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        sync_dir(path.parent)
    finally:
        tmp.unlink(missing_ok=True)


def read_json(path):
    with Path(path).open(encoding="utf-8") as f:
        return json.load(f)


def component(name):
    if not isinstance(name, str) or not re.fullmatch(r"[\w .()-]{1,80}", name, re.UNICODE):
        raise StudioError("Use 1–80 letters, numbers, spaces, dots, brackets, or hyphens", 400)
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    if name.strip() != name or name.startswith(".") or name.endswith(".") or name.split(".")[0].upper() in reserved:
        raise StudioError("Invalid folder name", 400)
    return name


def generation_name(name):
    if not isinstance(name, str) or not re.fullmatch(r"gen-[0-9a-f]{32}", name):
        raise StudioError("Invalid audio generation", 400)
    return name


def new_track_filename(channel):
    name = unicodedata.normalize("NFKD", channel["name"]).encode("ascii", "ignore").decode().lower()
    slug = re.sub(r"[^a-z0-9]+", "_", name).strip("_") or "input"
    return f"input{channel['input']}-{slug}.wav"


def track_filename(channel):
    """Old manifests have no filename; their audio stays readable in place."""
    number = channel["input"]
    name = channel.get("filename", f"ch-{number:02d}.wav")
    if not isinstance(name, str) or not re.fullmatch(rf"(?:ch-{number:02d}|input{number}-[a-z0-9_]+)\.wav", name):
        raise StudioError("Invalid track filename", 400)
    return name


def rename_exclusive(source, target):
    # Linux renameat2 provides an atomic no-replace move, including against SMB
    # clients creating a destination between our check and rename.
    if os.name == "posix":
        libc = ctypes.CDLL(None, use_errno=True)
        rename = libc.renameat2
        rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        rename.restype = ctypes.c_int
        if rename(-100, os.fsencode(source), -100, os.fsencode(target), 1):
            code = ctypes.get_errno()
            if code == errno.EEXIST:
                raise StudioError("That folder name already exists")
            raise OSError(code, os.strerror(code))
    else:
        os.rename(source, target)  # Windows refuses an existing destination.


class Storage:
    def __init__(self, config):
        self.config = config
        # Do not mkdir here: a missing drive must never become a fallback folder.
        self.drive = config.drive.absolute()
        self.root = self.drive / "recordings"
        self.identity = None
        self.pins = {}
        self.pending_cleanup = set()

    def pin(self, directory):
        self.pins[directory] = self.pins.get(directory, 0) + 1

    def unpin(self, directory):
        self.pins[directory] -= 1
        if self.pins[directory] == 0:
            del self.pins[directory]
            if directory in self.pending_cleanup:
                self.pending_cleanup.remove(directory)
                self.cleanup(directory)

    def cleanup(self, directory):
        if self.pins.get(directory):
            self.pending_cleanup.add(directory)
            return
        with contextlib.suppress(OSError, StudioError):
            self.check()
            self.safe(directory)
            shutil.rmtree(directory)
            sync_dir(directory.parent)

    def check(self, required=0):
        if self.drive.is_symlink() or not self.drive.is_dir():
            raise StudioError("Recording drive is absent")
        if self.config.require_mount:
            if not os.path.ismount(self.drive):
                raise StudioError("Recording drive is not mounted")
            uuid = self.config.drive_uuid
            if not uuid or uuid.startswith("REPLACE") or not re.fullmatch(r"[A-Za-z0-9-]+", uuid):
                raise StudioError("Configure the recording drive UUID")
            device = Path("/dev/disk/by-uuid") / uuid
            try:
                if self.drive.stat().st_dev != device.stat().st_rdev:
                    raise StudioError("The mounted drive does not match the configured UUID")
            except FileNotFoundError:
                raise StudioError("Configured recording drive UUID is absent") from None
        info = self.drive.stat()
        identity = (info.st_dev, info.st_ino)
        if self.identity is not None and self.identity != identity:
            raise StudioError("Recording drive changed; restart the service")
        self.identity = identity
        if not os.access(self.drive, os.W_OK):
            raise StudioError("Recording drive is not writable")
        if hasattr(os, "statvfs") and os.statvfs(self.drive).f_flag & os.ST_RDONLY:
            raise StudioError("Recording drive is read-only")
        self.safe(self.root)
        free = shutil.disk_usage(self.drive).free
        if free < required:
            raise StudioError("Insufficient free space for the recording and reserve")
        return free

    def safe(self, path):
        path = Path(path)
        try:
            relative = path.relative_to(self.drive)
        except ValueError:
            raise StudioError("Path is outside the recording drive", 400) from None
        current = self.drive
        for part in relative.parts:
            current = current / part
            if current.is_symlink():
                raise StudioError("Symlinks are not permitted in recording paths", 400)
        return path

    def take_path(self, session, take):
        component(session)
        component(take)
        return self.safe(self.root / session / take)

    def manifest(self, session, take):
        self.check()
        path = self.safe(self.take_path(session, take) / "take.json")
        try:
            return {**read_json(path), "session": session, "take": take}
        except FileNotFoundError:
            raise StudioError("No saved audio in this take", 404) from None

    def generation(self, session, take, manifest=None):
        manifest = manifest or self.manifest(session, take)
        return self.safe(self.take_path(session, take) / generation_name(manifest["generation"]))

    def sessions(self):
        self.check()
        if not self.root.exists():
            return []
        return sorted(p.name for p in self.root.iterdir() if p.is_dir() and not p.is_symlink() and not p.name.startswith("."))

    def takes(self, session):
        self.check()
        folder = self.safe(self.root / component(session))
        result = []
        if folder.exists():
            for path in sorted(folder.iterdir()):
                if path.name.startswith("."):
                    continue
                self.safe(path)
                if not path.is_dir():
                    continue
                item = {"take": path.name, "status": "incomplete", "attempts": []}
                if (path / "take.json").exists():
                    item.update(read_json(self.safe(path / "take.json")))
                item.update(session=session, take=path.name)
                for attempt in path.glob("gen-*/attempt.json"):
                    self.safe(attempt)
                    attempt_data = read_json(attempt)
                    if attempt_data.get("status") != "complete":
                        item["attempts"].append({**attempt_data, "session": session, "take": path.name})
                result.append(item)
        return result

    def next_take(self, session):
        self.check()
        folder = self.safe(self.root / component(session))
        numbers = [int(p.name[5:]) for p in folder.glob("take-*") if re.fullmatch(r"take-\d{4,}", p.name)] if folder.exists() else []
        sequence = self.safe(folder / ".take-sequence.json")
        last = read_json(sequence)["last"] if sequence.exists() else 0
        return f"take-{max([last, *numbers]) + 1:04d}"

    def rename(self, session, name, take=None):
        self.check()
        component(name)
        source = self.take_path(session, take) if take is not None else self.safe(self.root / component(session))
        if not source.is_dir():
            raise StudioError("Folder no longer exists", 404)
        target = self.safe(source.with_name(name))
        if source == target:
            return {"session": session, "take": take} if take is not None else {"session": session}
        if any(p.name.casefold() == name.casefold() for p in source.parent.iterdir()):
            raise StudioError("That folder name already exists (names ignore letter case)")
        if any(p.is_relative_to(source) for p in tuple(self.pins)):
            raise StudioError("Wait for downloads from this folder to finish before renaming")
        if take is not None:
            # Preserve the high-water mark before a numbered folder is renamed.
            last = int(self.next_take(session)[5:]) - 1
            atomic_json(source.parent / ".take-sequence.json", {"last": last})
        rename_exclusive(source, target)
        sync_dir(target.parent)
        return {"session": session, "take": name} if take is not None else {"session": name}

    def deletion_summary(self, session, take=None):
        self.check()
        source = self.take_path(session, take) if take is not None else self.safe(self.root / component(session))
        if not source.is_dir():
            raise StudioError("Folder no longer exists", 404)
        if any(p.is_relative_to(source) for p in tuple(self.pins)):
            raise StudioError("Wait for downloads from this folder to finish before deleting")
        digest = hashlib.sha256()
        files, size = 0, 0
        device = source.stat().st_dev
        for folder, directories, names in os.walk(source, followlinks=False):
            directories.sort()
            for path in [Path(folder), *(Path(folder) / n for n in sorted(directories + names))]:
                self.safe(path)
                info = path.stat()
                if info.st_dev != device:
                    raise StudioError("Cannot delete a folder containing another mounted drive")
                digest.update(json.dumps([str(path.relative_to(source)), info.st_dev, info.st_ino,
                                          info.st_mode, info.st_size, info.st_mtime_ns]).encode())
            for name in names:
                files += 1
                size += (Path(folder) / name).stat().st_size
        takes = 1 if take is not None else sum(p.is_dir() and not p.name.startswith(".") for p in source.iterdir())
        return {"session": session, "take": take, "takes": takes, "files": files,
                "bytes": size, "fingerprint": digest.hexdigest()}

    def delete(self, session, take, fingerprint):
        summary = self.deletion_summary(session, take)
        if summary["fingerprint"] != fingerprint:
            raise StudioError("This folder changed. Cancel and confirm deletion again")
        source = self.take_path(session, take) if take is not None else self.safe(self.root / session)
        if take is not None:
            last = int(self.next_take(session)[5:]) - 1
            atomic_json(source.parent / ".take-sequence.json", {"last": last})
        deletion_id = uuid4().hex
        hidden = self.safe(source.with_name(".deleting-" + deletion_id))
        # Keep the durable intent outside the folder: partial unlinking must not
        # remove the marker needed to finish cleanup after a power loss.
        marker = self.safe(hidden.with_suffix(".json"))
        atomic_json(marker, {"id": deletion_id, "confirmed_at": utcnow(), "session": session, "take": take})
        try:
            rename_exclusive(source, hidden)
        except Exception:
            marker.unlink(missing_ok=True)
            raise
        # Detach the whole folder before unlinking its contents. A power loss
        # leaves a marked, hidden deletion for startup cleanup, never a partial take.
        sync_dir(hidden.parent)
        result = {"session": session, "take": take, "deleted": True}
        try:
            shutil.rmtree(hidden)
            marker.unlink()
            sync_dir(hidden.parent)
        except OSError as error:
            result["cleanup_error"] = f"Folder deleted from the library; drive cleanup will retry after restart: {error}"
        return result

    def cleanup_deletions(self, folder):
        for marker in folder.glob(".deleting-*.json"):
            if not re.fullmatch(r"\.deleting-[0-9a-f]{32}\.json", marker.name):
                continue
            self.safe(marker)
            path = marker.with_suffix("")
            self.safe(path)
            if marker.is_file() and read_json(marker).get("id") == path.name[10:]:
                if path.exists():
                    self.cleanup(path)
                if not path.exists():
                    marker.unlink()
                    sync_dir(folder)

    def begin(self, armed):
        self.check()
        session = component(armed["session"])
        if armed["mode"] == "overwrite":
            self.manifest(session, armed["take"])
            take = armed["take"]
        else:
            take = self.next_take(session)
        path = self.take_path(session, take)
        self.root.mkdir(exist_ok=True)
        path.parent.mkdir(exist_ok=True)
        if armed["mode"] == "new":
            path.mkdir()  # Exclusive allocation; never reuse an existing take.
            atomic_json(path.parent / ".take-sequence.json", {"last": int(take[5:])})
        gen = "gen-" + uuid4().hex
        dest = path / gen
        dest.mkdir()
        sync_dir(dest.parent)
        sync_dir(path.parent)
        sync_dir(self.root)
        sync_dir(self.drive)
        attempt = {"session": session, "take": take, "generation": gen,
                   "channels": [{**c, "filename": new_track_filename(c)} for c in armed["channels"]], "sample_rate": armed["sample_rate"],
                   "created_at": utcnow(), "status": "recording", "mode": armed["mode"]}
        if armed.get('song_run_id'):
            attempt['song_run_id'] = armed['song_run_id']
            attempt['song'] = armed['song']
        atomic_json(dest / "attempt.json", attempt)
        return attempt

    def fail(self, attempt, error):
        self.check()
        attempt = {**attempt, "status": "incomplete", "error": str(error), "ended_at": utcnow()}
        dest = self.generation(attempt["session"], attempt["take"], attempt)
        atomic_json(dest / "attempt.json", attempt)

    def commit(self, attempt, frames):
        self.check()
        path = self.take_path(attempt["session"], attempt["take"])
        dest = self.generation(attempt["session"], attempt["take"], attempt)
        # Reopen independently of the engine and verify all channel lengths.
        from .wav import inspect_wav
        counts = [inspect_wav(self.safe(dest / track_filename(c))) for c in attempt["channels"]]
        if frames <= 0 or any(info["frames"] != frames or info["channels"] != 1 or
                              info["sample_rate"] != attempt["sample_rate"] or info["bits"] != 24 for info in counts):
            raise StudioError("Audio files did not finalise with matching frame counts")
        for c in attempt["channels"]:
            with (dest / track_filename(c)).open("rb") as f:
                os.fsync(f.fileno())
        previous = read_json(self.safe(path / "take.json")) if (path / "take.json").exists() else None
        old = self.generation(attempt["session"], attempt["take"], previous) if previous else None
        manifest = {**attempt, "status": "complete", "frames": frames, "ended_at": utcnow()}
        sync_dir(dest)
        # Commit point. Never remove previous audio before this file and directory
        # have been synced. Recovery uses take.json as the sole source of truth.
        atomic_json(path / "take.json", manifest)
        with contextlib.suppress(OSError):
            atomic_json(dest / "attempt.json", manifest)
        if previous and previous["generation"] != attempt["generation"]:
            self.cleanup(old)
        return manifest

    def recover(self):
        """Mark orphan attempts incomplete, never promote an uncommitted generation."""
        self.check()
        if not self.root.exists():
            return
        self.cleanup_deletions(self.root)
        for session in self.sessions():
            self.cleanup_deletions(self.root / session)
            for take in self.takes(session):
                path = self.take_path(session, take["take"])
                committed = take.get("generation")
                for attempt_file in path.glob("gen-*/attempt.json"):
                    self.safe(attempt_file)
                    attempt = read_json(attempt_file)
                    if attempt.get("generation") == committed:
                        if attempt.get("status") != "complete":
                            atomic_json(attempt_file, {**attempt, "status": "complete"})
                    elif attempt.get("status") == "recording":
                        atomic_json(attempt_file, {**attempt, "status": "incomplete", "error": "Service stopped before commit"})
                    elif attempt.get("status") == "complete":
                        self.cleanup(attempt_file.parent)

