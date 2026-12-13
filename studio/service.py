import asyncio
import contextlib
import copy
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import secrets
import time

from .storage import Storage, StudioError, atomic_json, read_json, utcnow, track_filename, generation_name
from .mixer import read_names
from .routing import (INPUT_SELECTORS, read_routing, apply_routing, profile, identify, validate,
                      RoutingFailure, live_inputs, hybrid_profile)
from .console import ConsoleLink, read_identity
from .sharing import Sharing
from .transfers import Transfers
from .library import Library, verify_playback_tracks
from .health import read_health
from .appliance import Appliance
from .edits import Document, EditConflict, annotations_document, annotation_view
from .gestures import Leases
from .room import Room
from .preamp import command as input_settings
from .room_exports import RoomExports
from .shows import Shows
from .backups import Backups
from .mix_groups import normalize as normalize_mix, validate_layers, audio_mix
from .stereo_return import StereoReturn, ClickReturn
from .click_recording import ClickRecording
from .personal_mix import PersonalMixes
from .usb_audio import UsbAudioCheck, measure as measure_usb_audio


def valid_channels(value):
    if not isinstance(value, list) or not 1 <= len(value) <= 18:
        raise StudioError("Select between 1 and 18 inputs", 400)
    result = []
    for item in value:
        number = item.get("input") if isinstance(item, dict) else None
        if type(number) is not int or not 1 <= number <= 18:
            raise StudioError("Input numbers must be 1–18", 400)
        name = item.get("name", f"Input {number}")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
            raise StudioError("Channel names must contain 1–80 characters", 400)
        result.append({"input": number, "name": name.strip()})
    if len({c["input"] for c in result}) != len(result):
        raise StudioError("Inputs must be unique", 400)
    return sorted(result, key=lambda c: c["input"])


def default_mix(manifest):
    return {"master_db": 0, "channels": [{"input": c["input"], "gain_db": 0, "pan": 0,
            "mute": False, "solo": False} for c in manifest["channels"]]}


def valid_mix(mix, manifest):
    if not isinstance(mix, dict):
        raise StudioError("Invalid stereo mix", 400)
    def number(value, low, high):
        if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
            raise StudioError("Mix value outside supported range", 400)
        return value
    master = number(mix.get("master_db"), -60, 12)
    channels = mix.get("channels")
    expected = {c["input"] for c in manifest["channels"]}
    if not isinstance(channels, list) or len(channels) != len(expected):
        raise StudioError("Mix must contain each recorded input exactly once", 400)
    output = []
    for c in channels:
        if not isinstance(c, dict) or type(c.get("input")) is not int or c["input"] not in expected:
            raise StudioError("Invalid mix input", 400)
        expected.remove(c["input"])
        if type(c.get("mute")) is not bool or type(c.get("solo")) is not bool:
            raise StudioError("Mute and solo must be boolean", 400)
        if type(c.get("off", False)) is not bool:
            raise StudioError("Input Off must be boolean", 400)
        output.append({"input": c["input"], "gain_db": number(c.get("gain_db"), -60, 12),
                       "pan": number(c.get("pan"), -1, 1), "mute": c["mute"], "solo": c["solo"]})
        if c.get("off", False):
            output[-1]["off"] = True
    return {"master_db": master, "channels": sorted(output, key=lambda c: c["input"]), **validate_layers(mix, output)}


class Studio:
    @property
    def state(self):
        return self._state

    @state.setter
    def state(self, value):
        # Showtime must see a run even if it starts and stops between state publications.
        if value != self._state and value in ('songs', 'playing', 'recording', 'paused'):
            self.transport_generation += 1
        self._state = value

    def __init__(self, config, engine):
        self.config = config
        self.storage = Storage(config)
        self.library = Library(self.storage)
        self.shows = Shows(self.storage)
        self.backups = Backups(self.storage, config.routing_backup.parent)
        self.backup_task = None
        self.backup_poll = None
        self.backup_check_task = None
        self.backup_scan = None
        self.health = {}
        self.health_task = None
        self.storage_health_task = None
        self.display_storage = ("Checking recording drive", None)
        self.drive_timeout = 2.0
        self._read_slot = asyncio.Lock()
        self._pending_read = None
        self._catalog_slot = asyncio.Lock()
        self.transfers = Transfers(self)  # One budget for every client of this recorder.
        self._write_slot = asyncio.Lock()
        self.live_inputs = []
        self.transition_ms = 0
        self.appliance = Appliance(config.appliance_socket)
        self.engine = engine
        self.lock = asyncio.Lock()
        self._state = "idle"
        self.transport_generation = 0
        self.armed = None
        self.active = None
        self.loaded = None
        self.playback_loop = {"enabled": False, "start": 0, "end": 0}
        self.playback_mode = "multitrack"
        self.playback_generation = None
        self.mix_leases = Leases()
        self.mix_drafts = {}
        self.live_path = config.routing_backup.with_name("soundcheck-live.json")
        self.live_backup = None
        self.live_error = None
        self.live_issue = None
        self.arm_reviews = {}
        try:
            if self.live_path.exists():
                self.live_backup = read_json(self.live_path)
                if self.live_backup is not None:
                    validate(self.live_backup["values"])
                    if not isinstance(self.live_backup.get("device"), str) or not self.live_backup["device"].strip():
                        raise ValueError("Missing console identity")
                    # The controller cannot prove how far the previous switch got.
                    self.live_issue = "Studio restarted with saved inputs. Check the desk and use Return Live."
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.live_backup = None
            self.live_error = f"Cannot read saved inputs. Check routing in X AIR. {error}"
        self.library_change = None
        self.delete_requests = {}
        self.error = None
        self.engine_status = {}
        self.engine_sample_at_ms = 0.
        self.song_clock_sequence = 0
        self.render_task = None
        self.render_request = None
        self.render_status = {"state": "idle"}
        self.monitor_task = None
        self.engine_online = False
        self.recovered = False
        # Never put session names, profiles or driver errors on the system card.
        self.interruptions_path = config.routing_backup.with_name("capture-interruptions.json")
        self.interruptions = set()
        self.unreadable_interruptions = False
        try:
            entries = read_json(self.interruptions_path)
            if not isinstance(entries, list):
                raise ValueError("Invalid recovery list")
            self.interruptions = {generation_name(entry) for entry in entries}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, StudioError):
            self.unreadable_interruptions = True
        self.capture_interrupted = False
        self._generation_required = False
        self._capture_problem = None
        self._waiting_for_drive = False
        self.mixer = {"ip": config.mixer_ip, "channels": [], "updated_at": None,
                      "error": None, "enabled": bool(config.mixer_ip)}
        self.mixer_task = None
        self.mixer_lock = asyncio.Lock()
        self.routing = {"mode": "unknown", "error": None, "updated_at": None,
                        "backup_available": False, "device": None}
        self.routing_backup = None
        self.sharing = Sharing(config.sharing_socket)
        self.sharing_task = None
        self._sharing_change = asyncio.Lock()
        try:
            if config.routing_backup.exists():
                backup = read_json(config.routing_backup)
                if backup:
                    validate(backup["values"])
                    if not isinstance(backup.get("device"), str):
                        raise ValueError("Saved routing has no mixer identity")
                    self.routing_backup = backup
                    self.routing["backup_available"] = True
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.routing["error"] = f"Cannot read saved routing: {error}"
            self.routing_backup_error = str(error)
        else:
            self.routing_backup_error = None
        self.console = ConsoleLink(config.mixer_ip, config.routing_backup.with_name("console-connection.json"),
                                   self.routing_backup["device"] if self.routing_backup else None)
        self.mixer["ip"] = self.console.ip
        self.mixer["enabled"] = bool(self.console.ip)
        self.room = Room(self)
        self.personal_mixes = PersonalMixes(self)
        self.stereo_return = StereoReturn(config.routing_backup.with_name("stereo-return.json"))
        self.click_return = ClickReturn(config.routing_backup.with_name("click-return.json"))
        self.click_recording = ClickRecording(config.routing_backup.with_name('click-recording.json'))
        self.usb_audio = UsbAudioCheck(config.routing_backup.with_name("usb-check-recovery.json"))
        self.usb_check_task = None
        self.room_exports = RoomExports(self)
        from .songs import Songs
        self.songs = Songs(self)

    @property
    def capture_protected(self):
        # An armed click run stays in the Songs state. Keep protection until
        # the engine has joined the writer and the attempt has been resolved.
        return (self.armed is not None or self.active is not None or
                self.state in ("armed", "starting", "recording", "finalising", "reconciling"))

    async def _verified_stop(self):
        # Only Stop joins both native workers. A poll can report idle while the
        # song capture writer is still draining, so never use it as a barrier.
        try:
            result = await self.engine.call("stop")
        except (StudioError, OSError):
            self.engine_online = False
            raise
        self.engine_status, self.engine_online = result, True
        if result.get("mode") != "idle":
            error = StudioError("The engine did not confirm that capture stopped")
            if self.state != "reconciling":
                self._reconcile(error)
            raise error
        return result

    def _reconcile(self, error):
        self._capture_problem = str(error)
        self.armed, self.state = None, "reconciling"
        self.error = f"Capture ownership uncertain. Use Stop to verify the writer has stopped. {error}"

    def _interrupted(self, error):
        self.capture_interrupted = True
        self.error = f"Recording interrupted. Check recovery in Library. {error}"

    async def _recover_idle(self):
        # Caller must hold a confirmed Stop before touching any orphan or route.
        try:
            await self.room_exports.recover()
            if self.usb_audio.active:
                await asyncio.to_thread(self.usb_audio.restore, self.console.ip, self.console.expected)
            if self.stereo_return.active or self.click_return.active or self.click_recording.active:
                await self._restore_returns()
        except (StudioError, OSError, ValueError) as error:
            self.error = str(error)
        try:
            interrupted = await self._drive_write(self.storage.recover)
            if interrupted:
                self._interrupted(self.error or "The controller restarted before the take was saved.")
                resolved = self.interruptions.intersection(item["generation"] for item in interrupted)
                if resolved:
                    await self._save_interruptions(self.interruptions - resolved)
            if self.library.trash.exists():
                await asyncio.to_thread(self.storage.cleanup_deletions, self.library.trash)
            self.recovered = True
        except (OSError, ValueError, StudioError) as error:
            self.error = str(error)

    async def _booted_without_drive(self):
        # Retry Drive needs an idle controller when systemd could not start the
        # engine at all. A failed socket request by itself is never proof.
        if self.engine_online or not self.config.require_mount or self.storage.drive.is_mount():
            return False
        try:
            report = await self.appliance.call("recovery_status")
        except (StudioError, OSError):
            return False
        return report.get("services", {}).get("engine") in ("inactive", "failed")

    async def startup(self):
        try:
            await self._verified_stop()
        except (StudioError, OSError) as error:
            self._waiting_for_drive = await self._booted_without_drive()
            if self._waiting_for_drive:
                self.error = str(error)
            else:
                self._reconcile(error)
        else:
            await self._recover_idle()
        self.monitor_task = asyncio.create_task(self._monitor())
        await self.songs.stems.recover()
        self.sharing_task = asyncio.create_task(self._poll_sharing())
        self.health_task = asyncio.create_task(self._poll_health())
        await self._refresh_display_storage()
        self.storage_health_task = asyncio.create_task(self._poll_storage_health())
        self.backup_poll = asyncio.create_task(self._poll_backups())
        if self.console.ip:
            self.mixer_task = asyncio.create_task(self._poll_names())

    async def close(self):
        await self.songs.stems.close()
        if self.storage_health_task:
            self.storage_health_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.storage_health_task
        if self.room_exports.active:
            await self.room_exports.cancel()
        if self.usb_check_task and not self.usb_check_task.done():
            await asyncio.shield(self.usb_check_task)
        await self.room.close()
        if self.backup_poll:
            self.backup_poll.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.backup_poll
        if self.backup_task:
            self.backups.cancel.set()
            await self.backup_task
        if self.health_task:
            self.health_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.health_task
        if self.sharing_task:
            self.sharing_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.sharing_task
        if self.mixer_task:
            self.mixer_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.mixer_task
        if self.monitor_task:
            self.monitor_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.monitor_task
        async with self.lock:
            with contextlib.suppress(StudioError, OSError):
                if self.mix_drafts:
                    await self._drive_write(self._flush_mix_drafts, force=True)
            # Service shutdown is not an operator-confirmed Stop. Join the
            # writer but leave its attempt for startup recovery to report.
            # Publishing here could replace a saved take with a partial one.
            with contextlib.suppress(StudioError, OSError):
                await self._verified_stop()
                await self._restore_returns()
        if self.render_task:
            self.render_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.render_task

    def _read_display_storage(self):
        try:
            return None, self.storage.check()
        except (OSError, StudioError) as error:
            return str(error), None

    async def _drive_read(self, func, *args, **kwargs):
        # One in-flight read per Studio, including a stuck OS call. A timeout
        # never authorises a second submission behind a still-running probe.
        try:
            async with asyncio.timeout(self.drive_timeout):
                async with self._read_slot:
                    if self._pending_read and not self._pending_read.done():
                        await asyncio.wait([self._pending_read])
                    task = asyncio.create_task(asyncio.to_thread(func, *args, **kwargs))
                    self._pending_read = task
                    task.add_done_callback(lambda t: None if t.cancelled() else t.exception())
                    return await asyncio.shield(task)
        except TimeoutError as error:
            raise StudioError("Recording drive check timed out. Check the drive before retrying.", 503) from error

    async def _drive_write(self, func, *args, **kwargs):
        # Never detach a publication or attempt write on client cancellation.
        # Keep the transport lock until its real outcome is known.
        async with self._write_slot:
            task = asyncio.create_task(asyncio.to_thread(func, *args, **kwargs))
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                await task
                raise

    async def _check_drive(self, required):
        try:
            free = await self._drive_read(self.storage.check, required)
        except (OSError, StudioError) as error:
            self.display_storage = (str(error), None)
            raise
        self.display_storage = (None, free)
        return free

    async def _refresh_display_storage(self):
        if (self._read_slot.locked() or self._write_slot.locked()
                or self._pending_read and not self._pending_read.done()):
            return
        try:
            self.display_storage = await self._drive_read(self._read_display_storage)
        except StudioError as error:
            self.display_storage = (str(error), None)

    async def _poll_storage_health(self):
        while True:
            await asyncio.sleep(1)
            await self._refresh_display_storage()

    def snapshot(self, *, display=False):
        storage_error, free = self.display_storage if display else self._read_display_storage()
        return {"state": self.state, "armed": self.armed, "active": self.active,
                "capture_interrupted": self.capture_interrupted,
                "capture_protected": self.capture_protected,
                "recovery_pending": bool(self.interruptions or self.unreadable_interruptions),
                "playback_mode": self.playback_mode, "playback_generation": self.playback_generation,
                "songs": self.songs.brief(),
                "room": self.room.brief(),
                "loaded": self.loaded, "error": self.error, "engine": self.engine_status,
                "engine_online": self.engine_online, "storage_error": storage_error,
                "free_bytes": free, "sample_rate": self.config.sample_rate,
                "reserve_bytes": self.config.reserve_bytes, "health": self.health,
                "appliance": self.appliance.state,
                "backups": self.backups.status(),
                "render": self.render_status, "room_export": copy.deepcopy(self.room_exports.status),
                "mixer": self.mixer, "library_change": self.library_change,
                "routing": {**self.routing, "automatic": bool(self.console.ip)},
                "sharing": self.sharing.state, "console": self.room.console_status(),
                "stereo_return_active": self.stereo_return.active,
                "click_return_active": self.click_return.active,
                "click_recording_active": self.click_recording.active,
                "usb_check": {**self.usb_audio.result, "recovery_required": self.usb_audio.active},
                "soundcheck": {"active": self._live_candidate() is not None,
                               "return_available": self._live_candidate() is not None or self.stereo_return.active or self.click_return.active or self.click_recording.active or self.usb_audio.active or self.room_exports.routing.active,
                               "live_inputs": self.live_inputs, "transition_ms": self.transition_ms,
                               "recovery_required": bool(self.live_error or self.live_issue),
                               "error": self.live_error or self.live_issue, "loop": self.playback_loop}}

    async def _poll_health(self):
        while True:
            self.health = await asyncio.to_thread(read_health, self.config.device)
            with contextlib.suppress(StudioError):
                await self.appliance.call("status")
                if self.appliance.state.get("power") not in (None, "Unavailable"):
                    self.health["power"] = self.appliance.state["power"]
                if self.state == "maintenance" and not (self.usb_check_task and not self.usb_check_task.done()) and self.appliance.state.get("job", {}).get("state") == "failed":
                    self.state = "idle"
                    self.error = self.appliance.state["job"].get("message", "Maintenance failed")
            await asyncio.sleep(10)

    async def _poll_backups(self):
        while True:
            await self._check_backups()
            await asyncio.sleep(30)

    async def _check_backups(self):
        if self.backup_check_task is None or self.backup_check_task.done():
            self.backup_check_task = asyncio.create_task(asyncio.to_thread(self.backups.refresh))
        try:
            return await asyncio.wait_for(asyncio.shield(self.backup_check_task), 5)
        except TimeoutError:
            self.backups.availability = {"available":False, "message":"Backup storage did not respond. Check its connection", "checked_at":utcnow()}
            return self.backups.status()

    async def _backup_job(self, action, payload):
        try:
            await asyncio.to_thread(self.backups.run, action, payload)
        finally:
            async with self.lock:
                self.state = "idle"
                if action == "restore" and self.backups.job["state"] == "complete":
                    self.library_change = {"at": utcnow(), "before": {"session":"", "take":""}, "after": {"session":"", "take":""}}
                self._dispatch_render()

    def _live_candidate(self):
        if self.live_backup:
            return self.live_backup
        # Upgrade path: the previous release may already have put the console
        # in USB playback. Its verified original snapshot remains usable.
        if self.routing["mode"] == "playback" and self.routing_backup and not all(
            v for k, v in self.routing_backup["values"].items() if k.endswith("/rtnsw")
        ):
            return self.routing_backup
        return None

    async def _console_call(self, function, *args):
        try:
            result = await asyncio.to_thread(function, self.console.ip, *args)
        except RoutingFailure:
            # A write/rollback failure is uncertain: never rediscover and repeat writes.
            raise
        except OSError as error:
            self.console.offline(error)
            await self.console.recover(error)
            self.mixer["ip"] = self.console.ip
            try:
                result = await asyncio.to_thread(function, self.console.ip, *args)
            except OSError as failure:
                self.console.offline(failure)
                raise
        self.console.online(result.get("device") if isinstance(result, dict) else None)
        self.mixer["ip"] = self.console.ip
        return result

    async def _poll_sharing(self):
        while True:
            with contextlib.suppress(StudioError):
                await self.sharing.refresh()
            await asyncio.sleep(5)

    def _routing_result(self, result):
        self.routing = {**self.routing, "mode": identify(result["values"]),
                        "device": result["device"], "updated_at": utcnow(), "error": None}

    async def refresh_routing(self):
        async with self.mixer_lock:
            async with self.lock:
                self._require_idle()
                if not self.console.ip:
                    raise StudioError("Set mixer_ip to control XR18 routing")
            try:
                result = await self._console_call(read_routing)
            except (OSError, ValueError) as error:
                async with self.lock:
                    self.routing = {**self.routing, "mode": "unknown", "error": str(error)}
                raise StudioError(str(error)) from error
            async with self.lock:
                self._require_idle()
                self._routing_result(result)

    def _require_routing_resolved(self):
        if self.live_error or self.live_issue:
            raise StudioError(self.live_error or self.live_issue)

    async def _prepare_arm(self, request):
        if not self.console.ip:
            return {"device": None, "changes": [], "token": None}
        try:
            patch = await self._console_call(read_routing)
        except (OSError, ValueError) as error:
            raise StudioError(str(error)) from error
        self._routing_result(patch)
        if identify(patch["values"]) != "custom":
            return {"device": patch["device"], "changes": [], "token": None}
        changes = [{"path": p, "before": patch["values"][p], "after": v}
                   for p, v in profile("recording").items() if patch["values"][p] != v]
        now = time.monotonic()
        self.arm_reviews = {key: value for key, value in self.arm_reviews.items() if value["expires"] > now}
        if len(self.arm_reviews) >= 32:
            self.arm_reviews.pop(next(iter(self.arm_reviews)))
        token = secrets.token_urlsafe(24)
        self.arm_reviews[token] = {"request": request, "patch": patch, "ip": self.console.ip, "expires": now + 120}
        return {"device": patch["device"], "changes": changes, "token": token}

    def _arm_guard(self, payload, request):
        token = payload.get("routing_token")
        review = self.arm_reviews.pop(token, None) if isinstance(token, str) else None
        if token is not None and (
                payload.get("confirmed") is not True or not review or review["expires"] <= time.monotonic()
                or review["request"] != request or review["ip"] != self.console.ip):
            raise StudioError("Recording selection or console changed. Review the patch again before arming.")

        def verify(before):
            if review:
                patch = review["patch"]
                if (review["ip"] != self.console.ip or review["expires"] <= time.monotonic()
                        or before["device"] != patch["device"] or before["values"] != patch["values"]):
                    raise StudioError("The mixer patch changed. Review it again before arming.")
            elif identify(before["values"]) == "custom":
                raise StudioError("Review and confirm the custom mixer patch before arming.")
        return verify

    async def set_routing(self, mode):
        async with self.mixer_lock, self.lock:
            return await self._set_routing_locked(mode)

    async def _set_routing_locked(self, mode, *, resume=False, dispatch=True, exporting=False, arm_guard=None):
        self._require_routing_resolved()
        if self.stereo_return.active or self.click_return.active or self.click_recording.active:
            raise StudioError("Stop stereo playback or use Return Live before changing input routing")
        if mode not in ("recording", "playback", "restore"):
            raise StudioError("Choose recording, playback or restore routing", 400)
        # Same lock order as label/status polling. Routing is only changed while
        # idle; the transport lock serialises browsers for the entire transaction.
        previous_state = self.state
        if not ((resume and previous_state == "paused") or (exporting and previous_state == "exporting")):
            self._require_idle()
        if not self.console.ip:
            raise StudioError("Set mixer_ip to control XR18 routing")
        if self.routing_backup_error:
            raise StudioError(f"Repair the routing backup before switching: {self.routing_backup_error}")
        backup = self.routing_backup
        if mode == "restore" and not backup:
            raise StudioError("No saved routing to restore")
        target = backup["values"] if mode == "restore" else profile(mode)

        def save_before(before):
            if arm_guard:
                arm_guard(before)
            if mode == "playback":
                if self.live_backup is None:
                    live = before
                    switches = [v for k, v in before["values"].items() if k.endswith("/rtnsw")]
                    if all(switches):
                        live = self.routing_backup
                        if not live or all(v for k, v in live["values"].items() if k.endswith("/rtnsw")):
                            raise ValueError("Set live input routing in X AIR before entering soundcheck")
                    if live["device"] != before["device"]:
                        raise ValueError("Saved live routing belongs to a different mixer")
                    atomic_json(self.live_path, live)
                    self.live_backup = copy.deepcopy(live)
                if self.live_backup["device"] != before["device"]:
                    raise ValueError("Saved live routing belongs to a different mixer")
                if self.live_inputs:
                    target.update(hybrid_profile(self.live_inputs, self.live_backup["values"]))
            if self.routing_backup is None:
                value = {**before, "ip": self.console.ip, "saved_at": utcnow()}
                # systemd creates the state directory; no recording-drive writes.
                atomic_json(self.config.routing_backup, value)
                self.routing_backup = value
            if mode == "playback" and not dispatch:
                # Soundcheck owns selectors. USB sends may belong to another recorder.
                target.update({p: v for p, v in before["values"].items() if p not in INPUT_SELECTORS})
                return INPUT_SELECTORS

        self.state = "routing"
        worker = asyncio.create_task(self._console_call(
            apply_routing, target, save_before,
            backup["device"] if backup else self.console.expected))
        try:
            # Finish verification/rollback even if the requesting browser leaves.
            try:
                result = await asyncio.shield(worker)
            except asyncio.CancelledError:
                result = await worker
                self._routing_result(result)
                if mode == "playback" and not dispatch and self.live_backup:
                    self.live_issue = "Soundcheck was interrupted. Check routing and use Return Live."
                raise
            self._routing_result(result)
            if mode in ("recording", "restore") and self.live_backup:
                await asyncio.to_thread(atomic_json, self.live_path, None)
                self.live_backup = None
                self.live_inputs = []
            if mode == "restore":
                await asyncio.to_thread(atomic_json, self.config.routing_backup, None)
                self.routing_backup = None
        except (OSError, ValueError) as error:
            if mode == "playback" and self.live_backup:
                self.live_issue = f"Input switch unconfirmed. Check routing and use Return Live. {error}"
            self.routing = {**self.routing, "mode": "unknown", "error": str(error)}
            raise StudioError(str(error)) from error
        finally:
            self.routing["backup_available"] = self.routing_backup is not None
            self.state = previous_state
            if dispatch:
                self._dispatch_render()
        return self.snapshot(display=True) if dispatch else target

    async def _return_live(self, *, expected=None):
        if self.state not in ("idle", "playing", "paused"):
            raise StudioError("Stop recording or disarm before returning live")
        if self.live_error:
            raise StudioError(self.live_error)
        candidate = self._live_candidate()
        if not (candidate or self.stereo_return.active or self.click_return.active or self.click_recording.active):
            raise StudioError("No saved live routing. Check routing in X AIR.")
        try:
            if candidate and not self.live_backup:
                atomic_json(self.live_path, candidate)
                self.live_backup = copy.deepcopy(candidate)
            await self._verified_stop()
            self.state = "idle"
            await self._restore_returns()
            if candidate:
                self.state = "routing"
                target = dict(candidate["values"])

                def guard(before):
                    if before["device"] != candidate["device"]:
                        raise RoutingFailure("Saved inputs belong to a different mixer")
                    # Compare against the fresh snapshot in the write transaction,
                    # not an earlier read which may already be out of date.
                    values = before["values"]
                    # Automatic rollback requires the exact switch we verified.
                    # A manual retry may also encounter a partly restored patch.
                    if expected is not None:
                        if any(values[p] != expected[p] for p in INPUT_SELECTORS):
                            raise RoutingFailure("Input selectors changed since switching to USB")
                    else:
                        playback = profile("playback")
                        if any(values[p] not in (target[p], playback[p]) for p in INPUT_SELECTORS):
                            raise RoutingFailure("An input source changed. Check the custom patch in X AIR.")
                    target.update({p: v for p, v in values.items() if p not in INPUT_SELECTORS})
                    return INPUT_SELECTORS

                result = await self._console_call(apply_routing, target, guard, candidate["device"])
                self._routing_result(result)
                atomic_json(self.live_path, None)
                self.live_backup = None
                self.live_inputs = []
            self.live_issue = self.error = None
        except (OSError, ValueError, StudioError) as error:
            self.routing.update(mode="unknown", error=str(error))
            self.live_issue = f"Live inputs unconfirmed. Check the desk and retry Return Live. {error}"
            raise StudioError(self.live_issue) from error
        finally:
            if self.state == "routing":
                self.state = "idle"

    def _playback_tracks(self, mode, manifest):
        valid_channels(manifest.get("channels"))
        if mode == "stereo":
            path = self.preview_path(**self.loaded, filename="mix.wav")
            tracks = [{"path": str(path), "outputs": [17, 18]}]
        else:
            directory = self.storage.generation(**self.loaded, manifest=manifest)
            tracks = [{"path": str(directory / track_filename(c)), "outputs": [c["input"]]}
                      for c in manifest["channels"]]
        for track in tracks:
            self.storage.safe(Path(track["path"]))
        verify_playback_tracks(tracks, manifest)
        return tracks

    async def _start_playback(self, mode, manifest, requested_live, **options):
        resume = self.state == "paused"
        expected = None
        if self.console.ip:
            if mode in ("audition", "stereo"):
                if self._live_candidate():
                    raise StudioError("Use Return Live to finish Soundcheck before starting the Main LR mix")
                await self._stereo_operation(self.stereo_return.prepare)
            else:
                previous_live = self.live_inputs
                self.live_inputs = requested_live
                try:
                    if resume and self.click_return.active:
                        await self._click_operation(self.click_return.restore)
                    expected = await self._set_routing_locked("playback", resume=resume, dispatch=False)
                except BaseException:
                    self.live_inputs = previous_live
                    raise
        try:
            if (expected and manifest.get("song_run_id") and
                    {17, 18} <= {c["input"] for c in manifest["channels"]} and
                    not {17, 18}.intersection(requested_live)):
                await self._click_operation(self.click_return.prepare)
            reply = await self.engine.call("resume" if resume else "play", **options)
            if reply.get("error") or reply.get("mode") != "playing":
                raise StudioError(reply.get("error") or "The audio engine did not confirm playback")
        except BaseException:
            # Keep the original playback failure. If any guard or readback fails,
            # the separate recovery warning and durable original must survive it.
            if expected or self.stereo_return.active:
                with contextlib.suppress(StudioError):
                    await self._return_live(expected=expected)
            else:
                await self._verified_stop()
                self.state = "idle"
            raise
        self.state, self.error = "playing", None

    async def _stereo_operation(self, operation):
        return await self._return_operation(self.stereo_return, operation)

    async def _click_operation(self, operation):
        return await self._return_operation(self.click_return, operation)

    async def _return_operation(self, route, operation):
        previous = self.state
        self.state = "routing"
        async def work():
            async with self.room.lock:
                if not route.active or route is self.click_return:
                    for dest, room in self.room.rooms.items():
                        if room.get("dirty") and room.get("ready"):
                            await self.room.verify(dest,room)
                            await self.room.save_async(room,"Complete room gesture before USB playback")
                self.room.suspend()
                return await self._console_call(operation, self.console.expected)
        worker = asyncio.create_task(work())
        try:
            try:
                await asyncio.shield(worker)
            except asyncio.CancelledError:
                await worker
                raise
        except (OSError,ValueError) as error:
            self.error = str(error)
            raise StudioError(str(error)) from error
        finally:
            self.state = previous

    async def _restore_returns(self):
        if self.click_recording.active:
            await self._return_operation(self.click_recording, self.click_recording.restore)
        if self.click_return.active:
            await self._click_operation(self.click_return.restore)
        if self.stereo_return.active:
            await self._stereo_operation(self.stereo_return.restore)

    async def refresh_names(self):
        # Network waits run outside the transport lock and outside the audio engine.
        async with self.lock:
            self._require_idle()
            if not self.console.ip:
                raise StudioError("Set mixer_ip in the studio configuration to sync XR18 names")
        try:
            channels = await self._console_call(read_names)
        except OSError as error:
            async with self.lock:
                self.mixer = {**self.mixer, "error": str(error)}
            raise StudioError(str(error)) from error
        async with self.lock:
            # A browser may have armed while the network read was in flight.
            self._require_idle()
            self.mixer = {**self.mixer, "channels": channels, "updated_at": utcnow(), "error": None}

    async def _poll_names(self):
        metadata_due = 0
        while True:
            now = time.monotonic()
            if now >= self.console.next_attempt and not self.mixer_lock.locked():
                # Room verifies its own identity while in use. Keep a separate
                # read-only heartbeat even when the audio engine is recording.
                status = self.room.console_status()
                if status["state"] != "online" or status["last_read_age_ms"] >= 1000:
                    async with self.mixer_lock:
                        with contextlib.suppress(OSError, ValueError):
                            await self._console_call(read_identity)
                if now >= metadata_due and self.state == "idle" and now >= self.console.next_attempt:
                    for refresh in (self.refresh_names, self.refresh_routing):
                        with contextlib.suppress(StudioError):
                            await refresh()
                        if self.console.next_attempt > now: break
                    metadata_due = now + 10
            await asyncio.sleep(1)

    def _require_idle(self):
        if self.state != "idle":
            raise StudioError("Stop or disarm before changing the recording destination")
        if self.render_task and not self.render_task.done():
            raise StudioError("Wait for the stereo preview to finish")
        if self.click_return.active or self.click_recording.active:
            raise StudioError("Use Return Live to restore the Aux click return before continuing")
        if self.usb_audio.active:
            raise StudioError("Use Return Live to recover the USB audio check before continuing")

    async def _run_usb_check(self):
        async with self.mixer_lock, self.lock, self.room.lock:
            report = None
            problem = None
            try:
                for dest, room in self.room.rooms.items():
                    if room.get("dirty") and room.get("ready"):
                        await self.room.verify(dest, room)
                        await self.room.save_async(room, "Complete room gesture before USB check")
                self.room.suspend()
                self.usb_audio.result = {"state": "running", "message": "Preparing USB loopback…"}
                device = await asyncio.to_thread(self.usb_audio.prepare, self.console.ip, self.console.expected)
                self.usb_audio.result.update(message="Checking audio through the XR18…", device=device)
                report = await measure_usb_audio(self.engine, self.config.device, self.config.sample_rate,
                                                 self.config.routing_backup.parent)
                self.usb_audio.result.update(message="Restoring console routing…")
            except Exception as error:
                problem = str(error) or "USB audio check could not finish. Check the console connection and try again."
            finally:
                try:
                    await asyncio.to_thread(self.usb_audio.restore, self.console.ip, self.console.expected)
                except (OSError, ValueError) as error:
                    problem = f"USB check routing recovery failed: {error}. Use Return Live."
                self.state = "idle"
                self.room.suspend()
            passed = report is not None and report.get("ok") and not problem
            self.usb_audio.result = {"state": "passed" if passed else "failed", "checked_at": utcnow(),
                "message": "USB audio passed. Console routing restored." if passed else problem or
                    "USB audio did not match the test signal. Stop playback, power-cycle the XR18 and check again.",
                **({"details": report} if report else {})}

    def _space(self, channels):
        return self.config.reserve_bytes + len(channels) * self.config.sample_rate * 3 * 60 * self.config.minimum_minutes

    async def _song_recording_destination(self, payload, song, run_id, count_in):
        """Validate a new take before changing routing or starting any audio."""
        from .storage import component
        if not isinstance(payload, dict) or payload.get('mode', 'new') != 'new':
            raise StudioError('Record song from beginning creates a new take.', 400)
        channels = valid_channels(payload.get('channels'))
        channels = [c for c in channels if c['input'] < 17] + [
            {'input': 17, 'name': 'Click + cues L'}, {'input': 18, 'name': 'Click + cues R'}]
        session = component(payload.get('session'))
        await self._check_drive(self._space(channels))
        if not self.recovered:
            await self._drive_write(self.storage.recover)
            self.recovered = True
        return {'mode': 'new', 'session': session, 'take': await self._drive_read(self.storage.next_take, session),
                'channels': channels, 'sample_rate': self.config.sample_rate, 'song_run_id': run_id,
                'song': {'id': song['id'], 'title': song['title'], 'recorded_click_channels': [17, 18],
                         'start_mode': 'from_beginning', 'count_in_bars': count_in}}

    async def command(self, command, payload):
        if self.state == "reconciling" and command not in ("stop", "room", "input-settings", "library", "trash"):
            raise StudioError(self.error)
        if command == "room-export":
            action = payload.get("action","list")
            if action == "start": return await self.room_exports.start(payload)
            if action == "cancel": return await self.room_exports.cancel(payload.get("id"))
            if action == "list": return self.room_exports.listing(payload)
            raise StudioError("Unknown Room export action",400)
        if self.room_exports.active:
            if command in ("stop","return-live"):
                await self.room_exports.cancel()
                if command == "stop": return self.snapshot(display=True)
            elif command not in ("room","input-settings"):
                raise StudioError("Finish or cancel the Main LR export first.")
        if command == "songs":
            worker = asyncio.create_task(self.songs.command(payload))
            try:
                return await asyncio.shield(worker)
            except asyncio.CancelledError:
                await worker
                raise
        if self.room_exports.routing.active and command in ("arm","prepare-arm","play","routing","console","usb-check"):
            raise StudioError("Use Return Live to recover Main LR export routing first.")
        if command == "input-settings":
            return await input_settings(self.room, payload)
        if command == "room":
            return await self.room.command(payload)
        if command in ("arm", "play", "return-live", "routing", "console", "appliance") and not (
            command == "play" and payload.get("mode", self.playback_mode if self.state == "paused" else "multitrack") in ("audition", "stereo")
        ):
            self.room.suspend()
        if command == "backup-destinations":
            self._require_idle()
            # Never take the transport lock for a potentially slow network
            # mount. Concurrent requests share a single outstanding worker.
            if self.backup_scan is None or self.backup_scan.done():
                self.backup_scan = asyncio.create_task(asyncio.to_thread(self.backups.destinations))
            try:
                result = await asyncio.wait_for(asyncio.shield(self.backup_scan), timeout=5)
            except TimeoutError:
                raise StudioError("Storage discovery timed out. Check the drives and refresh.") from None
            self._require_idle()
            return result
        if command == "backup-check":
            return await self._check_backups()
        if command == "backup-cancel":
            self.backups.cancel.set()
            return self.backups.status()
        if self.state == "backing-up":
            raise StudioError("Wait for the backup operation to finish, or cancel it in Setup")
        if self.state == "maintenance":
            raise StudioError("Maintenance is in progress; wait for the recorder to reconnect")
        if command == "clock":
            requested_ns = time.monotonic_ns()
            if payload.get("confirmed") is not True or type(payload.get("unix_ms")) is not int:
                raise StudioError("Review and confirm this device's date and time", 400)
            async def update_clock():
                async with self.lock:
                    self._require_idle()
                    if self.render_request or self.storage.pins:
                        raise StudioError("Wait for rendering and downloads before setting the clock")
                    if self._live_candidate() or self.stereo_return.active:
                        raise StudioError("Use Return Live before setting the clock")
                    self.state = "maintenance"
                    try:
                        await self.appliance.call("clock", unix_ms=payload["unix_ms"], requested_ns=requested_ns)
                    finally:
                        self.state = "idle"
                    return self.snapshot(display=True)
            operation = asyncio.create_task(update_clock())
            try:
                return await asyncio.shield(operation)
            except asyncio.CancelledError:
                await operation
                raise
        if command == "appliance":
            async with self.lock:
                self._require_idle()
                if self._sharing_change.locked() or self.personal_mixes.writing:
                    raise StudioError("Wait for sharing or member profile changes before maintenance")
                if self.render_request or self.storage.pins:
                    raise StudioError("Wait for rendering and downloads before maintenance")
                action = payload.get("action")
                if action not in ("restart", "shutdown", "eject", "update", "rollback") or payload.get("confirmed") is not True:
                    raise StudioError("Review and confirm the appliance action", 400)
                if self._live_candidate() or self.stereo_return.active:
                    raise StudioError("Use Return Live before appliance maintenance")
                if action in ("update", "rollback"):
                    releases = Path(self.config.engine).parent.parent / "releases"
                    if releases.is_dir():
                        target = payload.get("release", "")
                        if action == "rollback":
                            target = (await self.appliance.call("status")).get("previous", "")
                        if isinstance(target, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", target):
                            from .stem_storage import check_legacy_release
                            await asyncio.to_thread(check_legacy_release, self.storage, releases / target)
                self.state = "maintenance"
                operation = asyncio.create_task(self.appliance.call(action, release=payload.get("release", "")))
                try:
                    return await asyncio.shield(operation)
                except asyncio.CancelledError:
                    try:
                        await operation
                    except BaseException:
                        self.state = "idle"
                        raise
                    raise
                except BaseException:
                    self.state = "idle"
                    raise
        if command == "diagnostics":
            async with self.mixer_lock, self.lock:
                self._require_idle()
                checks = []
                for name, function in (("Recording drive", lambda: asyncio.to_thread(self.storage.check)),
                                       ("USB audio", lambda: self.engine.call("probe", rate=self.config.sample_rate, direction="capture")),
                                       ("Console routing", lambda: self._console_call(read_routing))):
                    try:
                        await function()
                        checks.append({"name": name, "ok": True, "message": "Passed"})
                    except (StudioError, OSError, ValueError) as error:
                        checks.append({"name": name, "ok": False, "message": str(error)})
                with contextlib.suppress(StudioError):
                    await self.appliance.call("status")
                return {"checks": checks, "health": self.health, "appliance": self.appliance.state}
        if command == "return-live":
            # Complete the restoration even if the browser drops the request.
            async def restore():
                async with self.mixer_lock, self.lock:
                    if self.room_exports.routing.active:
                        await self.room_exports.recover()
                    if self.usb_audio.active:
                        await asyncio.to_thread(self.usb_audio.restore, self.console.ip, self.console.expected)
                        self.usb_audio.result = {"state": "failed", "message": "Previous USB check settings restored. Run Check USB audio again."}
                        if not self._live_candidate() and not self.stereo_return.active:
                            self.error = None
                            return self.snapshot(display=True)
                    await self._return_live()
                    return self.snapshot(display=True)
            worker = asyncio.create_task(restore())
            try:
                return await asyncio.shield(worker)
            except asyncio.CancelledError:
                await worker
                raise
        if command == "usb-check":
            async with self.lock:
                self._require_idle()
                if self.render_request or self.storage.pins:
                    raise StudioError("Wait for rendering and downloads before checking USB audio")
                if self._live_candidate() or self.stereo_return.active:
                    raise StudioError("Use Return Live before checking USB audio")
                if not self.console.ip or self.console.state.get("state") != "online":
                    raise StudioError("Connect the XR18 before checking USB audio")
                engine = await self.engine.call("status")
                if engine.get("mode") != "idle":
                    raise StudioError("Stop the audio engine before checking USB audio")
                if engine.get("simulated"):
                    self.usb_audio.result = {"state": "simulated", "message": "Demo mode: no physical USB audio was tested."}
                    return self.snapshot(display=True)
                self.state = "maintenance"
                self.usb_audio.result = {"state": "running", "message": "Preparing USB loopback…"}
                self.usb_check_task = asyncio.create_task(self._run_usb_check())
            return self.snapshot(display=True)
        if command == "console":
            async with self.mixer_lock, self.lock:
                self._require_idle()
                hint = payload.get("ip")
                if hint is not None and not isinstance(hint, str):
                    raise StudioError("Enter a valid mixer IPv4 address", 400)
                try:
                    await self.console.recover(hint=hint or None, force=True)
                    self.mixer["ip"] = self.console.ip
                    self._routing_result(await self._console_call(read_routing))
                    self.mixer.update(channels=await self._console_call(read_names), updated_at=utcnow(), error=None, enabled=True)
                    if not self.mixer_task:
                        self.mixer_task = asyncio.create_task(self._poll_names())
                except (OSError, ValueError) as error:
                    raise StudioError(str(error)) from error
                return self.snapshot(display=True)
        if command == "sharing":
            async def change_sharing():
                async with self._sharing_change:
                    async with self.lock:
                        if self.state in ("maintenance", "backing-up", "reconciling"):
                            raise StudioError("Wait for the current operation before changing sharing")
                    # Samba may be waiting for the LAN. Never hold up Stop.
                    await self.sharing.set_enabled(payload.get("enabled"))
                return self.snapshot(display=True)

            operation = asyncio.create_task(change_sharing())
            try:
                return await asyncio.shield(operation)
            except asyncio.CancelledError:
                await operation
                raise
        if command == "routing":
            return await self.set_routing(payload.get("mode"))
        if command == "refresh-routing":
            await self.refresh_routing()
            return self.snapshot(display=True)
        if command == "refresh-names":
            await self.refresh_names()
            return self.snapshot(display=True)
        if command in ("prepare-arm", "arm", "play"):
            # One transaction includes validation, mixer verification and engine
            # startup. Another browser cannot change routing between these steps.
            async with self.mixer_lock, self.lock:
                self._require_routing_resolved()
                result = await self._command(command, payload)
                return result if result is not None else self.snapshot(display=True)
        async def serial():
            async with self.lock:
                if self.state == "maintenance":
                    raise StudioError("Wait for maintenance to finish")
                if not self.capture_protected or command not in ("library", "trash", "waveform", "render"):
                    result = await self._command(command, payload)
                    return result if result is not None else self.snapshot(display=True)
                # Capture already excludes library edits. Read without blocking
                # Stop, and discard the result if the take changed underneath it.
                state, active, armed = self.state, self.active, self.armed
                if command in ("waveform", "render") and state not in ("armed", "recording"):
                    raise StudioError("Wait for recording to finish before checking previews")
            # One background lookup. Never occupy the free-space probe slot.
            async with self._catalog_slot:
                if self.state != state or self.active is not active or self.armed is not armed:
                    raise StudioError("Recording changed. Refresh the library and try again.")
                if command == "library":
                    result = await asyncio.to_thread(self.library.catalog)
                elif command == "trash":
                    result = await asyncio.to_thread(self.library.trash_list)
                elif command == "waveform":
                    *_, result = await asyncio.to_thread(self._waveform_cache, payload)
                else:
                    result = await asyncio.to_thread(self.storage.manifest, payload.get("session"), payload.get("take"))
            async with self.lock:
                if self.state != state or self.active is not active or self.armed is not armed:
                    raise StudioError("Recording changed. Refresh the library and try again.")
                if command == "render":
                    self._queue_render(payload, result)
                    return self.snapshot(display=True)
                if command == "waveform" and result is None:
                    raise StudioError("Stop or disarm before generating a waveform")
                return result
        worker = asyncio.create_task(serial())
        try:
            return await asyncio.shield(worker)
        except asyncio.CancelledError:
            # In particular, a disk recovery thread must retain the transport
            # lock until it finishes, even when the requesting browser leaves.
            await worker
            raise

    async def _command(self, command, payload):
        if self.state == "reconciling" and command not in ("stop", "library", "trash"):
            raise StudioError(self.error)
        if command == 'stop' and self.song_running and payload.get('run_id') != self.songs.session['run_id']:
            raise StudioError('This Stop command belongs to another song run. Refresh before stopping.')
        if self.state == "backing-up":
            raise StudioError("Wait for the backup operation to finish, or cancel it in Setup")
        if command in ("backup-settings", "backup-check", "backup-list", "backup"):
            self._require_idle()
            if command == "backup-check":
                return await asyncio.to_thread(self.backups.refresh)
            if command == "backup-settings":
                return await asyncio.to_thread(self.backups.configure, payload.get("path"), payload.get("enabled"),
                                               token=payload.get("token"), revision=payload.get("revision"))
            if command == "backup-list":
                return {"snapshots": await asyncio.to_thread(self.backups.list)}
            if not self.backups.settings["enabled"]:
                raise StudioError("Enable backups in Setup first")
            if self.render_request or self.storage.pins:
                raise StudioError("Wait for rendering and downloads before a backup operation")
            action = payload.get("action")
            if action not in ("create", "create-state", "verify", "restore"):
                raise StudioError("Unknown backup action", 400)
            if action == "restore" and payload.get("confirmed") is not True:
                raise StudioError("Confirm restoring a new copy", 400)
            await asyncio.to_thread(self.backups.destination)
            if self.personal_mixes.writing:
                raise StudioError("Wait for member profile changes before backup")
            self.backups.cancel.clear()
            self.backups.job = {"state":"running", "action":action, "message":"Preparing backup operation"}
            self.state = "backing-up"
            self.backup_task = asyncio.create_task(self._backup_job(action, payload))
            return self.backups.status()
        if command == "shows":
            if payload.get("action", "read") == "read":
                return self.shows.read()
            if self.state not in ("idle", "playing", "paused"):
                raise StudioError("Stop recording before editing show checklists")
            return self.shows.save(payload.get("shows"), payload.get("revision"), payload.get("action", "save"))
        if command == "show-section":
            self._require_idle()
            target = payload.get("target", {})
            manifest = self.storage.manifest(target.get("session"), target.get("take"))
            if target.get("generation") != manifest["generation"]:
                raise StudioError("This recording has been replaced. Update the checklist section before opening it")
            loop = self._valid_loop({"enabled": True, "start": target.get("start"), "end": target.get("end")}, manifest["frames"] / manifest["sample_rate"])
            self.loaded = {"session": manifest["session"], "take": manifest["take"]}
            return {"selection": self.loaded, "loop": loop}
        if command == "rescan":
            self._require_idle()
            if self.armed or self.active or self.render_request or self.storage.pins:
                raise StudioError("Wait for recording, rendering and downloads before rescanning")
            await self._check_drive(self.config.reserve_bytes)
            # A stale HTTP idle flag cannot authorize stopping another capture.
            # Status rejects a live writer. Stop joins workers under the same lock.
            try:
                observed = await self.engine.call("status")
                if observed.get("mode") != "idle" or observed.get("song_recording"):
                    raise StudioError("Wait for the audio engine to stop before rescanning")
                await self._verified_stop()
            except OSError as error:
                raise StudioError("Audio engine unavailable. Retry after it reconnects.", 503) from error
            self.state = "recovering"
            try:
                count, pending = await self._drive_write(self.storage.rescan_interruptions, self.interruptions)
                if count:
                    self._interrupted("Review the recovered attempts before recording again.")
                if pending != self.interruptions:
                    await self._save_interruptions(pending)
                if self.unreadable_interruptions:
                    raise StudioError("Cannot verify the system recovery list. Keep the drive and inspect the attempts.", 503)
                return {"recovered": count, "pending": len(pending)}
            finally:
                self.state = "idle"
        if command in ("library", "recovery-info", "trash", "playlists"):
            if command == "library":
                return await asyncio.to_thread(self.library.catalog)
            if command == "trash":
                return await asyncio.to_thread(self.library.trash_list)
            if command == "playlists":
                self._require_idle()
                return self.library.save_playlists(payload.get("playlists"), payload.get("revision"), payload.get("action", "save"))
            self._require_idle()
            return await asyncio.to_thread(self.library.recovery_info, payload.get("session"), payload.get("take"), payload.get("generation"))
        elif command in ("restore-trash", "recover-take", "resolve-commit", "prepare-purge", "purge"):
            self._require_idle()
            if self.render_request:
                raise StudioError("Wait for queued rendering before changing the library")
            if self.interruptions and command in ("prepare-purge", "purge"):
                await asyncio.to_thread(self._guard_recovery_removal, payload, trashed=True)
            if command == "restore-trash":
                result = await asyncio.to_thread(self.library.restore, payload.get("id"))
            elif command in ("recover-take", "resolve-commit"):
                if payload.get("confirmed") is not True:
                    raise StudioError("Review and confirm the recovery action", 400)
                self.state = "recovering"
                try:
                    args = payload.get("session"), payload.get("take"), payload.get("generation")
                    if command == "resolve-commit":
                        transaction = payload.get("transaction")
                        result = await asyncio.to_thread(self.storage.resolve_commit, *args, transaction)
                        if transaction in self.interruptions and await self._drive_write(
                                self.storage.verified_resolution, args[0], args[1], transaction):
                            try:
                                await self._save_interruptions(self.interruptions - {transaction})
                            except StudioError as error:
                                # The recording selection is already durable. Rescan can retry cleanup.
                                self.error = str(error)
                    else:
                        result = await asyncio.to_thread(self.library.recover_copy, *args)
                finally:
                    self.state = "idle"
            elif command == "prepare-purge":
                result = await asyncio.to_thread(self.library.purge_summary, payload.get("id"))
                token = secrets.token_urlsafe(24)
                self.delete_requests = {k: v for k, v in self.delete_requests.items() if time.monotonic() - v["time"] < 300}
                if len(self.delete_requests) >= 64:
                    self.delete_requests.pop(next(iter(self.delete_requests)))
                self.delete_requests[token] = {**result, "time": time.monotonic(), "operation": "purge"}
                return {k: v for k, v in {**result, "token": token}.items() if k != "fingerprint"}
            else:
                token = payload.get("token")
                prepared = self.delete_requests.get(token) if isinstance(token, str) else None
                if payload.get("confirmed") is not True or not prepared or prepared.get("operation") != "purge" or prepared.get("id") != payload.get("id") or time.monotonic() - prepared["time"] >= 300:
                    raise StudioError("Review and confirm permanent deletion", 400)
                result = await asyncio.to_thread(self.library.purge, payload["id"], prepared["fingerprint"])
                self.delete_requests.pop(token, None)
            self.library_change = {"at": utcnow(), "before": {"session": "", "take": ""}, "after": {"session": "", "take": ""}}
            return result
        elif command == "clear-meters":
            return await self.engine.call("clear-meters")
        elif command == "edit-take-audio":
            self._require_idle()
            if self.render_request:
                raise StudioError("Wait for queued rendering before editing take audio")
            self.state = "editing-audio"
            try:
                result = await asyncio.to_thread(self.library.edit_copy, payload.get("session"), payload.get("take"),
                                                 payload.get("generation"), payload.get("operation"),
                                                 payload.get("start_frame"), payload.get("end_frame"))
                self.library_change = {"at": utcnow(), "before": {"session": "", "take": ""}, "after": {"session": "", "take": ""}}
                return self.take_detail(result["session"], result["take"])
            finally:
                self.state = "idle"
        elif command == "transition":
            value = payload.get("milliseconds")
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 20:
                raise StudioError("Transition fade must be 0–20 milliseconds", 400)
            if self.state not in ("idle", "playing", "paused"):
                raise StudioError("Stop recording before changing soundcheck options")
            await self.engine.call("transition", milliseconds=value)
            self.transition_ms = value
        elif command == "annotations":
            if self.state not in ("idle", "playing", "paused"):
                raise StudioError("Stop recording before editing take markers")
            manifest = self.storage.manifest(payload.get("session"), payload.get("take"))
            directory = self.storage.generation(manifest["session"], manifest["take"], manifest)
            if payload.get("generation") != manifest["generation"]:
                raise EditConflict()
            value = payload.get("annotations", {})
            document = annotations_document(self.storage, directory)
            revision = payload.get("revision", value.get("revision"))
            if payload.get("action", "save") != "save":
                document.change(revision, action=payload["action"])
                return annotation_view(document)
            markers = value.get("markers", [])
            if not isinstance(markers, list) or len(markers) > 200:
                raise StudioError("Use up to 200 markers", 400)
            duration = manifest["frames"] / manifest["sample_rate"]
            for marker in markers:
                if not isinstance(marker, dict) or not isinstance(marker.get("name"), str) or not 1 <= len(marker["name"]) <= 80:
                    raise StudioError("Markers need a name of 1–80 characters", 400)
                n = marker.get("seconds")
                if type(n) not in (int, float) or not math.isfinite(n) or not 0 <= n <= duration:
                    raise StudioError("Marker lies outside the take", 400)
                if "end_seconds" in marker:
                    end = marker["end_seconds"]
                    if type(end) not in (int, float) or not math.isfinite(end) or not n < end <= duration:
                        raise StudioError("Marker end must be after its start and within the take", 400)
            notes, favourite = value.get("notes", ""), value.get("favourite", False)
            if not isinstance(notes, str) or len(notes) > 10000 or type(favourite) is not bool:
                raise StudioError("Invalid take notes", 400)
            tags = value.get("tags", [])
            if not isinstance(tags, list) or len(tags) > 20 or any(not isinstance(t, str) or not 1 <= len(t.strip()) <= 40 for t in tags):
                raise StudioError("Use up to 20 tags, each 1–40 characters", 400)
            value = {"markers": sorted(markers, key=lambda m: m["seconds"]), "notes": notes, "favourite": favourite, "tags": list(dict.fromkeys(t.strip() for t in tags))}
            document.change(revision, value, label="Sections & take notes")
            return annotation_view(document)
        elif command == "waveform":
            manifest, directory, cache, value = await self._drive_read(self._waveform_cache, payload)
            if value is not None:
                return value
            self._require_idle()
            process = None
            self.state = "analysing"
            try:
                job = {"tracks": [{"input": c["input"], "path": str(self.storage.safe(directory / track_filename(c)))} for c in manifest["channels"]]}
                path = self.storage.safe(directory / "waveform-job.json")
                atomic_json(path, job)
                process = await asyncio.create_subprocess_exec(self.config.engine, "--waveform", str(path), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                stdout, stderr = await process.communicate()
                if process.returncode:
                    raise StudioError(stderr.decode(errors="replace")[-1000:] or "Waveform generation failed")
                value = {**json.loads(stdout), "generation": manifest["generation"]}
                atomic_json(cache, value)
                return value
            finally:
                if process and process.returncode is None:
                    process.kill()
                    await process.wait()
                self.state = "idle"
        elif command in ("prepare-arm", "arm"):
            # The standard USB profile can mask a custom live input patch.
            # Reveal that patch before review, while the exact original is still saved.
            if self.live_backup and identify(self.live_backup["values"]) == "custom":
                raise StudioError("Use Return Live to review the saved custom mixer patch before arming.")
            with_click = payload.get('record_click') is True
            if with_click and (command == "prepare-arm" or "routing_token" in payload):
                raise StudioError("A recording patch approval cannot be used for a click run")
            if with_click:
                if (self.state != 'songs' or self.armed or not self.songs.session or
                    self.songs.session.get('capture') or self.songs.session.get('preview') or
                    payload.get('run_id') != self.songs.session['run_id']):
                    raise StudioError('Start a song, then arm recording with its active click run.')
            else:
                self._require_idle()
            mode = payload.get("mode")
            if mode not in ("new", "overwrite"):
                raise StudioError("Choose new or overwrite", 400)
            channels = valid_channels(payload.get("channels"))
            if payload.get("sync_names") is True and self.mixer["channels"]:
                names = {c["input"]: c["name"] for c in self.mixer["channels"]}
                channels = [{**c, "name": names[c["input"]]} for c in channels]
            if with_click:
                channels = [c for c in channels if c['input'] < 17] + [
                    {'input': 17, 'name': 'Click + cues L'}, {'input': 18, 'name': 'Click + cues R'}]
            from .storage import component
            session = component(payload.get("session"))
            await self._check_drive(self._space(channels))
            if command == "arm" and not self.recovered:
                await self._drive_write(self.storage.recover)
                self.recovered = True
            generation = None
            if mode == "overwrite":
                take = payload.get("take")
                generation = (await self._drive_read(self.storage.manifest, session, take))["generation"]
            else:
                take = await self._drive_read(self.storage.next_take, session)
            if with_click:
                await self._return_operation(self.click_recording, self.click_recording.prepare)
            else:
                # Bind both the browser choice and its resolved take, generation and synced names.
                request = {k: v for k, v in payload.items() if k not in ("confirmed", "routing_token")}
                intent = (copy.deepcopy(request), take, generation, channels)
                if command == "prepare-arm":
                    return await self._prepare_arm(intent)
                guard = self._arm_guard(payload, intent)
                if self.console.ip:
                    await self._set_routing_locked("recording", dispatch=False, arm_guard=guard)
                await self.engine.call("monitor", rate=self.config.sample_rate)
            self.armed = {"mode": mode, "session": session, "take": take,
                          "channels": channels, "sample_rate": self.config.sample_rate}
            if with_click:
                self.armed['song_run_id'] = self.songs.session['run_id']
                self.armed['song'] = {'id': self.songs.session['song']['id'], 'title': self.songs.session['song']['title'], 'recorded_click_channels': [17, 18]}
                self.armed['song'].update(stop_at_end=self.songs.session.get('stop_at_end', False),
                                          record_tail_seconds=self.songs.session.get('record_tail_seconds', 5))
            self.capture_interrupted = False
            self.state, self.error = ('songs' if with_click else 'armed'), None
        elif command == "disarm":
            if self.state == 'songs' and self.armed and self.armed.get('song_run_id'):
                if payload.get('run_id') != self.armed['song_run_id']: raise StudioError('This armed click run has ended.')
                await self._return_operation(self.click_recording, self.click_recording.restore)
                self.armed = None
                return self.snapshot(display=True)
            if self.state != "armed":
                raise StudioError("Recorder is not armed")
            await self.engine.call("stop")
            self.armed, self.state = None, "idle"
            self._dispatch_render()
        elif command == "start":
            if self.state == 'songs' and self.armed and self.armed.get('song_run_id'):
                if payload.get('run_id') != self.armed['song_run_id'] or self.armed['song_run_id'] != self.songs.session['run_id']:
                    raise StudioError('This armed click run has ended.')
                await self._check_drive(self._space(self.armed['channels']))
                await self._return_operation(self.click_recording, self.click_recording.prepare)
                attempt = None
                try:
                    attempt = await self._drive_write(self.storage.begin, copy.deepcopy(self.armed))
                    directory = await self._drive_read(self.storage.generation, attempt['session'], attempt['take'], attempt)
                    result = await self._start_capture(attempt, 'song-record', run_id=self.armed['song_run_id'], rate=self.config.sample_rate,
                        directory=str(directory), channels=attempt['channels'], reserve_bytes=self.config.reserve_bytes)
                    attempt['song']['start_position'] = result.get('song_position')
                    await self._drive_write(atomic_json, directory/'attempt.json', attempt)
                except Exception as error:
                    await self._abort_transport(error, attempt)
                    raise
                self.active, self.armed, self.state = attempt, None, 'recording'
                return self.snapshot(display=True)
            if self.state != "armed":
                raise StudioError("Arm the recorder before Start")
            await self._check_drive(self._space(self.armed["channels"]))
            armed = copy.deepcopy(self.armed)
            await self._verified_stop()
            attempt = None
            try:
                await self.engine.call("probe", rate=self.config.sample_rate, direction="capture")
                attempt = await self._drive_write(self.storage.begin, armed)
                directory = await self._drive_read(self.storage.generation, attempt["session"], attempt["take"], attempt)
                await self._start_capture(attempt, "record", rate=self.config.sample_rate,
                                       directory=str(directory), channels=attempt["channels"],
                                       reserve_bytes=self.config.reserve_bytes)
            except Exception as error:
                await self._abort_transport(error, attempt)
                raise
            self.active, self.armed, self.state = attempt, None, "recording"
        elif command == "stop":
            await self._stop()
        elif command == "load":
            self._require_idle()
            manifest = self.storage.manifest(payload.get("session"), payload.get("take"))
            self.loaded = {"session": manifest["session"], "take": manifest["take"]}
            self.playback_loop = {"enabled": False, "start": 0, "end": manifest["frames"] / manifest["sample_rate"]}
            return self.take_detail(**self.loaded)
        elif command == "rename":
            self._require_idle()
            if self.render_request:
                raise StudioError("Wait for the queued preview before renaming")
            session, take = payload.get("session"), payload.get("take")
            result = self.storage.rename(session, payload.get("name"), take)
            self.library.renamed(session, take, result)
            self.shows.renamed(session, take, result)
            if self.loaded and self.loaded["session"] == session and (take is None or self.loaded["take"] == take):
                self.loaded = {"session": result["session"], "take": result.get("take", self.loaded["take"])}
            self.library_change = {"at": utcnow(), "before": {"session": session, "take": take}, "after": result}
            return result
        elif command in ("prepare-delete", "delete"):
            self._require_idle()
            if self.render_request:
                raise StudioError("Wait for the queued preview before deleting")
            session, take = payload.get("session"), payload.get("take")
            if self.interruptions:
                await asyncio.to_thread(self._guard_recovery_removal, payload)
            now = time.monotonic()
            self.delete_requests = {k: v for k, v in self.delete_requests.items() if now - v["time"] < 300}
            if command == "prepare-delete":
                summary = await asyncio.to_thread(self.storage.deletion_summary, session, take)
                token = secrets.token_urlsafe(24)
                if len(self.delete_requests) >= 64:
                    self.delete_requests.pop(next(iter(self.delete_requests)))
                self.delete_requests[token] = {**summary, "time": now}
                return {k: v for k, v in {**summary, "token": token}.items() if k != "fingerprint"}
            token = payload.get("token")
            prepared = self.delete_requests.get(token) if isinstance(token, str) else None
            if payload.get("confirmed") is not True or not prepared or prepared["session"] != session or prepared["take"] != take:
                raise StudioError("Review and confirm this session or take before deleting", 400)
            result = await asyncio.to_thread(self.library.move_to_trash, session, take, prepared["fingerprint"])
            self.delete_requests.pop(token, None)
            if self.loaded and self.loaded["session"] == session and (take is None or self.loaded["take"] == take):
                self.loaded = None
            self.library_change = {"at": utcnow(), "kind": "delete", "before": {"session": session, "take": take},
                                   "after": {"session": session if take is not None else "", "take": ""}}
            return result
        elif command == "play":
            if self.state == "paused":
                manifest = self.storage.manifest(**self.loaded)
                if manifest["generation"] != self.playback_generation:
                    raise StudioError("The take changed. Stop and load it again before playback.")
                await asyncio.to_thread(self._playback_tracks, self.playback_mode, manifest)
                await self._start_playback(self.playback_mode, manifest, self.live_inputs)
                return
            self._require_idle()
            try:
                requested_live = live_inputs(payload.get("live_inputs", []))
            except ValueError as error:
                raise StudioError(str(error), 400) from error
            if requested_live and (not self.console.ip or payload.get("mode", "multitrack") != "multitrack"):
                raise StudioError("Live inputs require a connected console and multitrack soundcheck")
            # A selected take is resolved under the same lock as Play, so another
            # browser cannot swap the loaded take between a separate Load and Play.
            if "session" in payload or "take" in payload:
                selected = self.storage.manifest(payload.get("session"), payload.get("take"))
                self.loaded = {"session": selected["session"], "take": selected["take"]}
            if not self.loaded:
                raise StudioError("Load a take first")
            manifest = self.storage.manifest(**self.loaded)
            mode = payload.get("mode", "multitrack")
            if mode not in ("multitrack", "stereo", "audition"):
                raise StudioError("Invalid playback mode", 400)
            if self.stereo_return.active or self.click_return.active:
                raise StudioError("Use Return Live to restore the previous stereo return before playing again")
            tracks = await asyncio.to_thread(self._playback_tracks, mode, manifest)
            duration = manifest["frames"] / manifest["sample_rate"]
            seconds = payload.get("seconds", 0)
            if type(seconds) not in (int, float) or not math.isfinite(seconds) or not 0 <= seconds < duration:
                raise StudioError("Start position is outside the take", 400)
            loop = self._valid_loop(payload.get("loop", {"enabled": False, "start": 0, "end": duration}), duration)
            await self._start_playback(mode, manifest, requested_live, rate=manifest["sample_rate"],
                                       tracks=tracks, frames=manifest["frames"], seconds=seconds, loop=loop,
                                       transition_ms=self.transition_ms,
                                       **({"mix": audio_mix(self.mix(**self.loaded))} if mode == "audition" else {}))
            self.playback_mode, self.playback_generation = mode, manifest["generation"]
            self.playback_loop = loop
        elif command == "loop":
            if self.state not in ("playing", "paused") or not self.loaded:
                raise StudioError("Start playback before changing its loop")
            manifest = self.storage.manifest(**self.loaded)
            loop = self._valid_loop(payload, manifest["frames"] / manifest["sample_rate"])
            restart = payload.get("restart", False)
            if type(restart) is not bool or (restart and not loop["enabled"]):
                raise StudioError("Restart requires an enabled loop", 400)
            extra = {"restart": True} if restart else {}
            self.engine_status = await self.engine.call("loop", **loop, **extra)
            self.playback_loop = loop
        elif command == "pause":
            if self.state != "playing":
                raise StudioError("Nothing is playing")
            await self.engine.call("pause")
            self.state = "paused"
        elif command == "seek":
            if self.state not in ("playing", "paused"):
                raise StudioError("Start playback before seeking")
            seconds = payload.get("seconds")
            if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds < 0:
                raise StudioError("Invalid seek time", 400)
            await self.engine.call("seek", seconds=seconds)
        elif command in ("mix", "mix-update"):
            if self.state not in ("idle", "playing", "paused"):
                raise StudioError("Finish recording before editing the stereo mix")
            session, take = payload.get("session"), payload.get("take")
            manifest = await self._drive_read(self.storage.manifest, session, take)
            directory = await self._drive_read(self.storage.generation, session, take, manifest)
            if payload.get("generation") != manifest["generation"]:
                raise StudioError("This take was replaced. Reload before editing its mix.",409)
            doc=Document(directory / "mix.json",default_mix(manifest),self.storage.safe)
            view=await self._drive_read(doc.read)
            self.mix_leases.claim(str(directory),payload,view["revision"])
            action=payload.get("action","save")
            if command=="mix-update":
                if self.playback_mode!="audition" or self.state not in ("playing","paused") or self.loaded!={"session":session,"take":take} or self.playback_generation!=manifest["generation"]:
                    raise StudioError("Start audition for this take before changing its live mix")
                if payload.get("revision")!=view["revision"]: raise EditConflict()
                mix=valid_mix(payload.get("mix",{}),manifest)
                await self.engine.call("mix-update",mix=audio_mix(mix))
                self.mix_drafts[str(directory)]={"session":session,"take":take,"generation":manifest["generation"],
                    "revision":view["revision"],"mix":mix,"due":time.monotonic()+1}
                return {"mix":mix,**{k:v for k,v in view.items() if k!="value"}}
            mix=valid_mix(payload.get("mix",{}),manifest) if action=="save" else None
            view=await self._drive_write(doc.change,payload.get("revision"),mix,action=action,label="Adjust stereo mix")
            self.mix_drafts.pop(str(directory),None)
            mix=normalize_mix(view.pop("value"))
            if self.playback_mode=="audition" and self.state in ("playing","paused") and self.loaded=={"session":session,"take":take} and self.playback_generation==manifest["generation"]:
                await self.engine.call("mix-update",mix=audio_mix(mix))
            self.mix_leases.release(str(directory))
            return {"mix":mix,"mix_history":view,"preview_ready":self._preview_ready(directory,mix)}
        elif command == "render":
            if self.state != "idle":
                raise StudioError("Stop playback before generating a preview")
            manifest = await self._drive_read(self.storage.manifest, payload.get("session"), payload.get("take"))
            self._queue_render(payload, manifest)
        else:
            raise StudioError("Unknown command", 404)

    def _waveform_cache(self, payload):
        manifest = self.storage.manifest(payload.get("session"), payload.get("take"))
        directory = self.storage.generation(manifest["session"], manifest["take"], manifest)
        cache = self.storage.safe(directory / "waveform.json")
        return manifest, directory, cache, read_json(cache) if cache.exists() else None

    def _queue_render(self, payload, manifest):
        if self.render_request or (self.render_task and not self.render_task.done()):
            raise StudioError("A preview is already queued or rendering")
        self.render_request = {"session": payload["session"], "take": payload["take"],
                               "generation": manifest["generation"]}
        self.render_status = {"state": "queued", **self.render_request}
        self._dispatch_render()

    def _check_capture(self, result):
        if result.get("error"):
            raise StudioError(result["error"])
        # A legacy engine can finish a directly acknowledged capture, but a
        # generation-capable writer must identify the same take until Stop.
        if not self.active or (
            (self._generation_required or "capture_generation" in result)
            and result.get("capture_generation") != self.active["generation"]
        ):
            raise StudioError("The engine reported a different recording generation")
        if "song_run_id" in result and (result["song_run_id"] or None) != self.active.get("song_run_id"):
            raise StudioError("The engine reported a different song run")

    async def _start_capture(self, attempt, command, **values):
        # Publish the pending attempt before sending a possibly irreversible
        # request. A dropped reply must never make the generation look orphaned.
        self.active, self.armed, self.state = attempt, None, "starting"
        self.capture_interrupted = False
        result = await self.engine.call(command, **values)
        self.engine_status, self.engine_online = result, True
        self._generation_required = "capture_generation" in result
        self._check_capture(result)
        if result.get("mode") != "recording":
            raise StudioError("The engine did not confirm recording")
        return result

    def _guard_recovery_removal(self, payload, *, trashed=False):
        # Keep unrelated material available to free enough space for recovery.
        from .storage import component
        if trashed:
            entry, payload = self.library.entry(payload.get("id"))
            source = self.storage.safe(entry / "data")
        else:
            self.storage.check()
            source = self.storage.root / component(payload.get("session"))
            if payload.get("take") is not None:
                source /= component(payload["take"])
            self.storage.safe(source)
        if not source.is_dir():
            return  # The regular deletion checks report a missing folder.
        folders = [source] if payload.get("take") is not None else source.iterdir()
        for folder in folders:
            if self.storage.safe(folder).is_dir() and any(p.name in self.interruptions for p in folder.iterdir()):
                if trashed:
                    raise StudioError("Restore this item and rescan interrupted takes before permanently deleting it.")
                raise StudioError("Rescan interrupted takes before moving this folder to Trash.")

    async def _save_interruptions(self, generations):
        if self.unreadable_interruptions:
            raise StudioError("System recovery list is unreadable. Preserve both drives.", 503)
        try:
            await self._drive_write(atomic_json, self.interruptions_path, sorted(generations))
        except OSError as error:
            # Keep the in-memory warning even if the system disk failed too.
            self.interruptions.update(generations)
            raise StudioError("Could not persist the system recovery list. Rescan before shutdown.", 503) from error
        self.interruptions = set(generations)

    async def _record_failure(self, attempt, error):
        try:
            await self._drive_write(self.storage.fail, attempt, error)
        except (StudioError, OSError) as failure:
            self._interrupted(f"Could not mark the attempt incomplete. {failure} Free space and rescan.")
            try:
                await self._save_interruptions(self.interruptions | {attempt["generation"]})
            except StudioError as problem:
                self.error += f" {problem}"

    async def _finish_interruption(self, error):
        # Never promote an interrupted capture, even if the WAVs look complete.
        self._interrupted(error)
        await self._record_failure(self.active, error)
        self.active, self.armed, self.state = None, None, "idle"
        await self._restore_returns()
        self._dispatch_render()

    async def _abort_transport(self, error, attempt):
        self.active, self.armed = attempt, None
        try:
            await self._verified_stop()
        except (StudioError, OSError) as stop_error:
            self._reconcile(f"{error} ({stop_error})")
            return
        if attempt:
            await self._finish_interruption(error)
        else:
            self.state, self.error = "idle", str(error)
            await self._restore_returns()
            self._dispatch_render()

    async def _stop(self):
        if self.state == "reconciling":
            await self._verified_stop()
            if self.active:
                await self._finish_interruption(self._capture_problem)
            else:
                self.error = None
                self.recovered = False
                await self._recover_idle()
                self.state = "idle"
                self._dispatch_render()
            return
        if self.state == "armed":
            await self._verified_stop()
            self.armed, self.state = None, "idle"
        elif self.state == "recording":
            self.state = "finalising"
            attempt = self.active
            try:
                result = await self._verified_stop()
            except (StudioError, OSError) as error:
                self._reconcile(error)
                raise
            try:
                self._check_capture(result)
            except StudioError as error:
                await self._finish_interruption(error)
                raise
            try:
                await self._drive_write(self.storage.commit, attempt, result["frames"])
                self.loaded = {"session": attempt["session"], "take": attempt["take"]}
            except Exception as error:
                self.error = str(error)
                target = {"session": attempt["session"], "take": attempt["take"]}
                if self.loaded == target:
                    self.loaded = None
                self.library_change = {"at": utcnow(), "before": target, "after": target}
                await self._record_failure(attempt, error)
                raise
            finally:
                self.active, self.state = None, "idle"
                await self._restore_returns()
                self._dispatch_render()
        else:
            await self._verified_stop()
            self.state = "idle"
            self.armed = None
            await self._restore_returns()
        self._dispatch_render()

    def mix(self, session, take):
        manifest = self.storage.manifest(session, take)
        directory = self.storage.generation(session, take, manifest)
        return normalize_mix(Document(directory / "mix.json",default_mix(manifest),self.storage.safe).read()["value"])

    @staticmethod
    def _mix_hash(mix):
        return hashlib.sha256(json.dumps(audio_mix(mix), sort_keys=True).encode()).hexdigest()

    def _preview_ready(self, directory, mix):
        path = self.storage.safe(directory / "preview.json")
        return path.exists() and read_json(path).get("mix_hash") == self._mix_hash(mix)

    def take_detail(self, session, take):
        manifest = self.storage.manifest(session, take)
        directory = self.storage.generation(session, take, manifest)
        mix = self.mix(session, take)
        return {**manifest, "mix": mix, "preview_ready": self._preview_ready(directory, mix),
                "mix_history":{k:v for k,v in Document(directory / "mix.json",default_mix(manifest),self.storage.safe).read().items() if k!="value"},
                "annotations": self.annotations(directory),
                "preview": read_json(directory / "preview.json") if (directory / "preview.json").exists() else None}

    def annotations(self, directory):
        return annotation_view(annotations_document(self.storage, directory))

    @staticmethod
    def _valid_loop(value, duration):
        if not isinstance(value, dict) or type(value.get("enabled")) is not bool:
            raise StudioError("Invalid loop", 400)
        a, b = value.get("start"), value.get("end")
        if any(type(v) not in (int, float) or not math.isfinite(v) for v in (a, b)) or not 0 <= a <= b <= duration or (value["enabled"] and b-a < .05):
            raise StudioError("Choose loop points within the take, at least 0.05 seconds apart", 400)
        return {"enabled": value["enabled"], "start": a, "end": b}

    def preview_path(self, session, take, filename):
        if filename not in ("mix.wav", "preview.mp3"):
            raise StudioError("Invalid preview file", 404)
        directory = self.storage.generation(session, take)
        if not self._preview_ready(directory, self.mix(session, take)):
            raise StudioError("Generate a preview for the current mix first")
        return self.storage.safe(directory / "renders" / filename)

    def _dispatch_render(self):
        if self.state == "idle" and self.render_request and (not self.render_task or self.render_task.done()):
            request, self.render_request = self.render_request, None
            self.render_task = asyncio.create_task(self._render(request))

    async def _render(self, request):
        process = None
        try:
            self.render_status = {"state": "rendering", **request}
            manifest = self.storage.manifest(request["session"], request["take"])
            if manifest["generation"] != request["generation"]:
                raise StudioError("Take changed before rendering; generate its preview again")
            directory = self.storage.generation(request["session"], request["take"], manifest)
            mix = self.mix(request["session"], request["take"])
            for channel in manifest["channels"]:
                self.storage.safe(directory / track_filename(channel))
            # Float intermediate plus 24-bit stereo master, MP3, and margin.
            self.storage.check(self.config.reserve_bytes + manifest["frames"] * 16)
            renders = self.storage.safe(directory / "renders")
            renders.mkdir(exist_ok=True)
            (directory / "preview.json").unlink(missing_ok=True)
            job = {"rate": manifest["sample_rate"], "frames": manifest["frames"],
                   "directory": str(directory), "mix": audio_mix(mix), "output": str(renders / "mix.wav"),
                   "files": {str(c["input"]): track_filename(c) for c in manifest["channels"]}}
            atomic_json(directory / "render-job.json", job)
            process = await asyncio.create_subprocess_exec(self.config.engine, "--render", str(directory / "render-job.json"),
                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            stdout, stderr = await process.communicate()
            if process.returncode:
                raise StudioError(stderr.decode(errors="replace")[-1000:] or "Stereo render failed")
            stats = json.loads(stdout)
            process = await asyncio.create_subprocess_exec("ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(renders / "mix.wav"),
                        "-codec:a", "libmp3lame", "-b:a", "192k", str(renders / "preview.mp3"),
                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            _, stderr = await process.communicate()
            if process.returncode:
                raise StudioError(stderr.decode(errors="replace")[-1000:] or "MP3 preview failed")
            atomic_json(directory / "preview.json", {**stats, "mix_hash": self._mix_hash(mix), "created_at": utcnow()})
            self.render_status = {"state": "complete", **request, **stats}
        except asyncio.CancelledError:
            if process and process.returncode is None:
                process.kill()
                await process.wait()
            raise
        except Exception as error:
            self.render_status = {"state": "error", **request, "error": str(error)}

    def _flush_mix_drafts(self,force=False):
        for key,draft in list(self.mix_drafts.items()):
            if not force and draft["due"]>time.monotonic(): continue
            self.mix_drafts.pop(key,None)
            manifest=self.storage.manifest(draft["session"],draft["take"])
            if manifest["generation"]!=draft["generation"]: continue
            directory=self.storage.generation(draft["session"],draft["take"],manifest)
            doc=Document(directory/"mix.json",default_mix(manifest),self.storage.safe)
            doc.change(draft["revision"],draft["mix"],label="Complete interrupted mix gesture")
            self.mix_leases.release(key)

    @property
    def song_running(self):
        return self.state == 'songs' or (self.state == 'recording' and self.active is not None and bool(self.active.get('song_run_id')))

    def song_clock_frame(self):
        status = self.engine_status
        if (self.state not in ('songs', 'recording') or status.get("mode") not in ('songs', 'recording') or not status.get("song_clock_ready")
                or status.get("error") or not self.songs.session
                or status.get("song_run_id") != self.songs.session["run_id"]
                or not 0 <= time.monotonic()*1000-self.engine_sample_at_ms < 250):
            return {"type": "song-clock", "run_id": None}
        return {"type": "song-clock", "run_id": status["song_run_id"], "sequence": self.song_clock_sequence,
                "sampled_ms": self.engine_sample_at_ms, "sample_rate": status["sample_rate"],
                "position": status["song_position"]}

    async def _monitor(self):
        while True:
            await asyncio.sleep(0.02 if self.state == "songs" or (self.state == 'recording' and self.active and self.active.get('song_run_id')) else 0.2)
            if self.state in ("maintenance", "backing-up", "exporting"):
                continue
            async with self.lock:
                try:
                    if self.mix_drafts and self.state in ("idle", "playing", "paused"):
                        await self._drive_write(self._flush_mix_drafts)
                except (StudioError,OSError) as error: self.error=str(error)
                try:
                    requested_ms = time.monotonic()*1000
                    status = await self.engine.call("status")
                    received_ms = time.monotonic()*1000
                    age_key = "reference_position_age_ms" if status.get("reference_playback") else "song_position_age_ms"
                    self.engine_sample_at_ms = (requested_ms+received_ms)/2-status.get(age_key, 0.)
                    self.song_clock_sequence += 1
                    self.engine_status, self.engine_online = status, True
                    if self._waiting_for_drive:
                        self._waiting_for_drive = False
                        self._reconcile("The engine has returned since startup.")
                    if self.state == "reconciling":
                        if status.get("mode") == "idle":
                            await self._stop()
                        continue
                    if status.get("mode") == "recording" and self.state != "recording":
                        self._reconcile("The engine is recording without a matching controller attempt.")
                        continue
                    # A browser may finish reading an overwritten take during
                    # the next recording. Revalidate and retire one old copy at
                    # a time, only after confirming idle, off the event loop.
                    if (self.state == "idle" and status.get("mode") == "idle"
                            and not self.capture_protected and self.storage.pending_cleanup):
                        old = next((p for p in self.storage.pending_cleanup if p not in self.storage.pins), None)
                        if old is not None:
                            self.storage.pending_cleanup.remove(old)
                            await self._drive_write(self.storage.cleanup, old)
                    if self.state == "recording":
                        self._check_capture(status)
                        await self._check_drive(self.config.reserve_bytes)
                        if (not status.get('error') and status.get('mode') == 'idle' and status.get('song_auto_finished')
                            and self.active and self.active.get('song_run_id')
                            and self.active['song_run_id'] == status.get('song_run_id')):
                            await self._stop()
                            continue
                        if status.get("error") or status.get("mode") != "recording":
                            raise StudioError(status.get("error") or "Recording engine stopped unexpectedly")
                    elif self.state == "armed" and (status.get("error") or status.get("mode") != "monitoring"):
                        raise StudioError(status.get("error") or "Input monitoring stopped; arm again")
                    elif self.state in ("playing", "paused", "songs"):
                        if status.get("error"):
                            raise StudioError(status["error"])
                        if self.state == "songs" and self.songs.reference.timeline_expired():
                            await self._stop()
                        elif status.get("mode") == "idle":
                            self.state = "idle"
                            self.armed = None
                            await self._restore_returns()
                            self._dispatch_render()
                except (StudioError, OSError) as error:
                    if "engine unavailable" in str(error).lower():
                        self.engine_online = False
                    if self._waiting_for_drive:
                        self.engine_online = False
                        if self.state == "idle" and not self.storage.drive.is_mount():
                            continue
                        self._waiting_for_drive = False
                    if self.state != "reconciling":
                        with contextlib.suppress(StudioError, OSError):
                            await self._abort_transport(error, self.active)

