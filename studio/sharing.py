"""Unprivileged client for the Pi's narrowly scoped SMB control socket."""
import asyncio
import json
import contextlib

from .storage import StudioError


class Sharing:
    def __init__(self, path):
        self.path = path
        self.lock = asyncio.Lock()
        self.state = {"available": False, "enabled": False, "active": False,
                      "path": r"\\xr18-soundengineer.local\XR18-Drive", "error": None}

    async def _request(self, payload):
        writer = None
        try:
            async with asyncio.timeout(15):
                reader, writer = await asyncio.open_unix_connection(self.path, limit=8192)
                writer.write(json.dumps(payload).encode() + b"\n")
                await writer.drain()
                response = json.loads(await reader.readline())
                if not isinstance(response, dict) or any(type(response.get(key)) is not bool for key in ("enabled", "active")):
                    raise ValueError("Invalid sharing status")
                self.state = {"available": True, "enabled": response["enabled"],
                              "active": response["active"], "path": self.state["path"],
                              "error": response.get("error")}
                if not response.get("ok"):
                    raise StudioError(response.get("error") or "Sharing change failed")
        except StudioError:
            raise
        except (OSError, TimeoutError, ValueError) as error:
            self.state = {**self.state, "available": False, "error": "Windows sharing control is unavailable"}
            raise StudioError(self.state["error"]) from error
        finally:
            if writer:
                writer.close()
                with contextlib.suppress(OSError):
                    await writer.wait_closed()

    async def refresh(self):
        async with self.lock:
            await self._request({"op": "status"})

    async def set_enabled(self, enabled):
        if type(enabled) is not bool:
            raise StudioError("Sharing enabled must be true or false", 400)
        async with self.lock:
            await self._request({"op": "set", "enabled": enabled})
