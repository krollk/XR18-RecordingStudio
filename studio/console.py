"""Read-only XR18 discovery and bounded reconnection; never sends mixer writes."""
import asyncio
import ipaddress
import math
from pathlib import Path
import socket
import struct
import time

from .mixer import query, parse_strings
from .routing import RoutingClient
from .storage import atomic_json, read_json, utcnow


CONTROL_TIMEOUT = 3.0


def read_identity(host):
    with RoutingClient(host, timeout=.25) as client:
        return {"device": client.device()}


def interfaces():
    # AF_INET ioctls work within the service's existing address-family sandbox;
    # subprocess `ip`/getifaddrs may require the deliberately unavailable netlink.
    import fcntl
    result = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        for line in Path("/proc/net/dev").read_text().splitlines()[2:]:
            name = line.split(":", 1)[0].strip()
            request = struct.pack("256s", name.encode()[:15])
            try:
                flags = struct.unpack_from("H", fcntl.ioctl(sock, 0x8913, request), 16)[0]
                if flags & 3 != 3:
                    continue
                local = socket.inet_ntoa(fcntl.ioctl(sock, 0x8915, request)[20:24])
                broadcast = socket.inet_ntoa(fcntl.ioctl(sock, 0x8919, request)[20:24])
                result.append((local, broadcast))
            except OSError:
                continue
    return result


def discover(hint="", expected=None, *, timeout=1.2, networks=None, port=10024):
    """Query each attached IPv4 LAN, retry once, and accept only XR18 identities."""
    networks = interfaces() if networks is None else networks
    found, sockets = {}, []
    try:
        for local, broadcast in networks:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.bind((local, 0))
            sock.setblocking(False)
            sockets.append((sock, broadcast))
        if not sockets:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind(("0.0.0.0", 0)); sock.setblocking(False)
            sockets.append((sock, None))
        for _ in range(2):
            for sock, broadcast in sockets:
                for address in {hint, broadcast} - {"", None}:
                    sock.sendto(query("/xinfo"), (address, port))
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                for sock, _ in sockets:
                    try:
                        raw, peer = sock.recvfrom(4096)
                        path, values = parse_strings(raw)
                    except (BlockingIOError, ValueError, UnicodeError):
                        continue
                    if peer[1] == port and path == "/xinfo" and len(values) >= 3 and values[2].startswith("XR18"):
                        if not expected or values[1] == expected:
                            found[peer[0]] = {"ip": peer[0], "device": values[1], "model": values[2]}
                time.sleep(.01)
            if found:
                break
    finally:
        for sock, _ in sockets:
            sock.close()
    if len(found) != 1:
        if found:
            raise OSError("Multiple XR18 consoles found. Enter the intended mixer IP in Settings")
        raise OSError("XR18 not found on the Pi's connected networks. Check console power, Ethernet/Wi-Fi and mixer IP in Settings")
    return next(iter(found.values()))


class ConsoleLink:
    def __init__(self, hint, path, expected=None):
        self.path = Path(path)
        self.ip, self.expected = hint, expected
        self.lock = asyncio.Lock()
        self.next_attempt = 0
        self.last_identity = None
        self.failures = 0
        self.state = {"state": "checking" if hint else "disabled", "ip": hint, "device": expected,
                      "error": None, "last_seen": None, "retry_seconds": 0}
        try:
            saved = read_json(self.path)
            ipaddress.IPv4Address(saved["ip"])
            if saved.get("device") and (not expected or saved["device"] == expected):
                self.ip, self.expected = saved["ip"], saved["device"]
                self.state.update(ip=self.ip, device=self.expected)
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def observation(self):
        now = time.monotonic()
        age = None if self.last_identity is None else max(0, int((now - self.last_identity) * 1000))
        result = {**self.state, "last_read_age_ms": age,
                  "retry_seconds": max(0, math.ceil(self.next_attempt - now))}
        if result["state"] == "online" and (age is None or age >= CONTROL_TIMEOUT * 1000):
            result.update(state="stale", error="Waiting for a fresh XR18 identity check.")
        return result

    def online(self, device=None):
        # A name list or meter packet is not proof of the desk's identity.
        if not device:
            return
        if self.expected and device != self.expected:
            self.offline("Mixer identity changed")
            raise OSError("The responding console does not match the saved XR18 identity")
        self.expected = device
        self.last_identity = time.monotonic()
        self.failures, self.next_attempt = 0, 0
        self.state.update(state="online", ip=self.ip, device=self.expected, error=None, last_seen=utcnow(), retry_seconds=0)

    def offline(self, error):
        self.state.update(state="offline", error=str(error))

    async def recover(self, error=None, *, hint=None, force=False):
        async with self.lock:
            if hint is not None:
                ipaddress.IPv4Address(hint)
            if not force and (time.monotonic() < self.next_attempt or (self.ip and ipaddress.IPv4Address(self.ip).is_loopback)):
                raise OSError(str(error or self.state["error"] or "Console reconnect is waiting to retry"))
            self.state.update(state="searching", error=str(error) if error else None)
            try:
                result = await asyncio.to_thread(discover, hint or self.ip, self.expected)
                ipaddress.IPv4Address(result["ip"])
                if self.expected and result["device"] != self.expected:
                    raise OSError("The responding console does not match the saved XR18 identity")
                # Persist only a verified identity/address, never an untested user hint.
                await asyncio.to_thread(atomic_json, self.path, result)
                self.ip = result["ip"]
                self.online(result["device"])
                return self.ip
            except (OSError, ValueError) as failure:
                self.failures += 1
                delay = min(30, 2 ** min(self.failures, 5))
                self.next_attempt = time.monotonic() + delay
                self.state.update(state="offline", error=str(failure), retry_seconds=delay)
                raise OSError(str(failure)) from failure
