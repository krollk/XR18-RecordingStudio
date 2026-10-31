"""Read channel labels using argument-free OSC queries (never mixer writes)."""
import ipaddress
import socket
import time


def osc_string(value):
    raw = value.encode("utf-8") + b"\0"
    return raw + b"\0" * (-len(raw) % 4)


def query(address):
    return osc_string(address) + osc_string(",")


def parse_strings(data):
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
    if not tags.startswith(",") or any(tag != "s" for tag in tags[1:]):
        raise ValueError("Expected OSC strings")
    return address, [string() for _ in tags[1:]]


def read_names(host, port=10024, timeout=0.8):
    """Complete snapshot or failure; retries lost datagrams once within a bounded wait."""
    ip = str(ipaddress.IPv4Address(host))
    paths = [f"/ch/{i:02d}/config/name" for i in range(1, 17)] + ["/rtn/aux/config/name"]
    pending = set(paths + ["/xinfo"])
    replies = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("0.0.0.0", 0))
        for _ in range(2):
            for path in sorted(pending):
                sock.sendto(query(path), (ip, port))
            deadline = time.monotonic() + timeout
            while pending and time.monotonic() < deadline:
                sock.settimeout(max(0.001, deadline - time.monotonic()))
                try:
                    raw, peer = sock.recvfrom(4096)
                except socket.timeout:
                    break
                if peer != (ip, port):
                    continue
                try:
                    path, values = parse_strings(raw)
                except (ValueError, UnicodeError):
                    continue
                if path in pending and values:
                    replies[path] = values
                    pending.remove(path)
            if not pending:
                break
    if pending:
        raise OSError(f"XR18 at {ip} did not return all input names; keeping previous names")
    if not any(value.startswith("XR18") for value in replies["/xinfo"]):
        raise OSError(f"Device at {ip} did not identify itself as an XR18")
    channels = []
    for number in range(1, 19):
        label = replies[paths[min(number - 1, 16)]][0].strip()
        if number >= 17 and label:
            label += " L" if number == 17 else " R"
        # Keep labels suitable for the same metadata contract as manually entered names.
        label = "".join(c for c in label if c.isprintable())[:80]
        channels.append({"input": number, "name": label or f"Input {number}"})
    return channels
