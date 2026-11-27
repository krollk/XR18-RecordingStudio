#!/usr/bin/env python3
"""Check a first visit using the client's own DNS and trusted CA bundle."""
import argparse
import asyncio
from ipaddress import IPv4Address
import socket
import ssl

import aiohttp


async def verify(host, lan):
    addresses = {item[4][0] for item in socket.getaddrinfo(host, 8443, type=socket.SOCK_STREAM)}
    if addresses != {str(lan)}:
        raise RuntimeError(f"Expected {lan} from local DNS, got {sorted(addresses)}")
    print(f"Client DNS resolved {host} to {lan}")
    ca = ssl.create_default_context()
    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=ca),
                                     timeout=aiohttp.ClientTimeout(total=12)) as client:
        for path, marker in [("/", "<html"), ("/recovery/", "Recovery")]:
            async with client.get(f"https://{host}:8443{path}", allow_redirects=False) as reply:
                body = await reply.text()
                if reply.status != 200 or marker not in body:
                    raise RuntimeError(f"Unexpected Studio response on {path}: HTTP {reply.status}")
                print(f"Trusted HTTPS {path} returned HTTP 200")
        async with client.ws_connect(f"wss://{host}:8443/ws") as ws:
            message = await asyncio.wait_for(ws.receive_json(), timeout=6)
            if not isinstance(message, dict) or not message:
                raise RuntimeError("Expected a Studio WebSocket message")
            print("Trusted WSS received a Studio message")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hostname")
    parser.add_argument("lan", type=IPv4Address)
    args = parser.parse_args()
    asyncio.run(verify(args.hostname, args.lan))
