#!/usr/bin/env python3
"""Install a LAN-only, writable guest SMB share of the mounted recording drive."""
import argparse
from datetime import datetime, timezone
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess


def run(*args, **kwargs):
    return subprocess.run(args, check=True, text=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("uuid", help="Expected recording-drive filesystem UUID")
    parser.add_argument("--drive", default="/mnt/xr18")
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error("Run with sudo on the Pi")
    drive = Path(args.drive).resolve(strict=True)
    if drive == Path("/") or "\n" in str(drive) or "%" in str(drive):
        parser.error("Invalid recording mount point")
    actual = run("findmnt", "-n", "-o", "UUID", "--mountpoint", str(drive), capture_output=True).stdout.strip()
    if actual != args.uuid:
        parser.error("The mounted drive UUID does not match; nothing changed")
    run("id", "xr18-studio", stdout=subprocess.DEVNULL)
    run("runuser", "-u", "xr18-studio", "--", "test", "-w", str(drive))
    interfaces = json.loads(run("ip", "-j", "-4", "address", "show", capture_output=True).stdout)
    nets = set()
    for interface in interfaces:
        if interface["ifname"] not in ("eth0", "wlan0"):
            continue
        for address in interface.get("addr_info", []):
            if address.get("scope") == "global":
                nets.add(str(ipaddress.ip_network(f'{address["local"]}/{address["prefixlen"]}', strict=False)))
    if not nets:
        parser.error("No local Ethernet/Wi-Fi IPv4 subnet found")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    env = {**os.environ, "DEBIAN_FRONTEND": "noninteractive"}
    run("apt-get", "update", env=env)
    run("apt-get", "install", "-y", "--no-install-recommends", "samba", "smbclient", env=env)
    config = Path("/etc/samba/smb.conf")
    original = config.read_text()
    was_managed = "# BEGIN XR18 STUDIO SHARE" in original
    was_enabled = subprocess.run(["systemctl", "is-enabled", "smbd"], capture_output=True, text=True).stdout.strip() == "enabled"
    config.with_name(f"smb.conf.before-xr18-{stamp}").write_text(original)
    cleaned = re.sub(r"(?ms)^# BEGIN XR18 STUDIO SHARE\n.*?^# END XR18 STUDIO SHARE\n?", "", original)
    if re.search(r"(?im)^\s*\[XR18-Drive\]\s*$", cleaned):
        raise SystemExit("An unmanaged XR18-Drive share already exists; inspect it before replacing it")
    check = Path("/usr/local/libexec/xr18-share-check")
    check.parent.mkdir(parents=True, exist_ok=True)
    check.write_text("#!/bin/sh\n" + 'test "$(/usr/bin/findmnt -n -o UUID --mountpoint '
                     + shlex.quote(str(drive)) + ')" = ' + shlex.quote(args.uuid) + "\n")
    check.chmod(0o755)
    block = f"""
# BEGIN XR18 STUDIO SHARE
[global]
    netbios name = XR18-STUDIO
    map to guest = Bad User
    usershare allow guests = no
    server min protocol = SMB2_02
    smb ports = 445
    load printers = no
    disable spoolss = yes

[XR18-Drive]
    comment = XR18 recording drive - local guest read/write
    path = {drive}
    browseable = yes
    guest ok = yes
    guest only = yes
    read only = no
    force user = xr18-studio
    create mask = 0660
    directory mask = 0770
    hosts allow = 127.0.0.1 {" ".join(sorted(nets))}
    hosts deny = ALL
    follow symlinks = no
    wide links = no
    oplocks = no
    level2 oplocks = no
    root preexec = {check}
    root preexec close = yes
# END XR18 STUDIO SHARE
"""
    config.write_text(cleaned.rstrip() + "\n" + block)
    try:
        run("testparm", "-s", str(config))
    except subprocess.CalledProcessError:
        config.write_text(original)
        raise
    mount_unit = run("systemd-escape", "--path", "--suffix=mount", str(drive), capture_output=True).stdout.strip()
    dropin = Path("/etc/systemd/system/smbd.service.d/xr18-drive.conf")
    dropin.parent.mkdir(parents=True, exist_ok=True)
    dropin.write_text(f"[Unit]\nRequiresMountsFor={drive}\nBindsTo={mount_unit}\nAfter={mount_unit}\n")
    source = Path(__file__).parent
    helper = Path("/usr/local/libexec/xr18-share-control.py")
    shutil.copyfile(source / "share-control.py", helper)
    helper.chmod(0o755)
    for name in ("xr18-share-control.service", "xr18-share-control.socket"):
        shutil.copyfile(source / name, Path("/etc/systemd/system") / name)
    run("systemctl", "daemon-reload")
    if not was_managed or was_enabled:
        run("systemctl", "enable", "smbd")
        run("systemctl", "restart", "smbd")
    else:
        run("systemctl", "disable", "--now", "smbd")
    run("systemctl", "enable", "--now", "xr18-share-control.socket")
    run("systemctl", "try-restart", "xr18-share-control.service")
    print(f"Guest read/write share ready: \\\\xr18-soundengineer.local\\XR18-Drive")
    print("Allowed local subnets: " + ", ".join(sorted(nets)))


if __name__ == "__main__":
    main()
