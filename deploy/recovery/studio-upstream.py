"""Run the selected Studio release behind its private HTTPS gateway socket."""
import argparse
import asyncio
import contextlib
import grp
import ipaddress
import logging
import os
from pathlib import Path
import signal
import socket
import sys

from aiohttp import web


UPSTREAM = Path("/run/xr18-gateway-web/studio.sock")


@web.middleware
async def gateway_connection(request, handler):
    transport = request.transport
    connection = transport.get_extra_info("socket") if transport else None
    if connection is not None and connection.family == socket.AF_UNIX:
        try:
            address = str(ipaddress.ip_address(request.headers.get("X-XR18-Client-IP", "")))
        except ValueError:
            raise web.HTTPBadRequest(text="Invalid Studio gateway connection") from None
        request = request.clone(scheme="https", remote=address)
    return await handler(request)


async def serve(config, app):
    app.middlewares.insert(0, gateway_connection)
    runner = web.AppRunner(app)
    loop = asyncio.get_running_loop()
    stopped = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stopped.set)
    try:
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", config.port).start()
        await web.UnixSite(runner, str(UPSTREAM)).start()
        os.chown(UPSTREAM, -1, grp.getgrnam("www-data").gr_gid)
        UPSTREAM.chmod(0o660)
        await stopped.wait()
    finally:
        try:
            await runner.cleanup()
        finally:
            with contextlib.suppress(FileNotFoundError):
                UPSTREAM.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="/etc/xr18-studio.toml")
    args = parser.parse_args()
    # systemd sets the working directory to the selected release or the base installation.
    sys.path.insert(0, os.getcwd())
    from studio.web import Config, create_app

    config = Config.load(args.config)
    logging.basicConfig(level=logging.INFO)
    asyncio.run(serve(config, create_app(config)))


if __name__ == "__main__":
    main()
