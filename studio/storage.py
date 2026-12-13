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

    def unpin(self, directory, *, defer_cleanup=False):
        self.pins[directory] -= 1
        if self.pins[directory] == 0:
            del self.pins[directory]
            if not defer_cleanup and directory in self.pending_cleanup:
                self.pending_cleanup.remove(directory)
                self.cleanup(directory)

    def cleanup(self, directory):
        if self.pins.get(directory):
            self.pending_cleanup.add(directory)
            return
        with contextlib.suppress(OSError, StudioError, ValueError):
            self.check()
            self.safe(directory)
            if directory.parent.parent.parent == self.root and directory.name.startswith("gen-"):
                # A delayed download unpin or restart is not permission to delete
                # either side of an unresolved commit, or a retained alternate.
                folder = directory.parent
                self.require_resolved(folder)
                receipt = read_json(self.safe(directory / "attempt.json"))
                if receipt.get("generation") != directory.name or receipt.get("status") != "superseded":
                    return
                chosen = self.manifest(folder.parent.name, folder.name)
                if chosen["generation"] == directory.name:
                    return
                self._validate_manifest(folder, chosen)
                self._verify_audio(folder, chosen)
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

    def _intent_path(self, folder):
        return self.safe(folder / ".commit.json")

    def _pending(self, folder):
        # Do not treat an I/O error or an unsafe symlink as an absent intent.
        try:
            self._intent_path(folder).stat()
        except FileNotFoundError:
            return False
        return True

    def require_resolved(self, folder):
        if self._pending(folder):
            raise StudioError("Resolve the uncertain recording in Library > Trash & recovery before using this take")

    def _require_resolved_tree(self, source, take):
        if take is not None:
            self.require_resolved(source)
        else:
            for folder in source.iterdir():
                if self.safe(folder).is_dir():
                    self.require_resolved(folder)

    def manifest(self, session, take):
        self.check()
        folder = self.take_path(session, take)
        self.require_resolved(folder)
        path = self.safe(folder / "take.json")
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
                protected = set()
                if self._pending(path):
                    item.update(status="uncertain", candidates=[])
                    try:
                        intent = self._read_intent(path)
                    except (OSError, StudioError, ValueError) as error:
                        # Never fall back to take.json when the journal cannot be read.
                        result.append({**item, "session": session, "error": str(error)})
                        continue
                    item["transaction"] = intent["new"]["generation"]
                    for role, candidate in intent.items():
                        protected.add(candidate["generation"])
                        item["candidates"].append(self._candidate(path, role, candidate))
                elif (path / "take.json").exists():
                    item.update(read_json(self.safe(path / "take.json")))
                item.update(session=session, take=path.name)
                for attempt in path.glob("gen-*/attempt.json"):
                    if attempt.parent.name in protected:
                        continue
                    attempt_data = self._read_attempt(attempt)
                    if attempt_data.get("status") not in ("complete", "superseded"):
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
        self._require_resolved_tree(source, take)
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
        self._require_resolved_tree(source, take)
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
            previous = self.manifest(session, armed["take"])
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
        if armed["mode"] == "overwrite":
            attempt["previous_generation"] = previous["generation"]
        if armed.get('song_run_id'):
            attempt['song_run_id'] = armed['song_run_id']
            attempt['song'] = armed['song']
        atomic_json(dest / "attempt.json", attempt)
        return attempt

    def fail(self, attempt, error):
        self.check()
        if self._pending(self.take_path(attempt["session"], attempt["take"])):
            return  # The journal owns both candidates, even after a failed Stop.
        attempt = {**attempt, "status": "incomplete", "error": str(error), "ended_at": utcnow()}
        dest = self.generation(attempt["session"], attempt["take"], attempt)
        atomic_json(dest / "attempt.json", attempt)

    @staticmethod
    def _validate_manifest(folder, manifest):
        if not isinstance(manifest, dict):
            raise StudioError("Invalid recording manifest")
        generation_name(manifest.get("generation"))
        channels = manifest.get("channels")
        if (manifest.get("session") != folder.parent.name or manifest.get("take") != folder.name
                or manifest.get("status") != "complete"
                or type(manifest.get("frames")) is not int or manifest["frames"] <= 0
                or manifest.get("sample_rate") not in (44100, 48000)
                or not isinstance(channels, list) or not 1 <= len(channels) <= 18):
            raise StudioError("Invalid recording manifest or frame count")
        inputs = set()
        for channel in channels:
            if (not isinstance(channel, dict) or type(channel.get("input")) is not int
                    or not 1 <= channel["input"] <= 18 or channel["input"] in inputs
                    or not isinstance(channel.get("name"), str)):
                raise StudioError("Invalid recording channel")
            inputs.add(channel["input"])
            track_filename(channel)

    def _read_intent(self, folder):
        try:
            intent = read_json(self._intent_path(folder))
        except ValueError as error:
            raise StudioError("Damaged recording journal. Keep all files for manual recovery") from error
        if not isinstance(intent, dict) or set(intent) not in ({"previous", "new"}, {"new"}):
            raise StudioError("Damaged recording journal. Keep all files for manual recovery")
        for candidate in intent.values():
            self._validate_manifest(folder, candidate)
        if "previous" in intent and (intent["new"].get("previous_generation") != intent["previous"]["generation"]
                                     or intent["new"]["generation"] == intent["previous"]["generation"]):
            raise StudioError("Mismatched recording generations. Keep all files for manual recovery")
        return intent

    def _verify_audio(self, folder, manifest, *, sync=False):
        # Reuse the RIFF/RF64 reader that also rejects non-PCM and truncated data.
        from .library import pcm_layout
        directory = self.safe(folder / generation_name(manifest["generation"]))
        for channel in manifest["channels"]:
            track = self.safe(directory / track_filename(channel))
            if not track.is_file():
                raise StudioError("A recording track is missing")
            layout = pcm_layout(track, complete=True)
            if layout["frames"] != manifest["frames"] or layout["rate"] != manifest["sample_rate"]:
                raise StudioError("Audio files did not finalise with matching frame counts")
            if sync:
                with track.open("rb") as f:
                    os.fsync(f.fileno())
        if sync:
            sync_dir(directory)

    def _candidate(self, folder, role, manifest):
        result = {"role": role, "generation": manifest["generation"], "frames": manifest["frames"],
                  "sample_rate": manifest["sample_rate"], "channels": len(manifest["channels"])}
        try:
            self._verify_audio(folder, manifest)
        except (OSError, StudioError, ValueError) as error:
            return {**result, "verified": False, "error": str(error)}
        return {**result, "verified": True}

    def _publish(self, folder, intent, selected, *, resolving=False):
        """Keep the journal authoritative until the selector and receipts are durable."""
        marker = self._intent_path(folder)
        selector = self.safe(folder / "take.json")
        try:
            if not resolving:
                atomic_json(marker, intent)
            if self._read_intent(folder) != intent:
                raise StudioError("The recording journal changed")
            # Legacy releases remove any unselected "complete" attempt at
            # startup. Protect the alternate before changing the selector, also
            # when an operator reverses the choice during recovery.
            for alternate in intent.values():
                if alternate != selected:
                    directory = self.safe(folder / alternate["generation"])
                    if directory.is_dir():
                        atomic_json(self.safe(directory / "attempt.json"), {**alternate, "status": "retained"})
            atomic_json(selector, selected)
            if read_json(self.safe(selector)) != selected:
                raise StudioError("The saved recording manifest changed")
            self._verify_audio(folder, selected)
            atomic_json(self.safe(folder / selected["generation"] / "attempt.json"), selected)
            marker.unlink()
            try:
                sync_dir(folder)
            except OSError:
                # A failed directory flush can leave the unlink visible only in memory.
                atomic_json(marker, intent)
                raise
        except (OSError, ValueError, StudioError) as error:
            if self._pending(folder):
                raise StudioError(f"Recording commit uncertain. Review in Library > Trash & recovery before use. {error}", 503) from error
            raise
        return selected

    def commit(self, attempt, frames):
        self.check()
        folder = self.take_path(attempt["session"], attempt["take"])
        self.require_resolved(folder)
        manifest = {**attempt, "status": "complete", "frames": frames, "ended_at": utcnow()}
        self._validate_manifest(folder, manifest)
        self._verify_audio(folder, manifest, sync=True)
        intent = {"new": manifest}
        if attempt["mode"] == "overwrite":
            previous = self.manifest(attempt["session"], attempt["take"])
            self._validate_manifest(folder, previous)
            if previous["generation"] != attempt["previous_generation"] or previous["generation"] == attempt["generation"]:
                raise StudioError("The saved take changed during recording")
            intent["previous"] = previous
        elif self.safe(folder / "take.json").exists():
            raise StudioError("A saved take already exists here")
        self._publish(folder, intent, manifest)
        if "previous" in intent:
            # Only a confirmed normal overwrite authorizes cleanup. An unmarked
            # generation left by an interruption is retained, including on restart.
            old = self.safe(folder / previous["generation"])
            with contextlib.suppress(OSError, StudioError):
                atomic_json(self.safe(old / "attempt.json"), {**previous, "status": "superseded"})
                self.cleanup(old)
        return manifest

    def resolve_commit(self, session, take, generation, transaction):
        self.check()
        folder = self.take_path(session, take)
        if not self._pending(folder):
            raise StudioError("This recording has already been resolved")
        intent = self._read_intent(folder)
        if transaction != intent["new"]["generation"]:
            raise StudioError("This recording changed. Review the candidates again")
        for candidate in intent.values():
            if candidate["generation"] == generation:
                self._verify_audio(folder, candidate, sync=True)
                return self._publish(folder, intent, candidate, resolving=True)
        raise StudioError("Choose one of the reviewed recording generations", 400)

    def _read_attempt(self, receipt):
        attempt = read_json(self.safe(receipt))
        if not isinstance(attempt, dict) or generation_name(receipt.parent.name) != attempt.get("generation"):
            raise StudioError("Attempt identity mismatch. Keep the original files for manual review.")
        return attempt

    def verified_resolution(self, session, take, generation):
        """A crash may separate explicit drive resolution from system marker removal."""
        try:
            folder = self.take_path(session, take)
            selected = self.manifest(session, take)  # Refuses a still-pending decision.
            self._validate_manifest(folder, selected)
            current = folder / selected["generation"]
            receipt = self._read_attempt(current / "attempt.json")
            if {**receipt, "session": session, "take": take} != selected:
                return False
            self._verify_audio(folder, selected)
            if selected["generation"] != generation:
                # The operator kept the previous take. The interrupted generation
                # must still be present as its verified, recoverable alternate.
                alternate = folder / generation_name(generation)
                retained = self._read_attempt(alternate / "attempt.json")
                if retained.get("status") != "retained" or retained.get("previous_generation") != selected["generation"]:
                    return False
                candidate = {**retained, "session": session, "take": take, "status": "complete"}
                self._validate_manifest(folder, candidate)
                self._verify_audio(folder, candidate)
                sync_dir(alternate)
            sync_dir(current)
            sync_dir(folder)
            return not self._pending(folder)
        except (StudioError, OSError, ValueError, KeyError, TypeError):
            return False  # Keep the warning until the decision can be verified.

    def rescan_interruptions(self, pending):
        """After a writer barrier, repair only orphan receipts, never publish or delete."""
        self.check(self.config.reserve_bytes)
        unresolved = set(pending)
        repaired = 0
        for session in self.sessions():
            for item in self.takes(session):
                if item["status"] == "uncertain":
                    continue  # Only the explicit commit decision can settle this folder.
                folder = self.take_path(session, item["take"])
                for receipt in folder.glob("gen-*/attempt.json"):
                    directory = receipt.parent
                    attempt = self._read_attempt(receipt)
                    generation = directory.name
                    if generation in unresolved and attempt["status"] in ("complete", "retained"):
                        if self.verified_resolution(session, item["take"], generation):
                            unresolved.remove(generation)
                        continue
                    if generation == item.get("generation"):
                        continue
                    attempt = {**attempt, "session": session, "take": item["take"]}
                    if attempt["status"] == "recording":
                        try:
                            self.fail(attempt, "Recording stopped before the take could be saved")
                            if self._read_attempt(receipt).get("status") != "incomplete":
                                unresolved.add(generation)
                                continue
                            repaired += 1
                        except (StudioError, OSError):
                            unresolved.add(generation)
                            continue
                    elif attempt["status"] != "incomplete":
                        continue
                    if generation in unresolved:
                        # Also covers a failed directory sync after a successful rename.
                        sync_dir(directory)
                        unresolved.remove(generation)
        return repaired, unresolved

    def recover(self):
        """Report newly interrupted attempts once, after the writer has stopped."""
        self.check()
        interrupted = []
        if not self.root.exists():
            return interrupted
        self.cleanup_deletions(self.root)
        for session in self.sessions():
            self.cleanup_deletions(self.root / session)
            for take in self.takes(session):
                if take["status"] == "uncertain":
                    continue
                path = self.take_path(session, take["take"])
                committed = take.get("generation")
                for attempt_file in path.glob("gen-*/attempt.json"):
                    attempt = self._read_attempt(attempt_file)
                    if attempt.get("generation") == committed:
                        if attempt.get("status") != "complete":
                            atomic_json(attempt_file, {**attempt, "status": "complete"})
                    elif attempt.get("status") == "recording":
                        orphan = {**attempt, "status": "incomplete", "error": "Service stopped before commit"}
                        atomic_json(attempt_file, orphan)
                        interrupted.append({**orphan, "session": session, "take": take["take"]})
                    elif attempt.get("status") == "superseded":
                        self.cleanup(attempt_file.parent)
                    elif attempt.get("status") == "complete":
                        atomic_json(attempt_file, {**attempt, "status": "retained"})
        return interrupted

