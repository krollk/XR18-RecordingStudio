#!/usr/bin/env python3
"""Socket-activated root helper: only enable/disable the fixed SMB service."""
import hashlib
import ipaddress
import json
from pathlib import Path
import os
import pwd
import socket
import struct
import subprocess


def networks(values):
    """Accept only explicit private IPv4 LANs. Never infer a wider subnet."""
    private = [ipaddress.IPv4Network(s) for s in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
    result = set()
    for value in values:
        net = ipaddress.IPv4Network(value)
        if not any(net.subnet_of(block) for block in private):
            raise ValueError("Check the permitted recording LANs before enabling guest access.")
        result.add(net)
    if not result:
        raise ValueError("No permitted recording LANs found.")
    return sorted(result)


def addresses(interfaces):
    for link in interfaces:
        if link["ifname"] not in {"eth0", "wlan0"}:
            continue
        flags = link.get("flags", [])
        if ("UP" not in flags or "NO-CARRIER" in flags or link.get("operstate") in ("DOWN", "LOWERLAYERDOWN")
                or ("LOWER_UP" not in flags and link.get("operstate") != "UP")):
            continue
        for addr in link.get("addr_info", []):
            if (addr.get("scope") != "global" or addr.get("family") != "inet" or addr.get("tentative")
                    or addr.get("dadfailed") or addr.get("deprecated") or addr.get("valid_life_time") == 0):
                continue
            address = ipaddress.IPv4Interface(f'{addr["local"]}/{addr["prefixlen"]}')
            if not (address.ip.is_link_local or address.ip.is_loopback or address.ip.is_multicast
                    or address.ip.is_unspecified or address.ip.is_reserved):
                yield address


def policy():
    # The installer records only the three fixed, validated files. Requests
    # cannot supply a path, a subnet or the desired read/write policy.
    unknown = {"read_only": None, "legacy_discovery": None, "nets": []}
    try:
        info = json.loads(Path("/etc/samba/xr18-share.json").read_text())
        for key, path in (("config", "/etc/samba/smb.conf"),
                          ("guard", "/usr/local/libexec/xr18-share-check"),
                          ("unit", "/etc/systemd/system/smbd.service.d/xr18-drive.conf")):
            if hashlib.sha256(Path(path).read_bytes()).hexdigest() != info[key]:
                return unknown
        if info["read_only"] is not True or type(info["legacy_discovery"]) is not bool:
            return unknown
        return {"read_only": True, "legacy_discovery": info["legacy_discovery"], "nets": networks(info["nets"])}
    except (OSError, ValueError, KeyError, TypeError):
        return unknown


def local_network(nets):
    if not nets:
        return "unknown", []
    try:
        result = subprocess.run(["ip", "-j", "-4", "address", "show"], capture_output=True, text=True,
                                timeout=1, check=True)
        current = list(addresses(json.loads(result.stdout)))
        allowed = sorted({str(a.ip) for a in current if any(a.ip in n for n in nets)})
        return ("ready" if allowed else "different-subnet" if current else "waiting"), allowed
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        return "unknown", []


def avahi_state():
    try:
        result = subprocess.run(["systemctl", "is-active", "avahi-daemon.service"],
                                capture_output=True, text=True, timeout=1)
        state = result.stdout.strip()
        return state if state in ("active", "inactive") else "inactive" if state == "failed" else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def status():
    enabled = subprocess.run(["systemctl", "is-enabled", "smbd.service"], capture_output=True, text=True, timeout=1)
    active = subprocess.run(["systemctl", "is-active", "smbd.service"], capture_output=True, text=True, timeout=1)
    installed = policy()
    network, ips = local_network(installed["nets"])
    return {"ok": True, "enabled": enabled.stdout.strip() == "enabled",
            "active": active.stdout.strip() == "active", "error": None,
            "read_only": installed["read_only"], "legacy_discovery": installed["legacy_discovery"],
            "avahi": avahi_state(), "network": network, "addresses": ips}


def handle(request):
    if not isinstance(request, dict):
        raise ValueError("Invalid sharing request")
    if request == {"op": "status"}:
        return status()
    if set(request) != {"op", "enabled"} or request["op"] != "set" or type(request["enabled"]) is not bool:
        raise ValueError("Only sharing status and enable/disable are supported")
    try:
        if request["enabled"] and policy()["read_only"] is not True:
            return {**status(), "ok": False, "error": "Read-only sharing could not be verified. Reinstall the managed share before enabling it."}
        verb = "enable" if request["enabled"] else "disable"
        result = subprocess.run(["systemctl", verb, "--now", "smbd.service"], capture_output=True, text=True, timeout=8)
        current = status()
        if result.returncode or current["enabled"] != request["enabled"] or current["active"] != request["enabled"]:
            current.update(ok=False, error=result.stderr.strip()[-700:] or "SMB service did not reach the requested state")
        return current
    except subprocess.TimeoutExpired:
        current = status()
        current.update(ok=False, error="Sharing change timed out; check the recording drive and service")
        return current


def main():
    if os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "1":
        raise SystemExit("Start through xr18-share-control.socket")
    allowed_uid = pwd.getpwnam("xr18-studio").pw_uid
    with socket.socket(fileno=3) as listener:
        while True:
            connection, _ = listener.accept()
            with connection:
                connection.settimeout(3)
                try:
                    _, uid, _ = struct.unpack("3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                    if uid not in (0, allowed_uid):
                        raise ValueError("Sharing control is restricted to the studio service")
                    data = b""
                    while b"\n" not in data and len(data) <= 2048:
                        chunk = connection.recv(2048)
                        if not chunk:
                            raise ValueError("Incomplete request")
                        data += chunk
                    if len(data) > 2048:
                        raise ValueError("Sharing request too large")
                    response = handle(json.loads(data.split(b"\n", 1)[0]))
                except (OSError, ValueError, subprocess.TimeoutExpired) as error:
                    response = {"ok": False, "enabled": False, "active": False, "error": str(error)}
                try:
                    connection.sendall(json.dumps(response).encode() + b"\n")
                except OSError:
                    pass


if __name__ == "__main__":
    main()
