"""Recoverable library operations and copies of recorded audio."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
from uuid import uuid4
from .edits import Document, annotations_document, annotation_view

from .storage import (StudioError, atomic_json, component, generation_name, read_json,
                      rename_exclusive, sync_dir, track_filename, utcnow)


class Library:
    def __init__(self, storage):
        self.storage = storage

    @property
    def trash(self):
        return self.storage.safe(self.storage.drive / ".xr18-trash")

    def entry(self, key):
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key):
            raise StudioError("Invalid trash item", 400)
        self.storage.check()
        folder = self.storage.safe(self.trash / key)
        value = read_json(self.storage.safe(folder / "entry.json"))
        component(value["session"])
        if value.get("take") is not None:
            component(value["take"])
        return folder, value

    def trash_list(self):
        self.storage.check()
        if not self.trash.exists():
            return []
        result = []
        for p in self.trash.iterdir():
            if re.fullmatch(r"[0-9a-f]{32}", p.name):
                folder, value = self.entry(p.name)
                if self.storage.safe(folder / "data").exists():
                    result.append({**value, "id": p.name})
        return sorted(result, key=lambda x: x["deleted_at"], reverse=True)

    def move_to_trash(self, session, take, fingerprint):
        summary = self.storage.deletion_summary(session, take)
        if summary["fingerprint"] != fingerprint:
            raise StudioError("This folder changed. Cancel and confirm deletion again")
        source = self.storage.take_path(session, take) if take else self.storage.safe(self.storage.root / session)
        if take:
            atomic_json(source.parent / ".take-sequence.json", {"last": int(self.storage.next_take(session)[5:]) - 1})
        self.trash.mkdir(exist_ok=True)
        key = uuid4().hex
        dest = self.trash / key
        dest.mkdir()
        atomic_json(dest / "entry.json", {**summary, "deleted_at": utcnow()})
        sync_dir(self.trash)
        rename_exclusive(source, dest / "data")
        sync_dir(source.parent)
        sync_dir(dest)
        return {"session": session, "take": take, "deleted": True, "trash_id": key}

    def restore(self, key):
        folder, value = self.entry(key)
        source = self.storage.safe(folder / "data")
        if not source.is_dir():
            raise StudioError("This item has already been restored", 404)
        session, take = value["session"], value.get("take")
        target = self.storage.take_path(session, take) if take else self.storage.safe(self.storage.root / session)
        self.storage.root.mkdir(exist_ok=True)
        target.parent.mkdir(exist_ok=True)
        if any(p.name.casefold() == target.name.casefold() for p in target.parent.iterdir()):
            raise StudioError("A folder with that name exists. Rename it before restoring")
        if take and re.fullmatch(r"take-\d{4,}", take):
            last = max(int(self.storage.next_take(session)[5:]) - 1, int(take[5:]))
            atomic_json(target.parent / ".take-sequence.json", {"last": last})
        rename_exclusive(source, target)
        sync_dir(target.parent)
        sync_dir(folder)
        # Keep the tiny receipt: no audio can be lost if receipt cleanup fails.
        return {"session": session, "take": take, "restored": True}

    def purge_summary(self, key):
        folder, value = self.entry(key)
        source = self.storage.safe(folder / "data")
        if not source.is_dir():
            raise StudioError("Trash item no longer exists", 404)
        digest = hashlib.sha256()
        size = 0
        device = source.stat().st_dev
        for parent, dirs, names in os.walk(source, followlinks=False):
            for name in sorted(["", *dirs, *names]):
                path = self.storage.safe(Path(parent) / name)
                info = path.stat()
                if info.st_dev != device:
                    raise StudioError("Trash contains another mounted drive")
                digest.update(json.dumps([str(path.relative_to(source)), info.st_ino, info.st_size, info.st_mtime_ns]).encode())
                if name in names:
                    size += info.st_size
        return {"id": key, "session": value["session"], "take": value.get("take"),
                "bytes": size, "fingerprint": digest.hexdigest()}

    def purge(self, key, fingerprint):
        if self.purge_summary(key)["fingerprint"] != fingerprint:
            raise StudioError("Trash changed. Review and confirm again")
        folder, _ = self.entry(key)
        hidden = self.trash / (".deleting-" + key)
        marker = hidden.with_suffix(".json")
        atomic_json(marker, {"id": key})
        rename_exclusive(folder, hidden)
        sync_dir(self.trash)
        self.storage.cleanup_deletions(self.trash)
        return {"purged": True, "cleanup_pending": hidden.exists()}

    def playlists(self):
        return self.playlist_document().read()["value"]

    def playlist_document(self):
        self.storage.check()
        return Document(self.storage.root / ".playlists.json", [], self.storage.safe)

    def playlist_view(self):
        view = self.playlist_document().read()
        view["playlists"] = view.pop("value")
        return view

    def save_playlists(self, values, revision, action="save"):
        self.storage.check()
        if action != "save":
            self.playlist_document().change(revision, action=action)
            return self.playlist_view()
        if not isinstance(values, list) or len(values) > 100:
            raise StudioError("Use up to 100 playlists", 400)
        names = set()
        result = []
        for item in values:
            if not isinstance(item, dict):
                raise StudioError("Invalid playlist", 400)
            name = component(item.get("name"))
            if name.casefold() in names:
                raise StudioError("Playlist names must be unique", 400)
            names.add(name.casefold())
            entries = item.get("entries")
            if not isinstance(entries, list) or len(entries) > 500 or any(not isinstance(e, dict) for e in entries):
                raise StudioError("Use up to 500 entries per playlist", 400)
            result.append({"name": name, "entries": [{"session": component(e.get("session")),
                            "take": component(e.get("take"))} for e in entries]})
        self.storage.root.mkdir(exist_ok=True)
        self.playlist_document().change(revision, result, label="Playlists")
        return self.playlist_view()

    def renamed(self, session, take, result):
        view = self.playlist_view()
        lists = view["playlists"]
        changed = False
        for playlist in lists:
            for entry in playlist["entries"]:
                if entry["session"] == session and (take is None or entry["take"] == take):
                    entry.update(session=result["session"], take=result.get("take", entry["take"]))
                    changed = True
        if changed:
            self.save_playlists(lists, view["revision"])

    def catalog(self):
        result = []
        for session in self.storage.sessions():
            for take in self.storage.takes(session):
                if take.get("generation") and take["status"] == "complete":
                    directory = self.storage.generation(session, take["take"], take)
                    take["annotations"] = annotation_view(annotations_document(self.storage, directory))
                result.append(take)
        return {"takes": result, **self.playlist_view(), "trash": self.trash_list()}

    def recovery_info(self, session, take, generation):
        self.storage.check()
        folder = self.storage.take_path(session, take)
        self.storage.require_resolved(folder)
        directory = self.storage.safe(folder / generation_name(generation))
        attempt = read_json(self.storage.safe(directory / "attempt.json"))
        if attempt.get("status") not in ("incomplete", "retained") or attempt.get("generation") != generation:
            raise StudioError("Only incomplete or retained attempts can be recovered")
        tracks = []
        for c in attempt["channels"]:
            path = self.storage.safe(directory / track_filename(c))
            info = pcm_layout(path)
            if info["rate"] != attempt["sample_rate"]:
                raise StudioError("Recovery sample rates do not match")
            tracks.append({**c, **info})
        if not tracks or min(c["frames"] for c in tracks) <= 0:
            raise StudioError("There is no aligned audio to recover")
        frames = min(c["frames"] for c in tracks)
        return {"session": session, "take": take, "generation": generation, "channels": tracks,
                "frames": frames, "sample_rate": attempt["sample_rate"], "seconds": frames / attempt["sample_rate"],
                "bytes": frames * 3 * len(tracks), "aligned_trim": len({c["frames"] for c in tracks}) > 1,
                "trimmed_frames": max(c["frames"] for c in tracks) - frames,
                "incomplete_tail": any(c.get("incomplete_tail") for c in tracks)}

    def recover_copy(self, session, take, generation):
        info = self.recovery_info(session, take, generation)
        self.storage.check(info["bytes"] + self.storage.config.reserve_bytes + 1048576)
        source = self.storage.safe(self.storage.take_path(session, take) / generation_name(generation))
        attempt = self.storage.begin({"mode": "new", "session": session, "sample_rate": info["sample_rate"],
                                      "channels": [{"input": c["input"], "name": c["name"]} for c in info["channels"]]})
        try:
            self._copy_audio_ranges(source, attempt, info["channels"], [(0, info["frames"])])
            attempt["recovered_from"] = {"take": take, "generation": generation}
            return self.storage.commit(attempt, info["frames"])
        except Exception as error:
            self.storage.fail(attempt, error)
            raise

    def edit_copy(self, session, take, generation, operation, start, end):
        """Publish the same audio edit on all tracks as a new numbered take."""
        manifest = self.storage.manifest(session, take)
        if generation != manifest["generation"]:
            raise StudioError("This take was replaced. Reopen it before editing audio", 409)
        total, rate = manifest["frames"], manifest["sample_rate"]
        if operation not in ("trim", "cut") or type(start) is not int or type(end) is not int or not 0 <= start < end <= total:
            raise StudioError("Choose a start and end within the take", 400)
        if start == 0 and end == total:
            raise StudioError("Choose a range that removes some audio and keeps some audio", 400)
        spans = [(start, end)] if operation == "trim" else [(0, start), (end, total)]
        spans = [(a, b) for a, b in spans if a < b]
        frames = sum(b - a for a, b in spans)

        source = self.storage.generation(session, take, manifest)
        tracks = []
        for channel in manifest["channels"]:
            layout = pcm_layout(self.storage.safe(source / track_filename(channel)), complete=True)
            if layout["frames"] != total or layout["rate"] != rate:
                raise StudioError("The original tracks do not have matching lengths and sample rates")
            tracks.append({**channel, **layout})
        self.storage.check(frames * 3 * len(tracks) + self.storage.config.reserve_bytes + 1048576)
        annotations = annotations_document(self.storage, source).read()["value"]
        annotations["markers"] = remap_markers(annotations.get("markers", []), spans, total, rate)
        mix = Document(source / "mix.json", None, self.storage.safe).read()["value"]
        attempt = self.storage.begin({"mode": "new", "session": session, "sample_rate": rate,
                                      "channels": manifest["channels"]})
        attempt["edited_from"] = {"take": take, "generation": generation, "operation": operation,
                                  "start_frame": start, "end_frame": end}
        dest = self.storage.generation(session, attempt["take"], attempt)
        try:
            self._copy_audio_ranges(source, attempt, tracks, spans)
            atomic_json(self.storage.safe(dest / "annotations.json"), annotations)
            if mix is not None:
                atomic_json(self.storage.safe(dest / "mix.json"), mix)
            return self.storage.commit(attempt, frames)
        except Exception as error:
            self.storage.fail(attempt, error)
            raise

    def _copy_audio_ranges(self, source, attempt, tracks, spans):
        dest = self.storage.generation(attempt["session"], attempt["take"], attempt)
        size = sum(end - start for start, end in spans) * 3
        for channel, output in zip(tracks, attempt["channels"]):
            with (self.storage.safe(source / track_filename(channel)).open("rb") as src,
                  self.storage.safe(dest / track_filename(output)).open("xb") as out):
                out.write(rf64_header(size, attempt["sample_rate"]))
                for start, end in spans:
                    src.seek(channel["offset"] + start * 3)
                    remaining = (end - start) * 3
                    while remaining:
                        data = src.read(min(remaining, 1048576))
                        if not data:
                            raise StudioError("Source audio ended before all samples could be copied")
                        out.write(data)
                        remaining -= len(data)
                if size % 2:
                    out.write(b"\0")
                out.flush()
                os.fsync(out.fileno())


def remap_markers(markers, spans, total, rate):
    """Intersect ranges with kept samples and move them onto the new timeline."""
    result = []
    for marker in markers:
        start = round(marker["seconds"] * rate)
        end = round(marker["end_seconds"] * rate) if "end_seconds" in marker else None
        offset, kept = 0, []
        for a, b in spans:
            if end is None:
                if a <= start < b or start == b == total:
                    result.append({**marker, "seconds": (offset + start - a) / rate})
                    break
            elif max(a, start) < min(b, end):
                kept.append((offset + max(a, start) - a, offset + min(b, end) - a))
            offset += b - a
        if kept:
            result.append({**marker, "seconds": kept[0][0] / rate, "end_seconds": kept[-1][1] / rate})
    return sorted(result, key=lambda marker: marker["seconds"])


def verify_playback_tracks(tracks, manifest):
    """Check every source before committing the mixer to USB playback."""
    rate, frames = manifest.get("sample_rate"), manifest.get("frames")
    if (not tracks or type(frames) is not int or frames <= 0 or
            type(rate) is not int or rate not in (44100, 48000)):
        raise StudioError("The take has no valid playback length or sample rate")
    for track in tracks:
        path = Path(track["path"])
        try:
            if not path.is_file():
                raise StudioError("The file is missing")
            info = pcm_layout(path, complete=True, channels=len(track.get("outputs", [1])))
            if info["frames"] != frames or info["rate"] != rate:
                raise StudioError("The audio length or sample rate differs from the saved take")
        except (OSError, struct.error, StudioError) as error:
            raise StudioError(f"Cannot play {path.name}. {error}") from error


def pcm_layout(path, *, complete=False, channels=1):
    """Accept a conservative checkpointed prefix; never guess damaged sample formats."""
    with path.open("rb") as f:
        head = f.read(12)
        if len(head) != 12 or head[:4] not in (b"RIFF", b"RF64") or head[8:] != b"WAVE":
            raise StudioError("Audio header cannot be recovered automatically")
        size64, fmt = None, None
        length = path.stat().st_size
        while f.tell() + 8 <= length:
            tag, size = struct.unpack("<4sI", f.read(8))
            start = f.tell()
            if tag == b"ds64" and size >= 28:
                raw = f.read(24)
                if len(raw) != 24:
                    raise StudioError("Truncated RF64 checkpoint")
                _, size64, _ = struct.unpack("<QQQ", raw)
            elif tag == b"fmt " and size >= 16:
                raw = f.read(min(size, 40))
                if len(raw) < 16:
                    raise StudioError("Truncated WAV format header")
                fmt = struct.unpack("<HHIIHH", raw[:16])
                if fmt[0] == 65534 and (len(raw) < 40 or raw[24:40] != bytes.fromhex("0100000000001000800000aa00389b71")):
                    raise StudioError("Unsupported WAV subtype")
            elif tag == b"data":
                alignment = 3 * channels
                if (not fmt or fmt[0] not in (1, 65534) or fmt[1] != channels or
                        fmt[4:] != (alignment, 24) or fmt[2] not in (44100, 48000)):
                    raise StudioError(f"Expected {channels}-channel 24-bit PCM at 44.1 or 48 kHz")
                declared = size64 if size == 0xffffffff else size
                if declared is None or declared <= 0:
                    raise StudioError("No reliable audio checkpoint found; keep this attempt for manual recovery")
                if complete and (declared % alignment or declared > length - start):
                    raise StudioError("An original track has incomplete sample data")
                usable = min(declared, length - start)
                info = {"offset": start, "frames": usable // alignment, "rate": fmt[2]}
                if not complete and (usable != declared or usable % alignment or length - start > declared + declared % 2):
                    info["incomplete_tail"] = True
                return info
            if size > length - start:
                break
            f.seek(start + size + size % 2)
    raise StudioError("Audio header cannot be recovered automatically")


def rf64_header(size, rate):
    return (struct.pack("<4sI4s4sIQQQI", b"RF64", 0xffffffff, b"WAVE", b"ds64", 28,
                        size + size % 2 + 72, size, size // 3, 0)
            + struct.pack("<4sIHHIIHH4sI", b"fmt ", 16, 1, 1, rate, rate * 3, 3, 24, b"data", 0xffffffff))
