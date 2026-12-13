"""Member-owned personal mixes. Storage operations never send OSC commands.

Version 1 uses zero-based mobile input indices; only the Room adapter is one-based.
Credentials are deliberately outside the backed-up document directory.
"""
import asyncio
import copy
import hashlib
import re
import secrets
import time
from weakref import WeakValueDictionary
from contextlib import suppress
from uuid import uuid4

from .edits import Document, EditConflict
from .output_eq import different_eq_values, output_eq_values, read_output_eq, validate_output_eq
from .room_math import ICONS, number
from .storage import StudioError, atomic_json, read_json, sync_dir, utcnow

PERSONAL_ICONS = set(ICONS) - {"toms", "cymbals", "strings", "winds"}


def text(value, limit=80):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
        raise StudioError(f"Use a name containing 1–{limit} characters", 400)
    return value.strip()


def indices(value):
    if not isinstance(value, list) or len(value) > 17 or any(type(i) is not int or i not in range(17) for i in value) or len(set(value)) != len(value):
        raise StudioError("Invalid personal mix input indices", 400)
    return sorted(value)


def validate_mix(value):
    if not isinstance(value, dict) or type(value.get("version")) is not int or value["version"] != 1:
        raise StudioError("Unsupported personal mix version", 400)
    source = value.get("source", {})
    if not isinstance(source, dict) or source.get("model") not in ("XR18", "XR18V2"):
        raise StudioError("Studio personal mixes support XR18 only", 400)
    source_name = source.get("name")
    text(source_name)  # Validate without normalising the console's identity.
    source = {"model": source["model"], "name": source_name}
    names = value.get("inputNames")
    if not isinstance(names, list) or len(names) != 17 or any(not isinstance(n, str) or len(n) > 80 for n in names):
        raise StudioError("A personal mix needs 17 input names", 400)
    controls = value.get("controls")
    if not isinstance(controls, dict) or not isinstance(controls.get("baseLevels"), list) or len(controls["baseLevels"]) != 17:
        raise StudioError("A personal mix needs 17 input levels", 400)
    bases = [number(v, -90, 10) for v in controls["baseLevels"]]
    groups = value.get("groups")
    if not isinstance(groups, list) or len(groups) > 17:
        raise StudioError("Invalid personal mix groups", 400)
    used, keys, output = set(), set(), []
    for g in groups:
        if not isinstance(g, dict): raise StudioError("Invalid personal mix group", 400)
        key = g.get("id")
        if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", key) or key == "ungrouped" or key in keys:
            raise StudioError("Invalid personal mix group identifier", 400)
        members = indices(g.get("members"))
        icon = g.get("icon", "auto")
        if used.intersection(members) or icon not in PERSONAL_ICONS:
            raise StudioError("Invalid group membership or picture", 400)
        used.update(members); keys.add(key)
        output.append({"id": key, "name": text(g.get("name"), 24), "members": members, "icon": icon})
    remaining = sorted(set(range(17)) - used)
    all_groups = output + ([{"id": "ungrouped", "members": remaining}] if remaining else [])
    allowed = {g["id"] for g in all_groups}
    gains, restore = controls.get("groupGains", {}), controls.get("groupRestoreGains", {})
    if not isinstance(gains, dict) or set(gains) - allowed or not isinstance(restore, dict) or set(restore) - allowed:
        raise StudioError("Invalid personal mix group gains", 400)
    gains = {k: number(v, -60, 12) for k, v in gains.items()}
    restore = {k: number(v, -60, 12) for k, v in restore.items()}
    if any(v <= -60 or gains.get(k, 0) > -60 for k, v in restore.items()):
        raise StudioError("Invalid remembered personal group gain", 400)
    me = indices(value.get("me", [])); me_groups = value.get("meGroups", [])
    if not isinstance(me_groups, list) or any(not isinstance(k, str) for k in me_groups) or len(set(me_groups)) != len(me_groups) or set(me_groups) - allowed:
        raise StudioError("Invalid Me groups", 400)
    selected = set(me) | {i for g in all_groups if g["id"] in me_groups for i in g["members"]}
    balance = number(controls.get("balance", 0), -1, 1)
    if balance and (not selected or len(selected) == 17):
        raise StudioError("More Me needs both Me and band inputs", 400)
    additions = {i: gains.get(g["id"], 0) for g in all_groups for i in g["members"]}
    def levels(amount):
        result = []
        for i, base in enumerate(bases):
            gain = additions[i]
            level = -90. if base <= -90 or gain <= -60 else base + gain + amount * (12 if i in selected else -12)
            if not -90.0001 <= level <= 10.0001: raise StudioError("Personal mix exceeds available headroom", 400)
            result.append(max(-90., min(10., level)))
        return result
    effective = levels(balance); levels(0)
    supplied = value.get("levels")
    if not isinstance(supplied, list) or len(supplied) != 17 or any(abs(number(a, -90, 10) - b) > .001 for a, b in zip(supplied, effective)):
        raise StudioError("Personal mix levels do not match its control layers", 400)
    icons = value.get("inputIcons", {})
    if not isinstance(icons, dict) or any(k not in {str(i) for i in range(17)} or v not in PERSONAL_ICONS for k, v in icons.items()):
        raise StudioError("Invalid personal input pictures", 400)
    result = {"version": 1, "source": source, "inputNames": names, "groups": output,
              "me": me, "meGroups": sorted(me_groups), "inputIcons": icons, "levels": effective,
              "controls": {"baseLevels": bases, "groupGains": gains, "balance": balance, "groupRestoreGains": restore}}
    if "outputEq" in value:
        result["outputEq"] = validate_output_eq(value["outputEq"])
    return result


class PersonalMixes:
    def __init__(self, studio):
        self.studio = studio
        self.directory = studio.config.routing_backup.parent / "personal-mixes"
        self.credentials_path = studio.config.routing_backup.parent / "personal-mix-credentials.json"
        self.lock = asyncio.Lock()  # Pairing codes and credentials only.
        self._profiles = WeakValueDictionary()
        self._files = asyncio.Semaphore(4)
        self.writing = 0
        self.codes = {}; self.attempts = {}; self.previews = {}
        self.issued_codes = {}
        self._applying = {}

    def _withdraw_recall(self, key, pairing=None):
        active = self._applying.get(key)
        if active is None:
            return
        client, guards, principal = active
        if pairing is None or principal == pairing:
            del self._applying[key]
            client.withdraw(guards)

    def _profile_lock(self, key):
        if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{32}", key):
            raise StudioError("Invalid member profile", 400)
        return self._profiles.setdefault(key, asyncio.Lock())

    async def _io(self, operation, *args):
        async with self._files:
            # Keep the profile lock and worker slot until a disconnected
            # phone's transaction has actually finished.
            job = asyncio.create_task(asyncio.to_thread(operation, *args))
            try:
                return await asyncio.shield(job)
            except asyncio.CancelledError:
                await job
                raise

    async def _write(self, operation, *args):
        self._ensure_editable()
        self.writing += 1
        try:
            return await self._io(operation, *args)
        finally:
            self.writing -= 1

    async def checked_pairing(self, token):
        key = self.pairing(token)["profile"]
        async with self._profile_lock(key):
            await self._io(self.view, key)
            return self.pairing(token)

    def credentials(self):
        if self.credentials_path.exists(): return read_json(self.credentials_path)
        value = {"studio_id": uuid4().hex, "tokens": {}}
        self.write_credentials(value)
        return value

    def write_credentials(self, value):
        self.credentials_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(self.credentials_path, value)
        self.credentials_path.chmod(0o600)

    def capabilities(self):
        return {"version": 1, "studio_id": self.credentials()["studio_id"], "model": "XR18",
                "destinations": [str(i) for i in range(1, 7)], "showtime": 1, "output_eq": 1}

    def document(self, key):
        if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{32}", key): raise StudioError("Invalid member profile", 400)
        doc = Document(self.directory / f"{key}.json", {})
        if not doc.path.exists(): raise StudioError("Member profile no longer exists", 404)
        return doc

    def view(self, key):
        doc = self.document(key)
        try:
            if doc.path.is_symlink() or doc.journal.is_symlink():
                raise ValueError()
            result = doc.read()
            value = result["value"]
            if value.get("deleted") is True:
                raise FileNotFoundError()
            name = text(value["name"])
            mixes = value["mixes"]
            if not isinstance(mixes, list) or len(mixes) > 50 or not isinstance(result["revision"], str):
                raise ValueError()
            seen = set()
            for item in mixes:
                if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", item["id"]) or item["id"] in seen:
                    raise ValueError()
                seen.add(item["id"])
                text(item["name"], 40)
                validate_mix(item["mix"])
        except FileNotFoundError:
            raise StudioError("Member profile no longer exists", 404) from None
        except (StudioError, ValueError, OSError, KeyError, IndexError, AttributeError, TypeError, OverflowError, RecursionError):
            raise StudioError("Member profile unavailable. Ask the Studio operator to check it.", 503) from None
        return {"id": key, "revision": result["revision"], "name": name, "mixes": mixes}

    def _listing(self):
        healthy, unavailable = [], []
        for path in sorted(self.directory.glob("[!.]*.json")):
            if not re.fullmatch(r"[a-f0-9]{32}", path.stem):
                continue
            try:
                healthy.append(self.view(path.stem))
            except (StudioError, OSError) as error:
                if getattr(error, "status", None) != 404:
                    unavailable.append(path.stem)
        return healthy, unavailable

    def authenticate(self, token):
        return self.pairing(token, check_profile=True)["profile"]

    def pairing(self, token, *, check_profile=False):
        if not isinstance(token, str) or not 32 <= len(token) <= 128: raise StudioError("Pair this phone with Studio", 401)
        entry = self.credentials()["tokens"].get(hashlib.sha256(token.encode()).hexdigest())
        if not entry: raise StudioError("Studio pairing expired or was revoked", 401)
        if check_profile:
            self.view(entry["profile"])
        return entry

    async def pair(self, payload, remote):
        async with self.lock:
            now = time.monotonic()
            self.attempts = {k: v for k, v in self.attempts.items() if v[0] > now - 60}
            count = self.attempts.get(remote, (now, 0))
            if count[1] >= 5 or sum(v[1] for v in self.attempts.values()) >= 30:
                raise StudioError("Too many pairing attempts. Wait a minute", 429)
            self.attempts[remote] = (count[0], count[1] + 1)
            code = payload.get("code")
            entry = self.codes.get(code) if isinstance(code, str) else None
            if not entry or entry[1] < now: raise StudioError("Pairing code is invalid or expired", 401)
            key = entry[0]
            profile = await self._io(self.view, key)
            if entry[1] < time.monotonic():
                raise StudioError("Pairing code expired", 401)
            label = text(payload.get("device", "Phone"))
            value = self.credentials(); secret = secrets.token_urlsafe(32)
            if len(value["tokens"]) >= 256: raise StudioError("Revoke unused phone pairings first")
            value["tokens"][hashlib.sha256(secret.encode()).hexdigest()] = {"id": uuid4().hex, "profile": key, "device": label, "at": utcnow()}
            self.write_credentials(value)
            del self.codes[code]
            return {"token": secret, "studio_id": value["studio_id"], "profile": profile}

    def _create(self, key, name):
        self.directory.mkdir(parents=True, exist_ok=True)
        doc = Document(self.directory / f"{key}.json", {})
        doc.change(doc.read()["revision"], {"name": text(name), "mixes": []}, label="Create member profile")
        return self.view(key)

    async def manage(self, payload):
        action = payload.get("action", "list")
        if action == "list":
            profiles, unavailable = await self._io(self._listing)
            tokens = list(self.credentials()["tokens"].values())
            result = {"profiles": profiles, "pairings": tokens}
            if unavailable:
                result["unavailable"] = unavailable  # Operator endpoint only.
            return result
        key = uuid4().hex if action == "create" else payload.get("profile")
        if action not in ("create", "pair-code", "revoke", "showtime-access", "rename-profile", "delete-profile"):
            return await self.member(key, payload)
        async with self._profile_lock(key):
            if action == "create":
                return await self._write(self._create, key, payload.get("name"))
            try:
                current = await self._io(self.view, key)
            except StudioError as error:
                if action != "revoke" or error.status != 503:
                    raise
                current = {"id": key}
            if action in ("rename-profile", "delete-profile") and payload.get("revision") == current["revision"]:
                self._withdraw_recall(key)
            if action == "rename-profile":
                value = {"name": text(payload.get("name")), "mixes": current["mixes"]}
                return await self._write(self._commit, key, payload.get("revision"), value, action)
            return await self._manage_pairing(key, current, action, payload)

    async def _manage_pairing(self, key, current, action, payload):
        async with self.lock:
            if action == "pair-code":
                now = time.monotonic()
                self.codes = {c: e for c, e in self.codes.items() if e[0] != key and e[1] > now}
                self.issued_codes = {c: expiry for c, expiry in self.issued_codes.items() if expiry > now}
                code = f"{secrets.randbelow(1000000):06d}"
                while code in self.issued_codes:
                    code = f"{secrets.randbelow(1000000):06d}"
                expires = now + 300
                self.codes[code] = (key, expires)
                self.issued_codes[code] = expires
                return {"code": code, "expires_in": 300}
            if action == "revoke":
                self._withdraw_recall(key, payload.get("pairing") or None)
                value = self.credentials()
                value["tokens"] = {h: t for h, t in value["tokens"].items() if not (t["profile"] == key and (not payload.get("pairing") or t["id"] == payload["pairing"]))}
                self.write_credentials(value)
                self.codes = {c: e for c, e in self.codes.items() if e[0] != key}
                self.previews = {k: v for k, v in self.previews.items() if v["profile"] != key}
                return current
            if action == "showtime-access":
                allowed = payload.get("allowed")
                if type(allowed) is not bool:
                    raise StudioError("Choose whether this phone can control Showtime", 400)
                value = self.credentials()
                pairing = next((item for item in value["tokens"].values()
                                if item["profile"] == key and item["id"] == payload.get("pairing")), None)
                if pairing is None:
                    raise StudioError("This phone is no longer paired", 404)
                pairing["showtime_control"] = allowed
                self.write_credentials(value)
                return {"pairing": pairing}
            if action == "delete-profile":
                value = {"name": current["name"], "mixes": [], "deleted": True}
                await self._write(self._commit, key, payload.get("revision"), value, action)
                credentials = self.credentials()
                credentials["tokens"] = {h: t for h, t in credentials["tokens"].items() if t["profile"] != key}
                self.write_credentials(credentials)
                self.codes = {c: e for c, e in self.codes.items() if e[0] != key}
                return {"deleted": True}

    def _ensure_editable(self):
        if self.studio.state == "backing-up":
            raise StudioError("Wait for the backup operation before editing profiles")

    def _commit(self, key, revision, value, label):
        doc = self.document(key)
        try:
            doc.change(revision, value, label=label)
        except OSError:
            # The history journal may already be durable despite a failed
            # compatibility mirror. Reopen and confirm before acknowledging.
            actual = self.document(key).read()
            if actual["value"] != value or actual["revision"] == revision:
                raise
            sync_dir(doc.path.parent)
        if not value.get("deleted"):
            confirmed = self.view(key)
            if confirmed["name"] != value["name"] or confirmed["mixes"] != value["mixes"]:
                raise EditConflict()
            return confirmed

    def _principal(self, key, credential):
        if credential is None:
            return None
        entry = self.pairing(credential)
        if entry["profile"] != key:
            raise StudioError("Wrong member profile", 403)
        return entry["id"]

    async def member(self, key, payload, credential=None):
        action = payload.get("action", "get")
        async with self._profile_lock(key):
            principal = self._principal(key, credential)
            current = await self._io(self.view, key)
            if action == "get":
                return current
            if action not in ("preview", "apply"):
                # Withdraw before a worker can publish a changed revision.
                if action in ("save", "rename", "delete") and payload.get("revision") == current["revision"]:
                    self._withdraw_recall(key)
                return await self._write(self._edit, key, current, payload, action)
            if payload.get("revision") != current["revision"]:
                raise EditConflict()
            mix = next((m for m in current["mixes"] if m["id"] == payload.get("id")), None)
            if not mix:
                raise StudioError("Saved mix no longer exists", 404)
        # Never queue unrelated profile work behind mixer I/O.
        return await self.recall(key, current, mix, payload, credential, principal)

    def _edit(self, key, current, payload, action):
        value = {"name": current["name"], "mixes": copy.deepcopy(current["mixes"])}
        mix = next((m for m in value["mixes"] if m["id"] == payload.get("id")), None)
        stale = payload.get("revision") != current["revision"]
        if stale and action != "save":
            raise EditConflict()
        if action == "save":
            mix_id = payload.get("id")
            if not isinstance(mix_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", mix_id): raise StudioError("Invalid saved mix identifier", 400)
            entry = {"id": mix_id, "name": text(payload.get("name"), 40), "mix": validate_mix(payload.get("mix"))}
            if mix:
                old_eq = mix["mix"].get("outputEq")
                if old_eq is not None and "outputEq" not in entry["mix"]:
                    if entry["mix"]["source"] != mix["mix"]["source"]:
                        raise StudioError("This mix has saved EQ for a different XR18. Save a separate mix.", 409)
                    entry["mix"]["outputEq"] = old_eq
                value["mixes"][value["mixes"].index(mix)] = entry
            else:
                if len(value["mixes"]) >= 50: raise StudioError("Remove a saved mix before adding another")
                value["mixes"].append(entry)
        elif action in ("rename", "delete"):
            if not mix: raise StudioError("Saved mix no longer exists", 404)
            if action == "rename": mix["name"] = text(payload.get("name"), 40)
            else: value["mixes"].remove(mix)
        else:
            raise StudioError("Unknown personal mix action", 400)
        if stale:
            # Same stable ID and identical normalized content are an acknowledgement
            # of the already-saved value. Never create an entry on a stale revision.
            if not payload.get("revision") or value["mixes"] != current["mixes"]:
                raise EditConflict()
            return current
        return self._commit(key, current["revision"], value, f"{action.title()} personal mix")

    async def recall(self, key, current, mix, payload, credential, principal):
        async def recheck():
            lock = self._profile_lock(key)
            if lock.locked():
                raise EditConflict()
            async with lock:
                latest = await self._io(self.view, key)
                if self._principal(key, credential) != principal or latest != current:
                    raise EditConflict()
                if (self.studio.state in ("routing", "maintenance", "backing-up")
                        or self.studio.stereo_return.active or self.studio.usb_audio.active
                        or room.epoch != stamp["epoch"] or not room.view(dest)["ready"]):
                    raise EditConflict()

        dest = payload.get("destination")
        if dest not in tuple(str(i) for i in range(1, 7)): raise StudioError("Choose Aux 1–6", 400)
        apply_eq = payload.get("apply_eq", False)
        if type(apply_eq) is not bool:
            raise StudioError("Choose whether to apply the saved output EQ", 400)
        saved_eq = mix["mix"].get("outputEq")
        room = self.studio.room
        owner = payload.get("owner")
        if not isinstance(owner, str) or not 8 <= len(owner) <= 80: raise StudioError("Invalid control owner", 400)
        # Room's lock also serializes gestures and reads. No nesting of command locks.
        async with room.lock:
            if payload["action"] == "apply":
                token = payload.get("token")
                preview = self.previews.get(token) if isinstance(token, str) else None
                if (not preview or preview["principal"] != principal or preview["profile"] != key
                        or preview["owner"] != owner or preview["expires"] < time.monotonic()):
                    raise EditConflict()
                del self.previews[token]  # Consume before any network wait.
            if self.studio.stereo_return.active or self.studio.usb_audio.active or self.studio.state in ("routing", "maintenance", "backing-up"):
                raise StudioError("Console controls are temporarily unavailable")
            await room.connect()
            if room.leases.active(dest): raise StudioError("Another controller is adjusting this Aux", 409)
            await room.snapshot_room(dest)
            r = room.rooms[dest]
            view = room.view(dest)
            args = {"identity": view["identity"], "epoch": view["epoch"], "revision": view["revision"], "owner": owner}
            room.require(dest, args)
            try:
                source = mix["mix"]["source"]
                if source["name"] != view["identity"]: raise StudioError("This mix belongs to a different XR18. Check the connected mixer", 409)
                client = room.client
                stamp = {"principal": principal, "profile": key, "revision": current["revision"], "mix": mix["id"], "destination": dest,
                         "identity": view["identity"], "epoch": view["epoch"], "connection": client,
                         "room_revision": view["revision"], "label": view["labels"][dest],
                         "before": r["actual"][:], "guards": copy.deepcopy(r["guards"]), "names": r["names"][:], "owner": owner}
                wanted_eq = output_eq_values(dest, saved_eq) if saved_eq is not None else None
                if payload["action"] == "preview":
                    before_eq = None
                    if wanted_eq is not None:
                        with suppress(OSError, StudioError):
                            before_eq = await read_output_eq(client, wanted_eq)
                    await recheck()
                    now = time.monotonic()
                    self.previews = {k: p for k, p in self.previews.items() if p["expires"] > now}
                    if len(self.previews) >= 128: raise StudioError("Too many open recall previews; wait and retry")
                    token = secrets.token_urlsafe(24)
                    self.previews[token] = {**stamp, "before_eq": before_eq, "expires": now + 120}
                    response = {"token": token, "id": mix["id"], "name": mix["name"], "destination": dest, "label": stamp["label"],
                                "before": view["actual_db"], "levels": mix["mix"]["levels"], "names": mix["mix"]["inputNames"],
                                "current": view["names"], "revision": current["revision"], "identity": view["identity"]}
                    if saved_eq is not None:
                        response["output_eq"] = {k: saved_eq[k] for k in ("sourceBus", "enabled", "mode")}
                        response["output_eq"]["available"] = before_eq is not None
                    return response
                if preview["expires"] < time.monotonic() or any(preview[k] != v for k, v in stamp.items()): raise EditConflict()
                eq_changes = {}
                if apply_eq:
                    if wanted_eq is None or preview["before_eq"] is None:
                        raise StudioError("No verified output EQ is available for this recall", 409)
                    actual_eq = await read_output_eq(client, wanted_eq, stamp["guards"])
                    if (actual_eq != preview["before_eq"] or room.epoch != stamp["epoch"]
                            or not room.view(dest)["ready"]):
                        raise EditConflict()
                    eq_changes = different_eq_values(actual_eq, wanted_eq)
                await recheck()
                if time.monotonic() >= preview["expires"]:
                    raise EditConflict()
                previous = copy.deepcopy(r["value"])
                r["value"] = {"bases": mix["mix"]["levels"][:], "groups": [], "gains": {}, "icons": {}, "presets": previous.get("presets", [])}
                # Room's lock serializes recalls. An edit or revocation can
                # still withdraw this batch during the final console checks.
                self._applying[key] = (client, r["guards"], principal)
                try:
                    room.targets(dest, r)
                    for path, target in eq_changes.items():
                        client.queue(path, target, guards=r["guards"])
                    await room.verify(dest, r)
                    if key not in self._applying:
                        raise EditConflict()
                    if apply_eq:
                        actual_eq = await read_output_eq(client, wanted_eq, stamp["guards"])
                        if different_eq_values(actual_eq, wanted_eq) or room.epoch != stamp["epoch"]:
                            raise StudioError("XR18 did not confirm all saved output EQ settings", 409)
                    await room.save_async(r, f"Recall {current['name']}: {mix['name']}")
                except BaseException as error:
                    r["value"] = previous
                    room.invalidate_edit(dest, r)
                    if key not in self._applying and isinstance(error, (StudioError, OSError)):
                        raise StudioError(f"Recall stopped on Aux {dest}. Profile or pairing changed. Read the current mix again.", 409) from error
                    if apply_eq and isinstance(error, (StudioError, OSError)):
                        remaining = None
                        if room.epoch == stamp["epoch"]:
                            with suppress(OSError, StudioError):
                                remaining = len(different_eq_values(await read_output_eq(client, wanted_eq), wanted_eq))
                        status = "Output EQ readback unavailable"
                        if remaining is not None:
                            status = f"Output EQ readback matched {len(wanted_eq) - remaining} of {len(wanted_eq)} saved parameters"
                        raise StudioError(f"Recall incomplete on Aux {dest}. {status}. {error}", 409) from error
                    raise
                finally:
                    self._applying.pop(key, None)
                response = {"applied": True, "destination": dest, "identity": view["identity"],
                            "levels": room.view(dest)["actual_db"], "revision": current["revision"]}
                if "apply_eq" in payload:
                    response["eq_applied"] = apply_eq
                return response
            finally:
                room.leases.release(dest)
