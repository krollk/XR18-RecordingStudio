#!/usr/bin/env python3
"""Choose the recording drive and start or resume the Studio installer."""
import argparse
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys


STATE = Path("/var/lib/xr18-studio-install")
DEFAULT_DEVICE = "hw:CARD=XR18,DEV=0"


def probe(*command, allowed=(0,)):
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode not in allowed:
        raise ValueError(result.stderr.strip() or f"Could not run {command[0]}")
    return result.stdout


def recording_volumes(devices):
    def descendants(device):
        yield device
        for child in device.get("children", []):
            yield from descendants(child)

    def mounts(device):
        return set(filter(None, device.get("mountpoints") or []))

    volumes = []
    for disk in devices:
        if disk["type"] not in {"disk", "part"}:
            continue
        members = list(descendants(disk))
        if any(point == "/" or point == "/boot" or point.startswith("/boot/")
               for device in members for point in mounts(device)):
            continue
        volumes.extend(device for device in members
                       if device["type"] in {"disk", "part"}
                       and device.get("uuid") and device.get("fstype") in {"ext4", "ntfs"}
                       and mounts(device) <= {"/mnt/xr18"})
    return volumes


def choose(title, options, *, confirm=False):
    if len(options) == 1 and not confirm:
        return 0
    choices = {str(index + 1): index for index in range(len(options))}
    print(f"Select the {title}.")
    for number, index in choices.items():
        print(f"  {number}) {options[index]}")
    while True:
        answer = input("Enter a number, or q to stop: ").strip().lower()
        if answer in {"", "q"}:
            raise EOFError
        if answer in choices:
            return choices[answer]
        print("Choose one of the numbers shown.")


def choose_install_inputs():
    devices = json.loads(probe("lsblk", "--json", "--tree", "--output",
                               "PATH,TYPE,SIZE,FSTYPE,UUID,LABEL,MOUNTPOINTS"))
    volumes = recording_volumes(devices["blockdevices"])
    if not volumes:
        raise ValueError("Connect an ext4 or NTFS recording drive. Unmount it first if you mounted it elsewhere.")
    volumes_by_name = [
        f"{volume['path']}  {volume['size']}  {volume['fstype']} "
        + (f"({volume['label']!r})" if volume.get("label") else "")
        for volume in volumes
    ]
    drive = volumes[choose("recording drive", volumes_by_name, confirm=True)]

    interfaces = json.loads(probe("ip", "-j", "-4", "address", "show", "up"))
    addresses = [(address["local"], interface["ifname"]) for interface in interfaces
                 for address in interface.get("addr_info", []) if address["scope"] == "global"]
    if not addresses:
        raise ValueError("Connect the Pi to the recording network and try again.")
    index = choose("Pi network address", [f"{address} ({interface})" for address, interface in addresses])
    address = addresses[index][0]

    capture_devices = probe("arecord", "-L", allowed=(0, 1)).splitlines()
    xr18 = sorted({line for line in capture_devices
                   if re.fullmatch(r"hw:CARD=[^,]*XR18[^,]*,DEV=[0-9]+", line, re.IGNORECASE)})
    device = xr18[choose("XR18 audio device", xr18)] if xr18 else DEFAULT_DEVICE
    if not xr18:
        print(f"XR18 USB audio is not detected yet. Using {device}. Check the mixer before recording.")

    hostname = socket.gethostname().split(".")[0].lower() + ".local"
    return {"drive_uuid": drive["uuid"], "address": address, "hostname": hostname,
            "device": device, "mixer_ip": ""}


def saved_inputs():
    if not STATE.exists():
        return None
    info = STATE.stat()
    if STATE.is_symlink() or info.st_uid != 0 or info.st_mode & 0o077:
        raise ValueError(f"{STATE} must be owned by root and private")
    stamp = STATE / "progress.json"
    if not stamp.exists():
        return None
    return json.loads(stamp.read_text(encoding="utf-8"))["inputs"]


def main():
    if os.geteuid() != 0:
        print("Run this launcher with sudo.", file=sys.stderr)
        return 1
    try:
        inputs = saved_inputs()
        if inputs is None:
            inputs = choose_install_inputs()
            print(f"Starting Studio setup at {inputs['address']} ({inputs['hostname']}).", flush=True)
        else:
            print("Resuming the saved Studio setup.", flush=True)
        fields = ("drive_uuid", "address", "hostname", "device", "mixer_ip")
        arguments = [part for field in fields for part in
                     (f"--{field.replace('_', '-')}", inputs[field])]
        installer = Path(__file__).resolve().with_name("install-appliance.py")
        os.execv(sys.executable, [sys.executable, str(installer), *arguments])
    except (EOFError, KeyboardInterrupt):
        print("Studio setup cancelled.", file=sys.stderr)
    except (OSError, ValueError, KeyError) as exc:
        print(f"Studio setup could not start: {exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    raise SystemExit(main())
