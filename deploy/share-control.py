#!/usr/bin/env python3
"""Socket-activated root helper: only enable/disable the fixed SMB service."""
import json
import os
import pwd
import socket
import struct
import subprocess


def status():
    enabled = subprocess.run(["systemctl", "is-enabled", "smbd.service"], capture_output=True, text=True, timeout=5)
    active = subprocess.run(["systemctl", "is-active", "smbd.service"], capture_output=True, text=True, timeout=5)
    return {"ok": True, "enabled": enabled.stdout.strip() == "enabled",
            "active": active.stdout.strip() == "active", "error": None}


def handle(request):
    if not isinstance(request, dict):
        raise ValueError("Invalid sharing request")
    if request == {"op": "status"}:
        return status()
    if set(request) != {"op", "enabled"} or request["op"] != "set" or type(request["enabled"]) is not bool:
        raise ValueError("Only sharing status and enable/disable are supported")
    try:
        verb = "enable" if request["enabled"] else "disable"
        result = subprocess.run(["systemctl", verb, "--now", "smbd.service"], capture_output=True, text=True, timeout=10)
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
