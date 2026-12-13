#!/usr/bin/env python3
"""Install a LAN-only read-only SMB share of the mounted recording drive."""
import argparse
from contextlib import suppress
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import subprocess
import tempfile


def run(*args, **kwargs):
    return subprocess.run(args, check=True, text=True, **kwargs)


def allowed_lans(config):
    spec = importlib.util.spec_from_file_location("share_control", Path(__file__).with_name("share-control.py"))
    control = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(control)
    # Reinstalling during a network outage or on another LAN must never
    # expand the guest ACL or discard the owner's existing permitted networks.
    original = config.read_text() if config.exists() else ""
    managed = re.search(r"(?ms)^# BEGIN XR18 STUDIO SHARE\n(.*?)^# END XR18 STUDIO SHARE", original)
    try:
        if managed:
            rows = re.findall(r"(?im)^[ \t]*hosts allow[ \t]*=(.*)$", managed.group(1))
            if len(rows) != 1:
                raise SystemExit("Check the managed share's permitted LANs before reinstalling.")
            permitted = [v for v in rows[0].split() if v != "127.0.0.1"]
        else:
            interfaces = json.loads(run("ip", "-j", "-4", "address", "show", capture_output=True, timeout=2).stdout)
            permitted = [str(address.network) for address in control.addresses(interfaces)]
        return [str(network) for network in control.networks(permitted)]
    except ValueError as error:
        raise SystemExit(str(error)) from error


def recording_share(path, nets, check):
    return f"""
[XR18-Drive]
    comment = XR18 recording drive (read only)
    path = {path}
    browseable = yes
    guest ok = yes
    guest only = yes
    read only = yes
    write list =
    admin users =
    force user = xr18-studio
    hosts allow = 127.0.0.1 {" ".join(sorted(nets))}
    hosts deny = ALL
    follow symlinks = no
    wide links = no
    oplocks = no
    level2 oplocks = no
    root preexec = {check}
    root preexec close = yes
"""


def replace_file(path, data, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fchmod(stream.fileno(), mode)
            os.fsync(stream.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def install_files(files, activate):
    previous = {}
    for path in files:
        if path.is_symlink():
            raise SystemExit(f"Refusing to replace linked configuration file {path}")
        previous[path] = (path.read_bytes(), stat.S_IMODE(path.stat().st_mode)) if path.exists() else None
    replaced = []
    try:
        for path, (data, mode) in files.items():
            replace_file(path, data, mode)
            replaced.append(path)
        activate()
    except BaseException:
        for path in reversed(replaced):
            if previous[path] is None:
                path.unlink(missing_ok=True)
            else:
                replace_file(path, *previous[path])
        with suppress(OSError, subprocess.CalledProcessError):
            run("systemctl", "daemon-reload")
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("uuid", help="Expected recording-drive filesystem UUID")
    parser.add_argument("--drive", default="/mnt/xr18")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--direct-only", action="store_false", dest="legacy_netbios",
                      help="Use direct SMB on port 445 without starting the optional NetBIOS service (default).")
    mode.add_argument("--legacy-netbios", action="store_true",
                      help="Also enable legacy NetBIOS discovery on this dedicated recorder.")
    parser.set_defaults(legacy_netbios=False)
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error("Run with sudo on the Pi")
    drive = Path(args.drive).resolve(strict=True)
    if (drive == Path("/") or not re.fullmatch(r"/[A-Za-z0-9_./-]+", str(drive))
            or not re.fullmatch(r"[A-Za-z0-9-]+", args.uuid)):
        parser.error("Invalid recording mount point or UUID")
    actual = run("findmnt", "-n", "-o", "UUID", "--mountpoint", str(drive), capture_output=True).stdout.strip()
    if actual != args.uuid:
        parser.error("The mounted drive UUID does not match; nothing changed")
    run("id", "xr18-studio", stdout=subprocess.DEVNULL)
    run("runuser", "-u", "xr18-studio", "--", "test", "-w", str(drive))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    config = Path("/etc/samba/smb.conf")
    nets = allowed_lans(config)
    if not config.exists() or not shutil.which("smbd") or not shutil.which("testparm"):
        env = {**os.environ, "DEBIAN_FRONTEND": "noninteractive"}
        run("apt-get", "update", env=env)
        run("apt-get", "install", "-y", "--no-install-recommends", "samba", "smbclient", env=env)
    original = config.read_text()
    was_managed = "# BEGIN XR18 STUDIO SHARE" in original
    was_enabled = subprocess.run(["systemctl", "is-enabled", "smbd"], capture_output=True, text=True).stdout.strip() == "enabled"
    cleaned = re.sub(r"(?ms)^# BEGIN XR18 STUDIO SHARE\n.*?^# END XR18 STUDIO SHARE\n?", "", original)
    if ("# BEGIN XR18 STUDIO SHARE" in cleaned or "# END XR18 STUDIO SHARE" in cleaned
            or original.count("# BEGIN XR18 STUDIO SHARE") > 1):
        raise SystemExit("Inspect malformed Studio share markers before replacing the configuration.")
    if re.search(r"(?im)^\s*\[XR18-Drive\]", cleaned):
        raise SystemExit("An unmanaged XR18-Drive share already exists. Inspect it before replacing it.")
    check = Path("/usr/local/libexec/xr18-share-check")
    guard = ("#!/bin/sh\nset -eu\nactual=$(/usr/bin/findmnt -n -o UUID --mountpoint "
             + shlex.quote(str(drive)) + ')\ntest "$actual" = ' + shlex.quote(args.uuid) + "\n")
    files = {check: (guard.encode(), 0o755)}
    block = f"""
# BEGIN XR18 STUDIO SHARE
[global]
    netbios name = XR18-STUDIO
    map to guest = Bad User
    usershare allow guests = no
    server min protocol = SMB2_02
    smb ports = 445
    bind interfaces only = no
    multicast dns register = yes
    disable netbios = {'no' if args.legacy_netbios else 'yes'}
    load printers = no
    disable spoolss = yes
"""
    block += recording_share(drive, nets, check)
    candidate = cleaned.rstrip() + "\n" + block + "# END XR18 STUDIO SHARE\n"
    # Validate before touching the running configuration or its connection checks.
    with tempfile.NamedTemporaryFile(mode="w", dir=config.parent) as staged:
        staged.write(candidate)
        staged.flush()
        run("testparm", "-s", staged.name)
    mount_unit = run("systemd-escape", "--path", "--suffix=mount", str(drive), capture_output=True).stdout.strip()
    dropin = Path("/etc/systemd/system/smbd.service.d/xr18-drive.conf")
    settings = (f"[Unit]\nRequiresMountsFor={drive}\nBindsTo={mount_unit}\nAfter={mount_unit}\n"
                f"[Service]\nReadOnlyPaths={drive}\n")
    files[dropin] = (settings.encode(), 0o644)
    source = Path(__file__).parent
    helper = Path("/usr/local/libexec/xr18-share-control.py")
    files[helper] = ((source / "share-control.py").read_bytes(), 0o755)
    for name in ("xr18-share-control.service", "xr18-share-control.socket"):
        files[Path("/etc/systemd/system") / name] = ((source / name).read_bytes(), 0o644)
    files[config] = (candidate.encode(), stat.S_IMODE(config.stat().st_mode))
    policy = {"read_only": True, "legacy_discovery": args.legacy_netbios, "nets": nets}
    for key, path in (("config", config), ("guard", check), ("unit", dropin)):
        policy[key] = hashlib.sha256(files[path][0]).hexdigest()
    files[config.with_name("xr18-share.json")] = (json.dumps(policy).encode(), 0o600)
    replace_file(config.with_name(f"smb.conf.before-xr18-{stamp}"), original.encode(), 0o600)

    def activate():
        run("systemctl", "daemon-reload")
        run("systemctl", "enable", "--now", "xr18-share-control.socket")
        run("systemctl", "try-restart", "xr18-share-control.service")
        if not was_managed or was_enabled:
            run("systemctl", "enable", "smbd")
            run("systemctl", "restart", "smbd")
        else:
            run("systemctl", "disable", "--now", "smbd")

    install_files(files, activate)
    # Debian's vendor smbd orders itself after nmbd if both start. Leave
    # the vendor unit and the host's network-online ordering untouched.
    verb = "enable" if args.legacy_netbios else "disable"
    try:
        run("systemctl", verb, "--now", "nmbd.service", timeout=10)
    except (OSError, subprocess.SubprocessError):
        print("Warning: could not change legacy NetBIOS discovery. Check nmbd.service before reboot.")
    try:
        run("systemctl", "is-active", "--quiet", "avahi-daemon.service", timeout=2)
    except (OSError, subprocess.SubprocessError):
        print("Warning: Avahi is unavailable. Connect directly by the permitted Pi IP address instead of .local.")
    print(r"Read-only share configured at \\xr18-soundengineer.local\XR18-Drive")
    print("Allowed local subnets: " + ", ".join(sorted(nets)))


if __name__ == "__main__":
    main()
