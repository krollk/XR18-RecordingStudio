"""Small private boot history. One Recovery monitor owns all reads and writes."""
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import stat


BOOTS = 8
INCIDENTS = 32
MAX_BYTES = 64 * 1024
MINUTE_MS = 60_000
CHECKPOINT_MS = 15 * MINUTE_MS
SERVICE = ("active", "inactive", "failed", "activating", "deactivating", "reloading", "unresponsive")
STATES = {
    "web": SERVICE, "engine": SERVICE, "gateway": SERVICE, "sharing": SERVICE,
    "link": ("up", "down"), "address": ("present", "missing"), "usb": ("present", "missing"),
    "helper": ("online", "offline"),
    "drive": ("available", "unavailable", "ready", "missing", "unmounted", "read-only", "ambiguous",
              "unsafe-config", "wrong-volume", "unverified", "needs-repair", "drive-error"),
    "console": ("online", "offline", "checking", "disabled", "searching", "stale"),
    "capture": ("idle", "busy", "unconfirmed", "interrupted"),
    "routing": ("live", "return", "recover"),
    "activation": ("none", "pending", "rolled_back", "rollback_failed", "accepted"),
    "power": ("healthy", "low", "throttled", "earlier"),
    "audio": ("ok", "overrun", "pressure", "offline"),
    "transport": ("idle", "armed", "starting", "recording", "finalising", "reconciling",
                  "playing", "paused", "songs", "routing", "recovering", "editing-audio",
                  "analysing", "exporting", "maintenance", "backing-up", "other"),
}


def clean_facts(raw: dict) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    return {key: raw[key] if raw.get(key) in options else "unknown" for key, options in STATES.items()}


def _millis(value):
    return type(value) is int and 0 <= value < 2**53


def _valid_boot(boot):
    if (not isinstance(boot, dict) or boot.keys() != {"first_ms", "last_ms", "initial", "facts", "incidents"}
            or not _millis(boot["first_ms"]) or not _millis(boot["last_ms"]) or boot["first_ms"] > boot["last_ms"]
            or any(boot[key] != clean_facts(boot[key]) for key in ("initial", "facts"))
            or not isinstance(boot["incidents"], list) or len(boot["incidents"]) > INCIDENTS):
        return False
    previous = boot["first_ms"]
    for event in boot["incidents"]:
        if (not isinstance(event, dict)
                or event.keys() != {"component", "from", "first_state", "state", "at_ms", "last_ms", "changes"}
                or not isinstance(event["component"], str) or event["component"] not in STATES
                or not _millis(event["at_ms"]) or not _millis(event["last_ms"])
                or not previous <= event["at_ms"] <= event["last_ms"] <= boot["last_ms"]
                or event["last_ms"] - event["at_ms"] >= MINUTE_MS
                or type(event["changes"]) is not int or not 1 <= event["changes"] < 2**31):
            return False
        states = (*STATES[event["component"]], "unknown")
        if any(event[key] not in states for key in ("from", "first_state", "state")):
            return False
        previous = event["at_ms"]
    return True


def _load(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise OSError("Not a regular file")
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError
    doc = json.loads(data)
    if (not isinstance(doc, dict) or doc.keys() != {"version", "boot_key", "boots"}
            or type(doc["version"]) is not int or doc["version"] != 1
            or not isinstance(doc["boot_key"], str) or not re.fullmatch("[0-9a-f]{64}", doc["boot_key"])
            or not isinstance(doc["boots"], list) or not 1 <= len(doc["boots"]) <= BOOTS
            or not all(_valid_boot(boot) for boot in doc["boots"])):
        raise ValueError
    return doc["boot_key"], doc["boots"]


def _save(path, key, boots):
    data = json.dumps({"version": 1, "boot_key": key, "boots": boots}, separators=(",", ":")).encode()
    if len(data) > MAX_BYTES:
        raise OSError("History too large")
    # A single fixed temporary name bounds debris even after repeated power cuts.
    temp = path.with_name("." + path.name + ".tmp")
    temp.unlink(missing_ok=True)
    try:
        with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        temp.unlink(missing_ok=True)


def _transition(events, key, before, state, at_ms):
    for event in reversed(events):
        if at_ms - event["at_ms"] >= MINUTE_MS:
            break
        if event["component"] == key:
            event.update(last_ms=at_ms, state=state, changes=min(event["changes"] + 1, 2**31 - 1))
            return
    events.append({"component": key, "from": before, "first_state": state, "state": state,
                   "at_ms": at_ms, "last_ms": at_ms, "changes": 1})
    if len(events) > INCIDENTS:
        del events[1]  # Keep the first transition as well as the most recent changes.


class History:
    def __init__(self, path: Path):
        self.path = path
        self._boots = []
        self._key = None
        self._next_write = self._checkpoint = 0
        self._invalid = self._dirty = self._failed = False
        self._restore()

    def _restore(self):
        self._unreadable = False
        try:
            self._key, self._boots = _load(self.path)
        except FileNotFoundError:
            return
        except (ValueError, RecursionError):
            self._invalid = True
        except OSError:
            # Do not overwrite potentially good history after a transient read failure.
            self._unreadable = True
        else:
            last = self._boots[-1]
            self._checkpoint = last["last_ms"] + CHECKPOINT_MS
            if last["incidents"]:
                self._next_write = last["last_ms"] + MINUTE_MS

    def observe(self, boot_id: str, at_ms: int, facts: dict) -> None:
        if (not _millis(at_ms) or not isinstance(boot_id, str) or not 1 <= len(boot_id) <= 128
                or not boot_id.isascii() or not boot_id.strip()):
            return
        if self._unreadable:
            if at_ms < self._next_write:
                return
            self._restore()
            if self._unreadable:
                self._next_write = at_ms + MINUTE_MS
                return
        facts = clean_facts(facts)
        key = hashlib.sha256(boot_id.encode()).hexdigest()
        if key != self._key:
            self._key = key
            self._boots.append({"first_ms": at_ms, "last_ms": at_ms, "initial": facts,
                                "facts": facts, "incidents": []})
            self._boots = self._boots[-BOOTS:]
            self._dirty = True
            self._next_write = 0
        boot = self._boots[-1]
        if at_ms < boot["last_ms"]:
            return
        for component, value in facts.items():
            previous = boot["facts"][component]
            if value != previous:
                _transition(boot["incidents"], component, previous, value, at_ms)
                self._dirty = True
        boot.update(facts=facts, last_ms=at_ms)
        if at_ms < self._next_write or (not self._dirty and at_ms < self._checkpoint):
            return
        try:
            _save(self.path, key, self._boots)
        except OSError:
            self._failed = True
            self._next_write = at_ms + MINUTE_MS
        else:
            self._failed = self._dirty = False
            self._checkpoint = at_ms + CHECKPOINT_MS
            # Persist the first change promptly, then batch flapping and retries.
            self._next_write = at_ms + MINUTE_MS if boot["incidents"] else 0

    def report(self) -> dict:
        if self._failed or self._unreadable:
            storage = "unavailable"
        elif self._invalid:
            storage = "invalid"
        elif self._dirty:
            storage = "pending"
        else:
            storage = "ready" if self._boots else "empty"
        return {"version": 1, "storage": storage, "boots": copy.deepcopy(self._boots)}
