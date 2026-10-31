#!/usr/bin/env python3
"""Advertise the recorder on its chosen IPv4 LAN, avoiding other interface addresses."""
import argparse
import configparser
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def run(*args, **kwargs):
    return subprocess.run(args, check=True, text=True, **kwargs)


def replace_file(path, data):
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interface", required=True, help="Recorder LAN interface, e.g. wlan0 or eth0")
    parser.add_argument("--hostname", default="xr18-soundengineer", help="Local host label without .local")
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error("Run with sudo on the Pi")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,15}", args.interface):
        parser.error("Invalid interface name")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", args.hostname):
        parser.error("Invalid hostname label")
    links = json.loads(run("ip", "-j", "-4", "address", "show", "dev", args.interface, capture_output=True).stdout)
    addresses = [a["local"] for link in links if "UP" in link.get("flags", [])
                 for a in link.get("addr_info", []) if a.get("scope") == "global"]
    if not addresses:
        parser.error("Selected interface has no active LAN IPv4 address; nothing changed")
    path = Path("/etc/avahi/avahi-daemon.conf")
    original = path.read_bytes()
    config = configparser.ConfigParser(interpolation=None)
    config.read_string(original.decode())
    options = {
        "server": {"host-name": args.hostname, "allow-interfaces": args.interface,
                   "deny-interfaces": "", "use-ipv4": "yes", "use-ipv6": "no"},
        "publish": {"disable-publishing": "no", "publish-addresses": "yes",
                    "publish-aaaa-on-ipv4": "no", "publish-a-on-ipv6": "no"},
    }
    for section, values in options.items():
        if not config.has_section(section):
            config.add_section(section)
        for key, value in values.items():
            config.set(section, key, value)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = path.with_name(path.name + ".before-xr18-" + stamp)
    shutil.copy2(path, backup)
    output = io.StringIO()
    config.write(output, space_around_delimiters=False)
    try:
        replace_file(path, output.getvalue().encode())
        run("systemctl", "restart", "avahi-daemon")
        run("systemctl", "is-active", "--quiet", "avahi-daemon")
    except BaseException:
        replace_file(path, original)
        run("systemctl", "restart", "avahi-daemon")
        raise
    run("systemctl", "enable", "avahi-daemon")
    print(f"Advertising {args.hostname}.local on {args.interface}: {', '.join(addresses)}")
    print("Original configuration:", backup)
    print("DHCP address changes will be advertised automatically. Recorder services were not restarted.")


if __name__ == "__main__":
    main()
