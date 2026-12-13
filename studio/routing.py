"""Bounded XR18 OSC routing reads and verified, reversible profile changes."""
import ipaddress
import socket
import struct
import time

from .mixer import osc_string, query


def parse(data):
    offset = 0

    def string():
        nonlocal offset
        end = data.index(0, offset)
        value = data[offset:end].decode("utf-8")
        offset = (end + 4) & ~3
        if offset > len(data):
            raise ValueError("Truncated OSC string")
        return value

    address, tags = string(), string()
    if not tags.startswith(","):
        raise ValueError("Invalid OSC tags")
    values = []
    for tag in tags[1:]:
        if tag == "s":
            values.append(string())
        elif tag in ("i", "f"):
            values.append(struct.unpack_from(">" + tag, data, offset)[0])
            offset += 4
        else:
            raise ValueError("Unsupported OSC tag")
    return address, values


def parameters():
    limits = {}
    for i in range(1, 17):
        limits[f"/ch/{i:02d}/config/insrc"] = 18
        limits[f"/ch/{i:02d}/config/rtnsrc"] = 17
        limits[f"/ch/{i:02d}/preamp/rtnsw"] = 1
    limits["/rtn/aux/config/rtnsrc"] = 8
    limits["/rtn/aux/preamp/rtnsw"] = 1
    for i in range(1, 19):
        limits[f"/routing/usb/{i:02d}/src"] = 37
        limits[f"/routing/usb/{i:02d}/pos"] = 10
    return limits


LIMITS = parameters()
INPUT_SELECTORS = frozenset(p for p in LIMITS if not p.startswith("/routing/usb/"))


def validate(values):
    if set(values) != set(LIMITS):
        raise ValueError("Incomplete routing snapshot")
    if any(type(value) is not int or not 0 <= value <= LIMITS[path] for path, value in values.items()):
        raise ValueError("Invalid routing parameter")
    return values


def profile(mode):
    if mode not in ("recording", "playback"):
        raise ValueError("Choose recording or playback routing")
    result = {}
    for i in range(1, 17):
        result[f"/ch/{i:02d}/config/insrc"] = i - 1
        result[f"/ch/{i:02d}/config/rtnsrc"] = i - 1
        result[f"/ch/{i:02d}/preamp/rtnsw"] = int(mode == "playback")
    result["/rtn/aux/config/rtnsrc"] = 8
    result["/rtn/aux/preamp/rtnsw"] = int(mode == "playback")
    for i in range(1, 19):
        result[f"/routing/usb/{i:02d}/src"] = i - 1
        result[f"/routing/usb/{i:02d}/pos"] = 0  # Analog, before channel processing.
    return result


def identify(values):
    for mode in ("recording", "playback"):
        if values == profile(mode):
            return mode
    return "custom"


def live_inputs(value):
    if not isinstance(value, list) or any(type(n) is not int or not 1 <= n <= 18 for n in value) or len(set(value)) != len(value):
        raise ValueError("Choose unique live inputs from 1 to 18")
    if (17 in value) != (18 in value):
        raise ValueError("Aux inputs 17 and 18 must stay live together")
    return sorted(value)


def hybrid_profile(inputs, live):
    """Return selected channels to saved live sources, retaining all other USB returns."""
    inputs = live_inputs(inputs)
    validate(live)
    result = profile("playback")
    for n in inputs:
        prefix = f"/ch/{n:02d}/" if n <= 16 else "/rtn/aux/"
        if live[prefix + "preamp/rtnsw"] != 0:
            raise ValueError(f"Input {n} was not an analogue live input in the saved routing")
        result.update({k: v for k, v in live.items() if k.startswith(prefix)})
    return result


class RoutingClient:
    def __init__(self, host, port=10024, timeout=.7):
        self.peer = (str(ipaddress.IPv4Address(host)), port)
        self.timeout = timeout

    def __enter__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", 0))
        return self

    def __exit__(self, *args):
        self.sock.close()

    def drain(self):
        self.sock.setblocking(False)
        try:
            for _ in range(512):
                self.sock.recvfrom(4096)
        except BlockingIOError:
            pass

    def read(self, paths):
        # Read replies between batches so a full console snapshot does not
        # overflow the queue and wait for a timeout before the retry.
        ordered = sorted(set(paths))
        replies = {}
        for start in range(0, len(ordered), 32):
            self.drain()
            replies.update(self._read_batch(set(ordered[start:start + 32])))
        return replies

    def _read_batch(self, pending):
        replies = {}
        for _ in range(3):
            for path in sorted(pending):
                self.sock.sendto(query(path), self.peer)
                time.sleep(.002)  # Avoid overflowing the mixer's control receive queue.
            deadline = time.monotonic() + self.timeout
            while pending and time.monotonic() < deadline:
                self.sock.settimeout(max(.001, deadline - time.monotonic()))
                try:
                    data, peer = self.sock.recvfrom(4096)
                except socket.timeout:
                    break
                if peer != self.peer:
                    continue
                try:
                    path, values = parse(data)
                except (ValueError, UnicodeError, struct.error):
                    continue
                if path in pending and values:
                    replies[path] = values
                    pending.remove(path)
            if not pending:
                return replies
        raise OSError(f"XR18 routing read timed out ({len(pending)} unanswered queries: {', '.join(sorted(pending)[:4])})")

    def device(self):
        info = self.read(["/xinfo"])["/xinfo"]
        if len(info) < 3 or any(not isinstance(v, str) for v in info[:3]) or not info[2].startswith("XR18"):
            raise OSError("Routing control requires a device identifying as XR18")
        if not info[1].strip():
            raise RoutingFailure("Missing XR18 routing identity")
        return info[1]

    def snapshot(self):
        device = self.device()
        raw = self.read(LIMITS)
        values = validate({path: reply[0] for path, reply in raw.items()})
        return {"device": device, "values": values}

    def write(self, target, *, current=None, scope=None, expected=None):
        validate(target)
        # Configure assignments first; switch input sources last.
        paths = sorted(target if scope is None else scope, key=lambda path: (path.endswith("/rtnsw"), path))
        remaining = paths if current is None else [path for path in paths if current[path] != target[path]]
        if not remaining:
            return  # The fresh, complete snapshot already verifies this route.
        for _ in range(3):
            if expected and self.device() != expected:
                raise RoutingFailure("Mixer identity changed. Verify routing in X AIR.")
            for path in remaining:
                self.sock.sendto(osc_string(path) + osc_string(",i") + struct.pack(">i", target[path]), self.peer)
                time.sleep(.005)
            time.sleep(.03)
            # A separate query socket cannot mistake delayed write echoes for
            # readback: echoes go to this writer's old source port.
            with RoutingClient(self.peer[0], self.peer[1], self.timeout) as verifier:
                actual = verifier.read(paths)
                if expected and verifier.device() != expected:
                    raise RoutingFailure("Mixer identity changed during verification. Check routing in X AIR.")
            remaining = [path for path in paths if actual[path] != [target[path]]]
            if current and any(actual[p] != [current[p]] for p in remaining):
                raise RoutingFailure("Routing changed on the mixer. Check the input selectors in X AIR.")
            if not remaining:
                return
        raise OSError("XR18 did not confirm all routing changes")


def read_routing(host):
    with RoutingClient(host) as client:
        return client.snapshot()


class RoutingFailure(OSError):
    pass


def apply_routing(host, target, save_before, expected_device=None):
    """Save the complete prior state durably before any writes; rollback on failure."""
    validate(target)
    with RoutingClient(host) as client:
        before = client.snapshot()
        if expected_device and before["device"] != expected_device:
            raise RoutingFailure("Saved routing belongs to a different mixer; nothing changed")
        # The callback may narrow the write and verification scope. In particular,
        # input restoration must never retry (or roll back) unrelated USB sends.
        scope = save_before(before)
        device = before["device"]
        try:
            client.write(target, current=before["values"], scope=scope, expected=device)
        except RoutingFailure:
            raise  # A replacement desk or external edit is not ours to undo.
        except (OSError, ValueError) as error:
            try:
                actual = client.snapshot()
                paths = target if scope is None else scope
                if actual["device"] != device or any(
                    actual["values"][p] not in (before["values"][p], target[p]) for p in paths
                ):
                    raise RoutingFailure("Unexpected mixer or routing during rollback")
                client.write(before["values"], current=actual["values"], scope=scope, expected=device)
            except (OSError, ValueError):
                raise RoutingFailure(f"Routing change failed: {error}. Restore was not confirmed. Check X AIR.") from error
            raise RoutingFailure(f"Routing change failed: {error}. Previous routing restored and verified") from error
        return {"device": device, "values": dict(target)}
