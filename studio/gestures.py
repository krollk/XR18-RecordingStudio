"""Short editing leases; disconnected clients never own a control indefinitely."""
import time
from .storage import StudioError
from .edits import EditConflict


class Leases:
    def __init__(self):
        self.items = {}

    def claim(self, key, payload, revision):
        owner = payload.get("owner")
        if not isinstance(owner, str) or not 8 <= len(owner) <= 80:
            raise StudioError("Invalid control owner", 400)
        now = time.monotonic()
        old = self.items.get(key)
        if old and old[1] > now and old[0] != owner:
            raise StudioError("Another browser is adjusting this mix. Try again when it finishes.", 409)
        if payload.get("revision") != revision:
            raise EditConflict()
        self.items[key] = (owner, now + 2)

    def release(self, key):
        self.items.pop(key, None)

    def active(self, key):
        value = self.items.get(key)
        return value is not None and value[1] > time.monotonic()

    def clear(self):
        self.items.clear()
