#!/usr/bin/env python3
"""Root-owned, socket-activated controls for this recorder only. No shell or upload API."""
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import socket
import stat
import struct
import subprocess
import threading
import time
import tomllib
import urllib.error
import urllib.request

BASE = Path("/opt/xr18-studio")
RELEASES = BASE / "releases"
STATE = Path("/var/lib/xr18-appliance")
LOCK = threading.Lock()
JOB = {"state": "idle", "message": ""}
RECOVERY_RETRY_AFTER = 0.0
RECOVERY_UNITS = {"web": "xr18-web.service", "engine": "xr18-engine.service", "sharing": "smbd.service"}


def run(*args):
    return subprocess.run(args, check=True, text=True, capture_output=True, timeout=60 if args[:2] == ("systemctl", "stop") else 30).stdout.strip()


def persist(path, value):
    temporary = path.with_suffix(".tmp")
    with temporary.open("w") as f:
        json.dump(value, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temporary, path)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def releases_state():
    p = STATE / "releases.json"
    return json.loads(p.read_text()) if p.exists() else {"current": "", "previous": ""}


def boot_id():
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def clock_status():
    try:
        properties = dict(line.split("=", 1) for line in run(
            "timedatectl", "show", "-p", "Timezone", "-p", "NTP", "-p", "NTPSynchronized"
        ).splitlines() if "=" in line)
        synced = properties.get("NTPSynchronized") == "yes"
        source = "internet" if synced else "unverified"
        try:
            saved = json.loads((STATE / "clock.json").read_text())
            if not synced and saved.get("boot_id") == boot_id():
                source = "device"
        except (OSError, ValueError):
            pass
        return {"available": True, "unix_ms": time.time_ns() // 1_000_000,
                "timezone": properties.get("Timezone") or "UTC",
                "ntp_enabled": properties.get("NTP") == "yes", "source": source}
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return {"available": False, "unix_ms": time.time_ns() // 1_000_000, "error": str(error)}


def validate_clock(value):
    # Integer milliseconds, 2024-01-01 through 2099; reject booleans and strings.
    if type(value) is not int or not 1704067200000 <= value < 4102444800000:
        raise ValueError("Check this device's date and time (year 2024–2099)")


def set_clock(unix_ms, received_ns):
    validate_clock(unix_ms)
    if type(received_ns) is not int:
        raise ValueError("Invalid clock request timestamp")
    elapsed = time.monotonic_ns() - received_ns
    # The web process uses the same kernel monotonic clock. Expire requests
    # before its 25-second socket timeout, even if queued behind another call.
    if not 0 <= elapsed <= 10_000_000_000:
        raise ValueError("Clock request expired; try again")
    # Leave network synchronization enabled, including if interrupted here.
    # Audio durations use monotonic clocks, not this wall clock.
    time.clock_settime_ns(time.CLOCK_REALTIME, unix_ms * 1_000_000 + elapsed)
    persist(STATE / "clock.json", {"boot_id": boot_id(), "source": "device"})


def release_path(name):
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
        raise ValueError("Invalid release identifier")
    path = RELEASES / name
    if path.is_symlink() or not path.is_dir() or path.stat().st_uid != 0 or path.stat().st_mode & 0o022:
        raise ValueError("Release must be prepared and owned by the administrator")
    return path


def verify_release(name):
    path = release_path(name)
    for item in [path, *path.rglob("*")]:
        if item.is_symlink() or item.stat().st_uid != 0 or item.stat().st_mode & 0o022:
            raise ValueError("Release files must be root-owned and not writable by other users")
    manifest = json.loads((path / "release.json").read_text())
    files = manifest.get("files", {})
    actual = {str(p.relative_to(path)) for p in path.rglob("*") if p.is_file() and p != path / "release.json"}
    if set(files) != actual or not {"xr18-engine", "studio/web.py", "studio/static/ui/index.html"} <= actual:
        raise ValueError("Release manifest is incomplete")
    for name, digest in files.items():
        file = path / name
        if not file.resolve().is_relative_to(path.resolve()) or hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            raise ValueError("Release checksum verification failed")
    return path


def status():
    releases = []
    if RELEASES.exists():
        for path in sorted(RELEASES.iterdir()):
            try:
                release_path(path.name)
                info = json.loads((path / "release.json").read_text())
                releases.append({"id": path.name, "label": info.get("label", path.name)})
            except (OSError, ValueError):
                pass
    try:
        addresses = json.loads(run("ip", "-j", "-4", "address", "show"))
        network = [{"interface": link["ifname"], "address": a["local"]} for link in addresses for a in link.get("addr_info", []) if a.get("scope") == "global"]
    except (OSError, ValueError, subprocess.SubprocessError):
        network = []
    power = "Unavailable"
    try:
        reply = subprocess.run(["vcgencmd", "get_throttled"], check=True, text=True, capture_output=True, timeout=2)
        bits = int(reply.stdout.strip().split("=")[1], 16)
        power = "Undervoltage now" if bits & 1 else "Throttling now" if bits & 0xe else "Earlier power/thermal warning" if bits & 0xf0000 else "Healthy"
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        pass
    return {"ok": True, **releases_state(), "releases": releases, "job": dict(JOB), "network": network, "hostname": socket.gethostname(), "power": power, "clock": clock_status()}


def require_idle(allow_stopped_engine=False):
    config = studio_config()
    with urllib.request.urlopen(f'http://127.0.0.1:{config.get("port",8080)}/api/status', timeout=3) as reply:
        state = json.load(reply)
    if state.get("state") != "maintenance" or state.get("soundcheck", {}).get("return_available"):
        raise ValueError("Recorder must be idle with live routing restored")
    try:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(3)
            client.connect(config.get("socket", "/run/xr18-studio/engine.sock"))
            client.sendall(b'{"command":"status"}\n')
            with client.makefile("rb") as f:
                engine = json.loads(f.readline(65536))
    except (FileNotFoundError, ConnectionRefusedError):
        if not allow_stopped_engine or subprocess.run(["systemctl", "is-active", "--quiet", "xr18-engine"]).returncode == 0:
            raise
        engine = {"mode": "idle"}
    if engine.get("mode") != "idle":
        raise ValueError("Audio engine is not idle")
    return config


def unit_properties(unit, *names):
    arguments = [f"--property={name}" for name in names]
    return dict(line.split("=", 1) for line in run("systemctl", "show", *arguments, unit).splitlines() if "=" in line)


def recording_mount(config):
    drive, uuid = config.get("drive", ""), config.get("drive_uuid", "")
    if (config.get("require_mount", True) is not True or not re.fullmatch(r"/mnt/[A-Za-z0-9_-]+", drive)
            or not re.fullmatch(r"[A-Za-z0-9-]+", uuid) or Path(drive).resolve() != Path(drive)):
        raise ValueError("The configured recording mount cannot be verified.")
    device = Path("/dev/disk/by-uuid") / uuid
    unit = run("systemd-escape", "--path", "--suffix=mount", drive)
    properties = unit_properties(unit, "What", "Where", "Type", "Options")
    options = {item.split("=", 1)[0] for item in properties.get("Options", "").split(",")}
    if (properties.get("What") != str(device) or properties.get("Where") != drive
            or properties.get("Type") not in {"ntfs3", "ext4"}
            or options & {"force", "remove_hiberfile", "ro", "loop", "bind", "rbind", "remount"}):
        raise ValueError("The systemd mount does not match the configured recording volume and safe mount options.")
    return Path(drive), device, unit, properties["Type"]


def mount_problem(device, filesystem):
    if not device.exists():
        return "missing", "Recording drive not detected. Check its USB cable and power."
    if filesystem == "ntfs3":
        # Read only matching boot events. Return our own messages, never raw journal text.
        name = re.escape(device.resolve().name)
        events = subprocess.run(
            ["journalctl", "--boot", "--dmesg", "--no-pager", "--output=cat", "-n", "1",
             f"--grep=ntfs3\\({name}\\):.*(dirty|hibernat|I/O error|chkdsk)"],
            text=True, capture_output=True, timeout=4).stdout.lower()
        if "dirty" in events or "hibernat" in events or "chkdsk" in events:
            return "needs-repair", "NTFS refused the mount. Connect the drive directly to Windows for a filesystem check, then safely eject and reconnect it."
        if "i/o error" in events:
            return "drive-error", "The recording drive reported an I/O error. Check the drive and its USB connection."
    return "unmounted", "The expected recording drive is connected but is not mounted."


def inspect_mount(drive, device, filesystem):
    if not drive.is_mount():
        return mount_problem(device, filesystem)
    if not device.exists() or drive.stat().st_dev != device.stat().st_rdev:
        return "wrong-volume", "A different filesystem is mounted at the recording path."
    details = run("findmnt", "--mountpoint", str(drive), "--noheadings", "--output=FSTYPE,OPTIONS").split()
    if len(details) != 2 or details[0] != filesystem or "rw" not in details[1].split(","):
        return "read-only", "The recording volume is not mounted read-write with its configured driver."
    writable = subprocess.run(["runuser", "-u", "xr18-studio", "--", "/usr/bin/test", "-w", str(drive)], timeout=4)
    if writable.returncode:
        return "read-only", "The Recorder service does not have write permission on the mounted drive."
    return "ready", "The expected recording volume is mounted read-write."


def recovery_status():
    services = {key: unit_properties(unit, "ActiveState").get("ActiveState", "unknown")
                for key, unit in RECOVERY_UNITS.items()}
    try:
        drive, device, _, filesystem = recording_mount(studio_config())
        state, message = inspect_mount(drive, device, filesystem)
        present = device.exists() and stat.S_ISBLK(device.stat().st_mode)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        state, present = "unverified", False
        message = str(error) if isinstance(error, ValueError) else "The configured recording mount could not be inspected."
    return {"ok": True, "services": services, "drive": {"state": state, "message": message},
            "can_retry": present and state in {"unmounted", "needs-repair", "drive-error"}
            and all(services[key] in {"inactive", "failed"} for key in ("engine", "sharing"))
            and not LOCK.locked(), "job": dict(JOB)}


def studio_config():
    return tomllib.loads(Path("/etc/xr18-studio.toml").read_text())["studio"]


def retry_drive():
    config = studio_config()
    drive, device, unit, filesystem = recording_mount(config)
    state, message = inspect_mount(drive, device, filesystem)
    if state == "ready":
        return "Recording drive is already mounted."
    if state not in {"unmounted", "needs-repair", "drive-error"} or not stat.S_ISBLK(device.stat().st_mode):
        raise ValueError(message)
    for key in ("engine", "sharing"):
        if unit_properties(RECOVERY_UNITS[key], "ActiveState").get("ActiveState") not in {"inactive", "failed"}:
            raise ValueError("Stop the recording engine and file share before retrying the drive.")
    port = config.get("port", 8080)
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=2) as response:
            studio = json.load(response)
    except urllib.error.URLError as error:
        if not isinstance(error.reason, ConnectionRefusedError):
            raise ValueError("Studio did not respond to the idle check. Retry when its controller is stopped.") from None
    else:
        if (studio.get("state") != "idle" or studio.get("armed") or studio.get("active")
                or studio.get("soundcheck", {}).get("return_available")
                or studio.get("render", {}).get("state") in {"queued", "rendering"}):
            raise ValueError("Stop Studio activity and return the mixer to Live before retrying the drive.")
    # Start exactly the configured mount unit, with its existing options.
    try:
        run("systemctl", "start", unit)
    except (OSError, subprocess.SubprocessError):
        _, message = mount_problem(device, filesystem)
        raise ValueError(message) from None
    state, message = inspect_mount(drive, device, filesystem)
    if state != "ready":
        raise ValueError(message)
    # Refresh the web service's private mount namespace before it can use the volume.
    try:
        run("systemctl", "restart", RECOVERY_UNITS["web"])
        run("systemctl", "start", RECOVERY_UNITS["engine"])
        share = subprocess.run(["systemctl", "is-enabled", "--quiet", RECOVERY_UNITS["sharing"]], timeout=4)
        if share.returncode == 0:
            run("systemctl", "start", RECOVERY_UNITS["sharing"])
    except (OSError, subprocess.SubprocessError):
        raise ValueError("Drive mounted. A Studio service could not start. Check the service statuses below.") from None
    return "Recording drive mounted. Check the Studio and audio engine status before recording."


def select_release(name):
    path = verify_release(name)
    temporary = BASE / ".current-next"
    temporary.unlink(missing_ok=True)
    temporary.symlink_to(path)
    os.replace(temporary, BASE / "current")
    fd = os.open(BASE, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def switch_release(name):
    old = releases_state()
    verify_release(name)
    # Durable recovery intent precedes any service or symlink change.
    persist(STATE / "pending.json", {"old": old, "target": name})
    try:
        run("systemctl", "stop", "xr18-web", "xr18-engine")
        select_release(name)
        run("systemctl", "start", "xr18-engine", "xr18-web")
        port = tomllib.loads(Path("/etc/xr18-studio.toml").read_text())["studio"].get("port", 8080)
        ready = False
        for _ in range(30):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=1) as response:
                    current = json.load(response)
                if current.get("engine_online") and current.get("state") == "idle":
                    ready = True
                    break
            except (OSError, ValueError):
                pass
            time.sleep(.5)
        if not ready:
            raise ValueError("Updated recorder did not become ready; restored previous release")
        persist(STATE / "releases.json", {"current": name, "previous": old["current"]})
        (STATE / "pending.json").unlink()
    except BaseException:
        run("systemctl", "stop", "xr18-web", "xr18-engine")
        select_release(old["current"])
        run("systemctl", "start", "xr18-engine", "xr18-web")
        (STATE / "pending.json").unlink(missing_ok=True)
        raise


def eject_drive(config):
    drive = Path(config["drive"])
    if not drive.is_mount() or run("findmnt", "-n", "-o", "UUID", "--target", str(drive)) != config["drive_uuid"]:
        raise ValueError("Recording drive mount identity could not be verified")
    smb = subprocess.run(["systemctl", "is-active", "--quiet", "smbd"]).returncode == 0
    # Both recorder services have private writable bind mounts. Stop them to
    # release those references before unmounting in the host mount namespace.
    run("systemctl", "stop", "xr18-web", "smbd", "xr18-engine")
    try:
        run("sync", "-f", str(drive))
        run("umount", "--", str(drive))
    except BaseException:
        run("systemctl", "start", "xr18-engine", "xr18-web")
        if smb:
            run("systemctl", "start", "smbd")
        raise
    run("systemctl", "start", "xr18-web")


def perform(op, name="", config=None):
    global JOB
    try:
        if op == "retry_drive":
            JOB = {"state": "complete", "message": retry_drive()}
            return
        if op == "shutdown":
            run("systemctl", "poweroff")
        elif op == "eject":
            eject_drive(config)
        else:
            switch_release(name)
        message = "Shutdown requested" if op == "shutdown" else "Recording drive safely ejected. It can now be unplugged." if op == "eject" else f"Release {name} installed"
        JOB = {"state": "complete", "message": message}
    except Exception as error:
        message = str(error) if op != "retry_drive" or isinstance(error, ValueError) else "The Pi could not complete the drive retry. Check the recording drive and try again."
        JOB = {"state": "failed", "message": message}
    finally:
        LOCK.release()


def handle(request):
    global RECOVERY_RETRY_AFTER
    if not isinstance(request, dict):
        raise ValueError("Invalid appliance request")
    op = request.get("op")
    if request == {"op": "recovery_status"}:
        return recovery_status()
    if request == {"op": "retry_drive"}:
        if time.monotonic() < RECOVERY_RETRY_AFTER:
            raise ValueError("Wait a few seconds before another drive retry.")
        if not LOCK.acquire(blocking=False):
            raise ValueError("Another maintenance operation is running.")
        try:
            RECOVERY_RETRY_AFTER = time.monotonic() + 8
            JOB.update(state="running", message="Checking the recording drive…")
            threading.Thread(target=perform, args=(op,), daemon=True).start()
            return {"ok": True, "job": dict(JOB)}
        except BaseException:
            LOCK.release()
            raise
    if set(request) - ({"op", "unix_ms", "requested_ns"} if op == "clock" else {"op", "release"}):
        raise ValueError("Invalid appliance request")
    if op == "status":
        return status()
    if op not in ("shutdown", "eject", "update", "rollback", "clock"):
        raise ValueError("Unsupported appliance operation")
    if op == "clock":
        validate_clock(request.get("unix_ms"))
    if not LOCK.acquire(blocking=False):
        raise ValueError("Another maintenance operation is running")
    deferred = False
    try:
        config = require_idle(allow_stopped_engine=op == "shutdown")
        if op == "clock":
            set_clock(request["unix_ms"], request.get("requested_ns"))
            JOB.update(state="complete", message="Pi clock set from your device")
            return status()
        name = releases_state()["previous"] if op == "rollback" else request.get("release", "")
        if op in ("update", "rollback"):
            if not Path(config["drive"]).is_mount():
                raise ValueError("Mount the recording drive before installing a release")
            verify_release(name)
            if name == releases_state()["current"]:
                raise ValueError("This release is already active")
        JOB.update(state="running", message=f"{op.capitalize()} in progress")
        # Let the browser receive acknowledgement before the web service stops.
        threading.Timer(2, perform, args=(op, name, config)).start()
        deferred = True
        return status()
    finally:
        if not deferred:
            LOCK.release()


def main():
    if os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "1":
        raise SystemExit("Start through xr18-appliance.socket")
    STATE.mkdir(mode=0o700, exist_ok=True)
    pending = STATE / "pending.json"
    if pending.exists():
        original = json.loads(pending.read_text())["old"]
        run("systemctl", "stop", "xr18-web", "xr18-engine")
        select_release(original["current"])
        persist(STATE / "releases.json", original)
        run("systemctl", "start", "xr18-engine", "xr18-web")
        pending.unlink()
        JOB.update(state="failed", message="Interrupted update rolled back to the previous release")
    uid = pwd.getpwnam("xr18-studio").pw_uid
    with socket.socket(fileno=3) as listener:
        while True:
            connection, _ = listener.accept()
            with connection:
                connection.settimeout(3)
                try:
                    _, peer, _ = struct.unpack("3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                    if peer not in (0, uid):
                        raise ValueError("Restricted to the studio service")
                    with connection.makefile("rb") as f:
                        line = f.readline(2049)
                    if len(line) > 2048 or not line.endswith(b"\n"):
                        raise ValueError("Invalid request length")
                    result = handle(json.loads(line))
                except Exception as error:
                    result = {"ok": False, "error": str(error)}
                try:
                    connection.sendall(json.dumps(result).encode() + b"\n")
                except OSError:
                    pass


if __name__ == "__main__":
    main()
