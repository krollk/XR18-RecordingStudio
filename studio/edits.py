"""Revision checks and durable bounded undo, retaining old-reader JSON compatibility."""
import copy
import hashlib
import json
import threading
from functools import wraps
from uuid import uuid4
from .storage import StudioError, atomic_json, read_json, utcnow


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()).hexdigest()


class EditConflict(StudioError):
    def __init__(self):
        super().__init__("This was changed elsewhere. Your draft has been kept. Reload the latest version before applying your changes.", 409)


class UnconfirmedSongSave(StudioError):
    def __init__(self):
        super().__init__("Could not confirm the saved song revision. Keep your draft and reopen the song before retrying.", 503)


def synchronized(method):
    @wraps(method)
    def call(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return call


class Document:
    LIMIT = 50

    def __init__(self, path, default, safe=lambda p: p, *, max_bytes=512*1024):
        self.path, self.default, self.safe = path, default, safe
        self.max_bytes = max_bytes
        self.journal = path.with_name("." + path.stem + ".history.json")
        self._lock = threading.RLock()
        self._cached_state = None
        self._cached_identity = None

    def identity(self):
        result = []
        for path in (self.path, self.journal):
            path = self.safe(path)
            try:
                stat = path.stat()
                result.append((stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
            except FileNotFoundError:
                result.append(None)
        return tuple(result)

    @synchronized
    def state(self):
        return copy.deepcopy(self._state())

    def _state(self):
        identity = self.identity()
        if self._cached_state is not None and identity == self._cached_identity:
            return self._cached_state
        state = self._load_state()
        # Do not cache a read spanning an external replacement.
        if self.identity() == identity:
            self._cached_identity, self._cached_state = identity, state
        return state

    def _load_state(self):
        raw = read_json(self.safe(self.path)) if self.path.exists() else copy.deepcopy(self.default)
        if not self.journal.exists():
            token = digest(raw)
            return {"revision": token, "cursor": 0, "base_hash": token,
                    "entries": [{"id": token, "at": None, "label": "Original", "value": raw}]}
        state = read_json(self.safe(self.journal))
        value = state["entries"][state["cursor"]]["value"]
        # The journal is the commit point. The compatibility file may lag
        # several successful edits. Only an unexpected value is an external edit.
        mirror_hash = digest(raw)
        if mirror_hash not in (digest(value), state["base_hash"]):
            token = digest([state["revision"], raw])
            entries = state["entries"][:state["cursor"]+1] + [{"id": token, "at": None, "label": "External edit", "value": raw}]
            state = {**state, "revision": token, "cursor": len(entries[-self.LIMIT:])-1,
                     "entries": entries[-self.LIMIT:]}
        # Carry the observed mirror forward, even if the previous write was
        # interrupted after replacing the mirror but before updating its hash.
        state["base_hash"] = mirror_hash
        return state

    @synchronized
    def read(self):
        state = self._state()
        return {"value": copy.deepcopy(state["entries"][state["cursor"]]["value"]),
                "revision": state["revision"], "can_undo": state["cursor"] > 0,
                "can_redo": state["cursor"] < len(state["entries"])-1,
                "history": [{k:v for k,v in entry.items() if k != "value"} | {"current": i == state["cursor"]}
                            for i,entry in enumerate(state["entries"])]}

    @synchronized
    def version_index(self, expected=None):
        state = self._state()
        if expected is not None and expected != state['revision']:
            raise EditConflict()
        return copy.deepcopy(state.get('song_versions', {}))

    def _confirm_song_change(self, intended):
        # Reopen through the same recovery path used after a restart. A read
        # spanning another replacement cannot be cached or confirmed.
        self._cached_identity = self._cached_state = None
        try:
            reopened = self.read()
        except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
            raise UnconfirmedSongSave() from error
        if (self._cached_state is None or reopened["revision"] != intended["revision"]
                or reopened["value"] != intended["entries"][intended["cursor"]]["value"]
                or self._cached_state.get("song_versions") != intended["song_versions"]):
            raise UnconfirmedSongSave()
        return reopened

    @synchronized
    def change(self, expected, value=None, *, action="save", label="Edit", versions=None):
        # Existing entry values are owned by this Document and never mutated.
        # A save replaces the entry list; undo / redo change only its cursor.
        state = self._state().copy()
        if not isinstance(expected, str) or expected != state["revision"]:
            raise EditConflict()
        old = state["entries"][state["cursor"]]["value"]
        old_versions = state.get('song_versions')
        if versions is not None:
            state['song_versions'] = copy.deepcopy(versions)
        if action == "save":
            if len(json.dumps(value, ensure_ascii=False).encode()) > self.max_bytes:
                raise StudioError("This collection is too large. Shorten notes or remove unused entries", 400)
            if value == old:
                if versions is not None and versions != old_versions:
                    self._cached_identity = self._cached_state = None
                    atomic_json(self.safe(self.journal), state, compact=True)
                return self._confirm_song_change(state) if versions is not None else self.read()
            entries = state["entries"][:state["cursor"]+1]
            entries.append({"id": uuid4().hex, "at": utcnow(), "label": label, "value": copy.deepcopy(value)})
            state["entries"] = entries[-self.LIMIT:]
            sizes = [len(json.dumps(e, ensure_ascii=False).encode()) for e in state["entries"]]
            total = sum(sizes)
            while len(state["entries"])>2 and total>8*1024*1024:
                total -= sizes.pop(0)
                state["entries"].pop(0)
            state["cursor"] = len(state["entries"])-1
        elif action in ("undo", "redo"):
            cursor = state["cursor"] + (-1 if action == "undo" else 1)
            if not 0 <= cursor < len(state["entries"]):
                raise StudioError("No further edit to " + action)
            state["cursor"] = cursor
        else:
            raise StudioError("Unknown history action", 400)
        state["revision"] = uuid4().hex
        self._cached_identity = self._cached_state = None
        atomic_json(self.safe(self.journal), state, compact=True)
        # This mirror allows older installed releases to read the current data.
        # A failed mirror write never invalidates the committed journal.
        try:
            atomic_json(self.safe(self.path), state["entries"][state["cursor"]]["value"])
            # Clear the interrupted-mirror allowance after a successful mirror.
            # A later external edit back to the previous value is still a new edit.
            state["base_hash"] = digest(state["entries"][state["cursor"]]["value"])
            atomic_json(self.safe(self.journal), state, compact=True)
        except OSError:
            if versions is None:
                raise
        if versions is not None:
            return self._confirm_song_change(state)
        # Publish only after every durable write succeeded. Failed writes force
        # the next read through the existing interrupted-mirror recovery path.
        self._cached_identity, self._cached_state = self.identity(), state
        return self.read()


def annotations_document(storage, directory):
    return Document(directory / "annotations.json", {"markers": [], "notes": "", "favourite": False, "tags": []}, storage.safe)


def annotation_view(document):
    view = document.read()
    return {**view.pop("value"), **view}
