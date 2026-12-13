"""Low-rate Recovery observations. Requests read a published snapshot only."""
from pathlib import Path
import math
import re
import threading
import time

from xr18_history import History, clean_facts


def uptime_ms():
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 1_000_000


def _object(value):
    return value if isinstance(value, dict) else {}


def _number(value, limit=2**31):
    if type(value) in (int, float) and 0 <= value <= limit and math.isfinite(value):
        return int(value)
    return None


def _pick(value, options):
    return options.get(value, 'unknown') if isinstance(value, str) else 'unknown'


def _telemetry(studio):
    engine = _object(studio.get("engine"))
    free = _number(studio.get("free_bytes"), 2**53)
    return {
        "xruns": _number(engine.get("xruns")),
        "peak_blocks": _number(engine.get("capture_queue_high_water_blocks")),
        "capacity_blocks": _number(engine.get("capture_queue_capacity_blocks")),
        "sync_max_ms": _number(engine.get("capture_sync_max_ms")),
        "sample_rate": _number(studio.get("sample_rate"), 384000),
        "temperature_c": _number(_object(studio.get("health")).get("temperature_c"), 150),
        "space_mib": free // 1048576 if free is not None else None,
    }


def _audio(studio, metrics):
    if studio.get("engine_online") is not True:
        return "offline" if studio.get("engine_online") is False else "unknown"
    if metrics["xruns"]:
        return "overrun"
    capacity, rate = metrics["capacity_blocks"], metrics["sample_rate"]
    if studio.get("state") == "recording" and capacity:
        if ((metrics["peak_blocks"] or 0) >= capacity * .75 or
                rate and (metrics["sync_max_ms"] or 0) * rate >= capacity * 1024 * 500):
            return "pressure"
    return "ok" if metrics["xruns"] == 0 else "unknown"


def _activation(host):
    entry = _object(host.get("activation"))
    state = entry.get("state")
    if state not in ("none", "pending", "accepted", "rolled_back", "rollback_failed"):
        state = "unknown"
    stamp = _number(entry.get("monotonic_ms"), 2**53)
    return {"state": state, "monotonic_ms": stamp,
            "same_boot": entry.get("same_boot") is True and stamp is not None}


def _facts(studio, host, metrics):
    services = _object(host.get("services"))
    web = services.get("web")
    if not studio and web == "active":
        web = "unresponsive"
    links = host.get("links")
    carriers = [_object(link).get("carrier") for link in links] if isinstance(links, list) else []
    link = ("up" if any(c is True for c in carriers) else
            "down" if carriers and all(c is False for c in carriers) else "unknown")
    addresses = host.get("network")
    address = ("present" if link == "up" and isinstance(addresses, list) and addresses else
               "missing" if link == "down" or addresses == [] else "unknown")
    health = _object(studio.get("health"))
    console = _object(studio.get("console"))
    mixer = console.get("state")
    if mixer == "online" and (not console.get("device") or _number(console.get("last_read_age_ms")) is None):
        mixer = "unknown"
    state = studio.get("state")
    capture = "unknown"
    if state in ("starting", "reconciling"):
        capture = "unconfirmed"
    elif state == "idle" and not studio.get("armed") and not studio.get("active"):
        capture = "interrupted" if studio.get("capture_interrupted") or studio.get("recovery_pending") else "idle"
    elif state:
        capture = "busy"
    soundcheck = _object(studio.get("soundcheck"))
    routing = "unknown"
    if soundcheck.get("recovery_required") or soundcheck.get("error"):
        routing = "recover"
    elif soundcheck.get("active") or soundcheck.get("return_available"):
        routing = "return"
    elif _object(studio.get("routing")).get("mode") == "recording":
        routing = "live"
    return clean_facts({
        "web": web, "engine": services.get("engine"), "sharing": services.get("sharing"),
        "gateway": services.get("gateway"), "link": link, "address": address,
        "helper": "online" if host.get("ok") is True else "offline",
        "activation": _activation(host)["state"], "console": mixer,
        "drive": "unavailable" if studio.get("storage_error") else
                 "available" if metrics["space_mib"] is not None else "unknown",
        "audio": _audio(studio, metrics), "transport": state, "capture": capture, "routing": routing,
        "usb": _pick(health.get("usb"), {"Detected":"present", "Not detected":"missing"}),
        "power": _pick(health.get("power"), {"Healthy":"healthy", "Undervoltage now":"low",
                       "Throttling now":"throttled", "Earlier power/thermal warning":"earlier"}),
    })


def _digest(value):
    if isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value):
        return value
    return None


def _safe_build(value, at_ms):
    # Public schema is closed even when a newer host module adds fields.
    raw = _object(value)
    state = raw.get("state")
    if state not in ("matched", "mixed", "legacy", "deferred"):
        state = "unknown"
    items = {}
    for name in ("backend", "ui", "engine", "appliance", "share", "recovery", "gateway"):
        obj = _object(_object(raw.get("components")).get(name))
        quality = obj.get("state")
        items[name] = {"state": quality if quality in ("matched", "drift", "observed") else "unknown",
                       "sha256": _digest(obj.get("sha256")),
                       "expected_sha256": _digest(obj.get("expected_sha256"))}
    return {"state": state, "verified_at_ms": at_ms if state != "deferred" else None,
            "release_id": _digest(raw.get("release_id")), "components": items}


def _idle(studio):
    return (studio.get('state') == "idle" and studio.get("engine_online") is True
            and _object(studio.get("engine")).get("mode") == "idle"
            and not any(studio.get(k) for k in ("capture_protected", "active", "armed"))
            and _object(studio.get("render")).get("state") not in ("queued", "rendering"))


class Monitor:
    """One low-priority writer. Publishing a new dict never locks the HTTP reader."""

    def __init__(self, path, controller, appliance, *, boot_id, clock=uptime_ms, build, token):
        self.controller, self.appliance = controller, appliance
        self.boot_id, self.clock, self.path = boot_id, clock, path
        self.history = None
        self.build, self.token = build, token
        self._verified = self._token = self._sample = None
        self._retry = 0

    def _fingerprint(self, studio, host, now):
        deferred = {"state":"deferred", "verified_at_ms":None}
        try:
            token = self.token()
            if token != self._token:
                self._verified, self._retry = None, 0
                self._token = token
            if self._verified and now - self._verified["verified_at_ms"] < 900_000:
                return self._verified
            services = _object(host.get("services"))
            stopped = all(services.get(key) in ("inactive","failed") for key in ("web","engine"))
            if (not _idle(studio) and not (stopped and not studio)) or now < self._retry:
                return deferred
            self._retry = now + 60_000
            checked = now

            def permitted():
                nonlocal checked
                if self.clock() - checked < 500:
                    return True
                checked = self.clock()
                if stopped:
                    # No live owner to confirm. Stop if either service starts.
                    observed = _object(_object(self.appliance("support_status")).get("services"))
                    return all(observed.get(k) in ("inactive","failed") for k in ("web","engine"))
                return _idle(_object(self.controller()))

            result = _safe_build(self.build(idle=permitted), self.clock())
            if self.token() != token or result["state"] == "deferred":
                return deferred
            self._verified = result
            return result
        except Exception:
            # Component availability must not affect the Recovery controls.
            self._verified = None
            return {"state":"unknown", "verified_at_ms":None}

    def collect(self):
        try:
            host = _object(self.appliance("support_status"))
            if host.get("ok") is not True:
                host = {}
        except Exception:
            host = {}
        try:
            studio = _object(self.controller())
        except Exception:
            studio = {}
        now = self.clock()
        metrics = _telemetry(studio)
        facts = _facts(studio, host, metrics)
        history = {"storage":"unavailable", "boots":[]}
        try:
            if self.boot_id:
                # Even the initial read belongs on the sampler thread.
                if self.history is None:
                    self.history = History(self.path)
                self.history.observe(self.boot_id, now, facts)
                history = self.history.report()
        except Exception:
            pass
        build = self._fingerprint(studio, host, now)
        self._sample = {"schema":1, "timebase":"milliseconds since each boot",
                        "observed_ms":now, "facts":facts, "telemetry":metrics,
                        "activation":_activation(host), "history":history, "build":build}

    def report(self):
        sample = self._sample
        if sample is None:
            return None
        age = self.clock() - sample["observed_ms"]
        return {**sample, "age_ms":max(age, 0), "stale":age < 0 or age > 30000}

    def summary(self):
        sample = self.report()
        if not sample:
            return None
        history = sample["history"]
        boots = history["boots"]
        latest = boots[-1]["incidents"] if boots else []
        return {"boots":len(boots), "storage":history["storage"],
                "incidents":sum(len(b["incidents"]) for b in boots),
                "last_change":max(latest, key=lambda row:row["last_ms"], default=None),
                "observed_ms":sample["observed_ms"], "age_ms":sample["age_ms"],
                "stale":sample["stale"], "activation":sample["activation"]["state"],
                "build":sample["build"]["state"]}

    def run(self):
        while True:
            try:
                self.collect()
            except Exception:
                # A gap expires the previous sample. Never log input data.
                pass
            time.sleep(3 if self.clock() < 180000 else 10)


def start(controller, appliance):
    try:
        from xr18_build import build_report, release_token
    except ImportError:
        build_report = release_token = None
    try:
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        boot = None
    monitor = Monitor(Path("/var/lib/xr18-recovery/history.json"), controller, appliance,
                      boot_id=boot, build=build_report, token=release_token)
    threading.Thread(target=monitor.run, name="support-sampler", daemon=True).start()
    return monitor
