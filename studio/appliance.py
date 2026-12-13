import asyncio
import contextlib
import json
from .storage import StudioError


class Appliance:
    def __init__(self, path):
        self.path = path
        self.state = {"available": False, "releases": [], "current": "", "previous": "",
                      "links": None, "network": []}

    async def call(self, op, **values):
        writer = None
        try:
            async with asyncio.timeout(25):
                reader, writer = await asyncio.open_unix_connection(self.path, limit=262144)
                writer.write(json.dumps({"op": op, **values}).encode() + b"\n")
                await writer.drain()
                value = json.loads(await reader.readline())
                if not value.get("ok"):
                    raise StudioError(value.get("error", "Appliance action failed"))
                self.state = {**value, "available": True}
                return self.state
        except (OSError, ValueError, TimeoutError, StudioError) as error:
            if op == "status" or not isinstance(error, StudioError):
                self.state = {**self.state, "available": False, "links": None, "network": []}
            if isinstance(error, StudioError):
                raise
            raise StudioError("Appliance controls are unavailable") from error
        finally:
            if writer:
                writer.close()
                with contextlib.suppress(OSError):
                    await writer.wait_closed()
