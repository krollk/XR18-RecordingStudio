import asyncio
import json
from .storage import StudioError


class Engine:
    def __init__(self, socket):
        self.socket = socket

    async def call(self, command, **values):
        writer = None
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_unix_connection(self.socket), 3)
            writer.write((json.dumps({"command": command, **values}) + "\n").encode())
            await writer.drain()
            raw = await asyncio.wait_for(reader.readline(), 15)
            reply = json.loads(raw)
            if not reply.get("ok"):
                raise StudioError(reply.get("error", "Audio engine rejected command"))
            return reply
        except (OSError, asyncio.TimeoutError, ValueError) as error:
            raise StudioError(f"Audio engine unavailable: {error}") from error
        finally:
            if writer:
                writer.close()
                await writer.wait_closed()

