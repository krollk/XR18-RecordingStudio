#!/usr/bin/env python3
"""Root-owned, socket-activated controls for this recorder only. No shell or upload API."""
import errno
import hashlib
import ipaddress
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
RECOVERY_AFTER = {}
RECOVERY_UNITS = {"web": "xr18-web.service", "engine": "xr18-engine.service", "sharing": "smbd.service"}
SUPPORT_UNITS = {**RECOVERY_UNITS, "gateway": "xr18-gateway.service"}
UNIT_STATES = {"active", "reloading", "inactive", "failed", "activating", "deactivating", "maintenance", "refreshing"}
ACTIVATIONS = {"pending", "accepted", "rolled_back", "rollback_failed"}
OFFLINE = {"inactive", "failed"}
POWER_COMMANDS = {"shutdown": "poweroff", "restart": "reboot"}
UNMOUNTED = {"unmounted", "needs-repair", "drive-error"}
DRIVE_ACTIONS = {"retry_drive": "Retrying the recording drive…", "check_drive": "Running a read-only filesystem check…"}
DRIVE_CHECKERS = {"ntfs3": ("/usr/bin/ntfsfix", "--no-action"), "ext4": ("/usr/sbin/e2fsck", "-f", "-n")}
NTFS_REPAIR = ("Shut down the Pi before unplugging the drive. On Windows, back up readable recordings and run "
               "chkdsk X: /f as administrator, using the drive’s letter. Safely eject the drive, reconnect it to the Pi, "
               "and choose Retry Drive if it does not mount at startup.")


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


def valid_release_id(name):
    return isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) is not None


def release_path(name):
    if not valid_release_id(name):
        raise ValueError("Invalid release identifier")
    path = RELEASES / name
    if path.is_symlink() or not path.is_dir() or path.stat().st_uid != 0 or path.stat().st_mode & 0o022:
        raise ValueError("Release must be prepared and owned by the administrator")
    return path


def verify_release(name):
    path = release_path(name)
    for item in [path, *path.rglob("*")]:
        info = item.lstat()
        if (not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))
                or info.st_uid != 0 or info.st_mode & 0o022):
            raise ValueError("Release files must be root-owned and not writable by other users")
        # Root can hash an unusable fallback. Enforce the service access bits
        # from staging, including traversal, before stopping either service.
        if item != path / "release.json":
            required = 0o055 if stat.S_ISDIR(info.st_mode) or item == path / "xr18-engine" else 0o044
            if info.st_mode & required != required:
                raise ValueError("The release is inaccessible to the Studio services")
    manifest = json.loads((path / "release.json").read_text())
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), dict):
        raise ValueError("Invalid release manifest")
    files = manifest["files"]
    actual = {str(p.relative_to(path)) for p in path.rglob("*") if p.is_file() and p != path / "release.json"}
    if set(files) != actual or not {"xr18-engine", "studio/web.py", "studio/static/ui/index.html"} <= actual:
        raise ValueError("Release manifest is incomplete")
    for relative, digest in files.items():
        file = path / relative
        if not file.resolve().is_relative_to(path.resolve()) or hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            raise ValueError("Release checksum verification failed")
    # Older appliance releases have only release.json. For a recorded build,
    # require the supported retained-state contract and its directory identity.
    if "build.json" in files:
        build = json.loads((path / "build.json").read_text())
        if (not isinstance(build, dict) or type(build.get("schema")) is not int or build["schema"] != 1
                or type(build.get("state_format")) is not int or build["state_format"] != 1
                or build.get("release_id") != hashlib.sha256(name.encode()).hexdigest()):
            raise ValueError("The release identity or retained-state format is incompatible")
    return path


def network_status():
    """Local kernel observations only. An address can outlive the carrier."""
    result = {"hostname": socket.gethostname(), "links": None, "network": []}
    try:
        # Do not filter by address family here. A link awaiting DHCP may
        # have no IPv4 addresses and still needs to appear in diagnostics.
        raw = subprocess.run(["ip", "-j", "address", "show"], check=True,
                             text=True, capture_output=True, timeout=2).stdout
        rows = json.loads(raw)
        if not isinstance(rows, list):
            return result
        links, addresses = [], []
        for link in rows:
            name = link["ifname"]
            flags = set(link.get("flags", ()))
            if name == "lo" or "LOOPBACK" in flags:
                continue
            if "NO-CARRIER" in flags or link.get("operstate") in ("DOWN", "LOWERLAYERDOWN"):
                carrier = False
            elif "LOWER_UP" in flags or link.get("operstate") == "UP":
                carrier = True
            else:
                carrier = None
            links.append({"interface": name, "carrier": carrier})
            if not carrier or "UP" not in flags:
                continue
            for entry in link.get("addr_info", ()):
                if (entry.get("family") != "inet" or entry.get("scope") != "global"
                        or entry.get("tentative") or entry.get("dadfailed") or entry.get("deprecated")
                        or entry.get("valid_life_time") == 0):
                    continue
                try:
                    address = ipaddress.IPv4Address(entry.get("local"))
                except ValueError:
                    continue
                if not (address.is_loopback or address.is_link_local or address.is_unspecified
                        or address.is_multicast or address.is_reserved):
                    addresses.append({"interface": name, "address": str(address)})
        result.update(links=links, network=addresses)
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError):
        pass
    return result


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
    power = "Unavailable"
    try:
        reply = subprocess.run(["vcgencmd", "get_throttled"], check=True, text=True, capture_output=True, timeout=2)
        bits = int(reply.stdout.strip().split("=")[1], 16)
        power = "Undervoltage now" if bits & 1 else "Throttling now" if bits & 0xe else "Earlier power/thermal warning" if bits & 0xf0000 else "Healthy"
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        pass
    return {"ok": True, **visible_releases(), "releases": releases, "job": dict(JOB), **network_status(), "power": power, "clock": clock_status()}


def controller_status(config):
    with urllib.request.urlopen(f'http://127.0.0.1:{config.get("port",8080)}/api/status', timeout=3) as reply:
        state = json.load(reply)
    if not isinstance(state, dict):
        raise ValueError("Studio status is unavailable")
    return state


def transport_busy(state):
    soundcheck = state.get("soundcheck", {})
    return (state.get("armed") is not None or state.get("active") is not None
            or state.get("engine", {}).get("song_recording")
            or state.get("render", {}).get("state") in ("queued", "rendering")
            or any(soundcheck.get(field) for field in ("active", "return_available", "recovery_required"))
            or state.get("stereo_return_active") or state.get("click_return_active")
            or state.get("click_recording_active") or state.get("usb_check", {}).get("recovery_required"))


def require_engine_idle(config, *, allow_stopped=False, require_healthy=False):
    try:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(3)
            client.connect(config.get("socket", "/run/xr18-studio/engine.sock"))
            client.sendall(b'{"command":"status"}\n')
            with client.makefile("rb") as f:
                engine = json.loads(f.readline(65536))
    except (FileNotFoundError, ConnectionRefusedError):
        if allow_stopped and unit_properties(RECOVERY_UNITS["engine"], "ActiveState").get("ActiveState") in OFFLINE:
            return
        raise
    if (not isinstance(engine, dict) or engine.get("ok") is not True
            or engine.get("mode") != "idle" or engine.get("song_recording")):
        raise ValueError("Audio engine is not idle")
    if require_healthy and engine.get("error"):
        raise ValueError("Audio engine reported a fault")


def require_idle(allow_stopped_engine=False):
    config = studio_config()
    state = controller_status(config)
    if state.get("state") != "maintenance" or transport_busy(state):
        raise ValueError("Recorder must be idle with live routing restored")
    require_engine_idle(config, allow_stopped=allow_stopped_engine)
    return config


def unit_properties(unit, *names):
    arguments = [f"--property={name}" for name in names]
    return dict(line.split("=", 1) for line in run("systemctl", "show", *arguments, unit).splitlines() if "=" in line)


class MountProblem(ValueError):
    def __init__(self, state, message):
        super().__init__(message)
        self.state = state


def mount_options(options):
    if not options:
        raise MountProblem("unverified", "Recording mount options could not be read.")
    names = {item.split("=", 1)[0].strip().lower() for item in options.split(",")}
    if names & {"force", "remove_hiberfile", "loop", "bind", "rbind", "remount"}:
        raise MountProblem("unsafe-config", "The recording volume requires safe mount options. Check the mount configuration.")
    return names


def verify_recording_device(device, source):
    # The by-UUID link alone cannot distinguish duplicate disks. Count all
    # matches, then check the UUID of the specific node behind this link.
    try:
        target = device.resolve(strict=True)
        info = device.stat()
    except FileNotFoundError:
        raise MountProblem("missing", "Recording drive not detected. Check its USB cable and power.") from None
    if not target.is_relative_to("/dev") or not stat.S_ISBLK(info.st_mode):
        raise MountProblem("wrong-volume", "The configured UUID does not identify a recording device.")
    identifiers = run("lsblk", "-rno", "UUID").lower().splitlines()
    matches = identifiers.count(device.name.lower())
    if matches > 1:
        raise MountProblem("ambiguous", "Multiple drives have the recording UUID. Connect only the intended drive.")
    if not matches:
        raise MountProblem("unverified", "The recording UUID could not be verified in the device list.")
    actual = run("lsblk", "--nodeps", "-rno", "UUID", "--", str(target))
    if not actual:
        raise MountProblem("unverified", "The recording device UUID could not be read.")
    if actual.lower() != device.name.lower():
        raise MountProblem("wrong-volume", "The recording device UUID does not match Studio.")
    try:
        source_target = source.resolve(strict=True)
        source_info = source.stat()
    except FileNotFoundError:
        raise MountProblem("wrong-volume", "The configured mount points to a missing device.") from None
    if (not source_target.is_relative_to("/dev") or not stat.S_ISBLK(source_info.st_mode)
            or source_info.st_rdev != info.st_rdev or device.stat().st_rdev != info.st_rdev):
        raise MountProblem("wrong-volume", "The mount unit points to a different recording device.")


def recording_mount(config):
    drive, uuid = config.get("drive", ""), config.get("drive_uuid", "")
    if (config.get("require_mount", True) is not True or not isinstance(drive, str) or not isinstance(uuid, str)
            or not re.fullmatch(r"/mnt/[A-Za-z0-9_-]+", drive)
            or not re.fullmatch(r"[A-Za-z0-9-]+", uuid) or Path(drive).resolve() != Path(drive)):
        raise MountProblem("unsafe-config", "The configured recording mount cannot be verified.")
    device = Path("/dev/disk/by-uuid") / uuid
    unit = run("systemd-escape", "--path", "--suffix=mount", drive)
    properties = unit_properties(unit, "What", "Where", "Type", "Options", "SourcePath")
    source = Path(properties.get("What", ""))
    filesystem = properties.get("Type")
    if (properties.get("Where") != drive or filesystem not in {"ntfs3", "ext4"}
            or not source.is_relative_to("/dev") or ".." in source.parts
            or "ro" in mount_options(properties.get("Options"))):
        raise MountProblem("unsafe-config", "The systemd mount does not match the configured recording volume and safe mount options.")

    # Once mounted, systemd can show the kernel device in What even when
    # fstab pins a UUID. Require independent evidence of that persistent pin.
    if properties.get("SourcePath") == "/etc/fstab":
        rows = run("findmnt", "--fstab", "--mountpoint", drive, "--noheadings", "--output=SOURCE,FSTYPE,OPTIONS").splitlines()
        entry = rows[0].split() if len(rows) == 1 else []
        if (len(entry) != 3 or entry[0] not in {f"UUID={uuid}", str(device)}
                or entry[1] != filesystem or "ro" in mount_options(entry[2])):
            raise MountProblem("unsafe-config", "Check the recording UUID, driver and options in /etc/fstab.")
    elif source != device:
        raise MountProblem("unsafe-config", "The mount unit must identify the recording volume by its configured UUID.")
    verify_recording_device(device, source)
    return Path(drive), device, unit, filesystem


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
    details = run("findmnt", "--mountpoint", str(drive), "--noheadings", "--output=UUID,FSTYPE,FSROOT,OPTIONS").split()
    if len(details) != 4:
        return "unverified", "The recording mount details could not be verified."
    uuid, driver, root, options = details
    if uuid.lower() != device.name.lower() or driver != filesystem:
        return "wrong-volume", "The mounted UUID or filesystem driver does not match the recording configuration."
    if root != "/":
        return "unsafe-config", "The recording path must mount the root of the recording filesystem."
    names = mount_options(options)
    if "rw" not in names or "ro" in names:
        return "read-only", "The recording volume is mounted read-only."
    # The appliance service can lack CAP_SETUID. Let systemd run this fixed,
    # non-writing probe as Studio instead of changing the helper's privileges.
    # Treat launcher, account and timeout failures as inconclusive.
    try:
        writable = subprocess.run([
            "/usr/bin/systemd-run", "--quiet", "--wait", "--pipe", "--collect",
            "-p", "User=xr18-studio", "-p", "Group=xr18-studio",
            "-p", "NoNewPrivileges=yes", "-p", "RuntimeMaxSec=3s",
            "/usr/bin/test", "-w", str(drive),
        ], timeout=4, capture_output=True)
    except (OSError, subprocess.SubprocessError):
        writable = None
    if writable is None or writable.stderr or writable.returncode not in (0, 1):
        return "unverified", "Could not check the Recorder service's write permission."
    if writable.returncode == 1:
        return "read-only", "The Recorder service does not have write permission on the mounted drive."
    return "ready", "The expected recording volume is mounted read-write."


def record_activation(state):
    # Best effort only. The recovery journal, never this diagnostic receipt,
    # controls rollback. Don't store a release name, error text or wall time.
    if state not in ACTIVATIONS:
        return
    try:
        event = {"state": state, "boot": boot_id(), "monotonic_ms": int(time.monotonic() * 1000)}
        persist(STATE / "activation.json", event)
    except (OSError, ValueError, OverflowError):
        pass


def activation_status():
    result = {"state": "unknown", "monotonic_ms": 0, "same_boot": False}
    try:
        pending = (STATE / "pending.json").exists()
        if pending:
            result["state"] = "pending"
        receipt = STATE / "activation.json"
        if not receipt.exists():
            return result if pending else {**result, "state": "none"}
        if not receipt.is_file() or receipt.is_symlink() or receipt.stat().st_size > 1024:
            return result
        data = json.loads(receipt.read_text())
        if not isinstance(data, dict) or set(data) != {"state", "boot", "monotonic_ms"}:
            return result
        state, stamp = data["state"], data["monotonic_ms"]
        if (not isinstance(state, str) or state not in ACTIVATIONS
                or not isinstance(data["boot"], str) or not data["boot"]
                or type(stamp) is not int or not 0 <= stamp < 2**53
                or pending != (state in ("pending", "rollback_failed"))):
            return result
        return {"state": state, "monotonic_ms": stamp, "same_boot": data["boot"] == boot_id()}
    except (OSError, ValueError, RecursionError):
        return result


def support_status():
    # An independent monitor polls this during capture. No mount checks, drive
    # probes or service changes, and no raw systemctl output on the socket.
    services = dict.fromkeys(SUPPORT_UNITS, "unknown")
    names = {unit: key for key, unit in SUPPORT_UNITS.items()}
    try:
        raw = subprocess.run(["systemctl", "show", "--property=Id", "--property=ActiveState", *names],
                             check=True, text=True, capture_output=True, timeout=2).stdout
        for block in raw.split("\n\n"):
            props = dict(row.split("=", 1) for row in block.splitlines() if "=" in row)
            key = names.get(props.get("Id"))
            if key and props.get("ActiveState") in UNIT_STATES:
                services[key] = props["ActiveState"]
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    network = network_status()
    return {"ok": True, "services": services, "links": network["links"], "network": network["network"],
            "activation": activation_status()}


def recovery_status():
    services = {key: unit_properties(unit, "ActiveState").get("ActiveState", "unknown")
                for key, unit in RECOVERY_UNITS.items()}
    try:
        drive, device, _, filesystem = recording_mount(studio_config())
        state, message = inspect_mount(drive, device, filesystem)
        present = device.exists() and stat.S_ISBLK(device.stat().st_mode)
    except MountProblem as error:
        state, present, filesystem, message = error.state, False, "", str(error)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        state, present, filesystem = "unverified", False, ""
        message = "The configured recording mount could not be inspected."
    available = (present and state in UNMOUNTED and all(services[key] in OFFLINE for key in ("engine", "sharing"))
                 and not LOCK.locked())
    return {"ok": True, **network_status(), "services": services, "drive": {"state": state, "message": message},
            "can_retry": available, "can_check": available and Path(DRIVE_CHECKERS[filesystem][0]).is_file(),
            "job": dict(JOB), "activation": activation_status()}


def studio_config():
    return tomllib.loads(Path("/etc/xr18-studio.toml").read_text())["studio"]


def require_storage_services_offline():
    for key in ("engine", "sharing"):
        if unit_properties(RECOVERY_UNITS[key], "ActiveState").get("ActiveState") not in OFFLINE:
            raise ValueError("Stop the recording engine and file share before using drive maintenance.")


def check_drive():
    config = studio_config()
    drive, device, _, filesystem = recording_mount(config)
    if drive.is_mount():
        raise ValueError("Check Drive requires the recording volume to be unmounted. Stop using the drive and safely eject it first.")
    require_storage_services_offline()
    command = DRIVE_CHECKERS[filesystem]
    if not Path(command[0]).is_file():
        raise ValueError("The required read-only filesystem checker is unavailable on the Pi.")
    try:
        # An exclusive read-only block descriptor prevents another kernel mount and pins the device across USB changes.
        descriptor = os.open(device.resolve(strict=True), os.O_RDONLY | os.O_EXCL | os.O_NOFOLLOW)
    except FileNotFoundError:
        raise ValueError("Recording drive not detected. Check its USB cable and power.") from None
    except OSError as error:
        if error.errno == errno.EBUSY:
            raise ValueError("The recording volume is mounted or in use. Safely eject it before running Check Drive.") from None
        raise
    try:
        info = os.fstat(descriptor)
        # Recheck the unique UUID against the pinned device after opening it.
        verified_drive, verified_device, _, verified_fs = recording_mount(config)
        if ((verified_drive, verified_device, verified_fs) != (drive, device, filesystem)
                or not stat.S_ISBLK(info.st_mode) or device.stat().st_rdev != info.st_rdev):
            raise ValueError("The configured recording volume changed. Check the drive and try again.")
        probe = json.loads(run("/usr/bin/lsblk", "--nodeps", "--json", "--output", "FSTYPE,MOUNTPOINTS", "--", str(device)))
        volumes = probe.get("blockdevices", [])
        if len(volumes) != 1 or volumes[0].get("fstype") != ("ntfs" if filesystem == "ntfs3" else "ext4"):
            raise ValueError("The recording volume’s filesystem does not match the Studio configuration.")
        if any(volumes[0].get("mountpoints") or ()):
            raise ValueError("The recording volume is mounted elsewhere. Unmount it before running Check Drive.")
        ntfs = filesystem == "ntfs3"
        result = subprocess.run([*command, f"/proc/self/fd/{descriptor}"], pass_fds=(descriptor,),
                                stdin=subprocess.DEVNULL, text=True, errors="replace",
                                stdout=subprocess.PIPE if ntfs else subprocess.DEVNULL,
                                stderr=subprocess.STDOUT if ntfs else subprocess.DEVNULL, timeout=45 if ntfs else 300)
        if device.stat().st_rdev != info.st_rdev:
            raise ValueError("The recording volume changed during the check. The result is inconclusive.")
    except subprocess.TimeoutExpired:
        raise ValueError("The read-only filesystem check timed out. The result is inconclusive.") from None
    except FileNotFoundError:
        raise ValueError("The recording volume or its checker became unavailable. The result is inconclusive.") from None
    finally:
        os.close(descriptor)
    return drive_check_result(filesystem, result.returncode, result.stdout or "")


def drive_check_result(filesystem, status, output):
    if filesystem == "ext4":
        if status == 0:
            return "The read-only ext4 check found no filesystem errors. Choose Retry Drive to try mounting it."
        if status > 0 and status & 4:
            raise ValueError("The ext4 check found filesystem errors. Back up readable recordings and have the unmounted volume repaired on Linux.")
        raise ValueError("The ext4 check could not finish. Check the drive’s connection or have the volume diagnosed on Linux.")
    mismatch = re.search(r"\$MFTMirr does not match \$MFT \(record ([0-9]{1,8})\)", output)
    if mismatch:
        raise ValueError(f"NTFS metadata mismatch at record {mismatch[1]}. {NTFS_REPAIR}")
    if re.search(r"\b(dirty|hibernat\w*)\b", output, re.IGNORECASE):
        raise ValueError(f"The NTFS volume is marked dirty or hibernated. {NTFS_REPAIR}")
    if re.search(r"input/output error|\bI/O error\b", output, re.IGNORECASE):
        raise ValueError("The drive reported a read error. Check its USB cable and power. Back up readable recordings before attempting repair.")
    if status != 0:
        raise ValueError(f"The basic NTFS check could not complete. {NTFS_REPAIR}")
    return "The basic read-only NTFS check reported no issue. If Retry Drive still fails, check the volume in Windows."


def retry_drive():
    config = studio_config()
    drive, device, unit, filesystem = recording_mount(config)
    state, message = inspect_mount(drive, device, filesystem)
    if state == "ready":
        return "Recording drive is already mounted."
    if state not in UNMOUNTED or not stat.S_ISBLK(device.stat().st_mode):
        raise ValueError(message)
    require_storage_services_offline()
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
    # Studio may have been slow to answer. Require the same verified
    # configuration and a unique device immediately before starting the unit.
    if recording_mount(config) != (drive, device, unit, filesystem):
        raise ValueError("The recording mount changed during the idle check. Try again.")
    # Start exactly the configured mount unit, with its existing options.
    try:
        run("systemctl", "start", unit)
    except (OSError, subprocess.SubprocessError):
        _, message = mount_problem(device, filesystem)
        raise ValueError(message) from None
    # A USB device can be replaced while systemd waits for the mount.
    drive, device, _, filesystem = recording_mount(config)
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


def visible_releases():
    # A running candidate can still be awaiting qualification. Keep its
    # rollback target available in Setup without publishing a false success.
    try:
        pending = json.loads((STATE / "pending.json").read_text())
    except FileNotFoundError:
        return releases_state()
    return {"current": (BASE / "current").resolve().name,
            "previous": pending["old"]["current"], "activation_pending": True}


def require_release_drive(config):
    drive, device, _, filesystem = recording_mount(config)
    state, message = inspect_mount(drive, device, filesystem)
    if state != "ready":
        raise ValueError(message)


def require_release_ready(config, expected):
    state = controller_status(config)
    soundcheck = state.get("soundcheck")
    engine = state.get("engine")
    if (state.get("state") != expected or transport_busy(state)
            or not isinstance(soundcheck, dict) or soundcheck.get("return_available") is not False
            or state.get("engine_online") is not True or not isinstance(engine, dict)
            or engine.get("mode") != "idle" or engine.get("error")
            or "storage_error" not in state or state["storage_error"]):
        raise ValueError("Check Studio transport, engine, recording drive and Return Live")
    for service in ("web", "engine"):
        unit = unit_properties(RECOVERY_UNITS[service], "ActiveState", "FreezerState")
        if unit.get("ActiveState") != "active" or unit.get("FreezerState") != "running":
            raise ValueError("Studio and audio engine services must be active and running")
    require_release_drive(config)
    require_engine_idle(config, require_healthy=True)


def wait_for_release(config):
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            require_release_ready(config, "idle")
        except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
            time.sleep(.5)
        else:
            if time.monotonic() <= deadline:
                return
    raise ValueError("Recorder did not become ready within 90 seconds")


def clear_pending():
    (STATE / "pending.json").unlink()
    fd = os.open(STATE, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def validate_ledger(record):
    if (not isinstance(record, dict) or not valid_release_id(record.get("current"))
            or (record.get("previous") != "" and not valid_release_id(record.get("previous")))):
        raise ValueError("Invalid release ledger")


class RollbackDeferred(ValueError):
    """Preserve a possible writer and let the operator retry from Setup."""


def recover_pending():
    try:
        _restore_pending()
    except RollbackDeferred:
        record_activation("pending")
        raise
    except Exception:
        record_activation("rollback_failed")
        raise
    record_activation("rolled_back")


def _restore_pending():
    """The helper may itself have restarted while the candidate was in use."""
    journal = json.loads((STATE / "pending.json").read_text())
    if not isinstance(journal, dict) or "old" not in journal or not valid_release_id(journal.get("target")):
        raise ValueError("Invalid pending release record")
    original, target = journal["old"], journal["target"]
    validate_ledger(original)
    fallback = verify_release(original["current"])
    current = BASE / "current"
    # Either durable write might already be visible. An unrelated selection
    # or ledger is never authority to stop the recorder or replace its link.
    if (not current.is_symlink() or current.resolve() not in (fallback, fallback.parent / target)
            or releases_state() not in (original, {"current": target, "previous": original["current"]})):
        raise ValueError("The pending rollback no longer matches the installed release")
    config = studio_config()
    try:
        # A failed web start can leave no controller to query. Never kill
        # an unconfirmed writer, even if the switch exceeded its deadline.
        try:
            state = controller_status(config)
        except OSError:
            state = None
        if state is not None and (transport_busy(state) or state.get("state") not in ("idle", "maintenance")):
            raise ValueError("Studio transport may still be active")
        require_engine_idle(config, allow_stopped=True)
    except (OSError, ValueError, AttributeError, TypeError, subprocess.SubprocessError) as error:
        raise RollbackDeferred("Rollback deferred. Confirm Stop and Return Live, then use Restore previous release in Setup.") from error
    run("systemctl", "stop", "xr18-web", "xr18-engine")
    select_release(original["current"])
    # A directory sync can fail after the new releases.json is already visible.
    persist(STATE / "releases.json", original)
    run("systemctl", "start", "xr18-engine", "xr18-web")
    wait_for_release(config)
    clear_pending()


def switch_release(name, *, expected="idle", rollback=False):
    if (STATE / "pending.json").exists():
        raise ValueError("Resolve the pending rollback before installing another release")
    old = releases_state()
    validate_ledger(old)
    verify_release(name)
    if (BASE / "current").resolve() != verify_release(old["current"]):
        raise ValueError("The active release does not match the rollback record")
    config = studio_config()
    require_release_ready(config, expected)
    # Durable recovery intent precedes any service or symlink change.
    persist(STATE / "pending.json", {"old": old, "target": name})
    record_activation("pending")
    try:
        run("systemctl", "stop", "xr18-web", "xr18-engine")
        select_release(name)
        run("systemctl", "start", "xr18-engine", "xr18-web")
        wait_for_release(config)
        persist(STATE / "releases.json", {"current": name, "previous": old["current"]})
    except BaseException as error:
        recover_pending()
        if isinstance(error, ValueError):
            raise ValueError(f"{error}. Previous release restored and checked.") from error
        raise
    clear_pending()
    record_activation("rolled_back" if rollback else "accepted")


def eject_drive(config):
    drive, device, _, filesystem = recording_mount(config)
    state, message = inspect_mount(drive, device, filesystem)
    if state != "ready":
        raise ValueError(message)
    if not drive.is_mount() or run("findmnt", "-n", "-o", "UUID", "--target", str(drive)).lower() != config["drive_uuid"].lower():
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
        if op in DRIVE_ACTIONS:
            message = retry_drive() if op == "retry_drive" else check_drive()
            JOB = {"state": "complete", "message": message}
            return
        if op in POWER_COMMANDS:
            run("systemctl", POWER_COMMANDS[op])
            message = "Restart requested" if op == "restart" else "Shutdown requested"
        elif op == "eject":
            eject_drive(config)
            message = "Recording drive safely ejected. It can now be unplugged."
        else:
            if op == "rollback" and (STATE / "pending.json").exists():
                recover_pending()
            else:
                switch_release(name, expected="maintenance", rollback=op == "rollback")
            message = f"Release {name} installed"
        JOB = {"state": "complete", "message": message}
    except Exception as error:
        message = str(error) if op not in DRIVE_ACTIONS or isinstance(error, ValueError) else "The Pi could not complete the drive operation. Check the connection and try again."
        if op in ("update", "rollback") and (STATE / "pending.json").exists():
            message = "Rollback pending. Check the drive, Stop and Return Live, then use Roll back in Setup."
        JOB = {"state": "failed", "message": message}
    finally:
        LOCK.release()


def handle(request):
    if not isinstance(request, dict):
        raise ValueError("Invalid appliance request")
    op = request.get("op")
    if request == {"op": "support_status"}:
        return support_status()
    if request == {"op": "recovery_status"}:
        return recovery_status()
    if isinstance(op, str) and op in DRIVE_ACTIONS and request == {"op": op}:
        if time.monotonic() < RECOVERY_AFTER.get(op, 0):
            raise ValueError("Wait a few seconds before repeating this drive operation.")
        if not LOCK.acquire(blocking=False):
            raise ValueError("Another maintenance operation is running.")
        try:
            RECOVERY_AFTER[op] = time.monotonic() + 8
            JOB.update(state="running", message=DRIVE_ACTIONS[op])
            threading.Thread(target=perform, args=(op,), daemon=True).start()
            return {"ok": True, "job": dict(JOB)}
        except BaseException:
            LOCK.release()
            raise
    if set(request) - ({"op", "unix_ms", "requested_ns"} if op == "clock" else {"op", "release"}):
        raise ValueError("Invalid appliance request")
    if op == "status":
        return status()
    if op not in ("restart", "shutdown", "eject", "update", "rollback", "clock"):
        raise ValueError("Unsupported appliance operation")
    if op == "clock":
        validate_clock(request.get("unix_ms"))
    if not LOCK.acquire(blocking=False):
        raise ValueError("Another maintenance operation is running")
    deferred = False
    try:
        config = require_idle(allow_stopped_engine=op in POWER_COMMANDS)
        if op == "clock":
            set_clock(request["unix_ms"], request.get("requested_ns"))
            JOB.update(state="complete", message="Pi clock set from your device")
            return status()
        name = request.get("release", "")
        if op in ("update", "rollback"):
            visible = visible_releases()
            if op == "rollback":
                name = visible["previous"]
            elif visible.get("activation_pending"):
                raise ValueError("Resolve the pending rollback before installing another release")
            require_release_drive(config)
            verify_release(name)
            if name == visible["current"] and not visible.get("activation_pending"):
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
        try:
            recover_pending()
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            JOB.update(state="failed", message="Rollback pending. Check Studio and the drive, then use Restore previous release in Setup.")
        else:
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
