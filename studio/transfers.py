"""Share a small HTTP read budget between browsers while capture owns the drive."""
import asyncio

from aiohttp import web

from .storage import StudioError


# Starting values for the appliance trial, not a measured USB capacity.
CHUNK = 64 * 1024
CAPTURE_BYTES_PER_SECOND = 1024 * 1024


class Transfers:
    def __init__(self, studio):
        self.studio = studio
        self.archives = asyncio.Semaphore(2)
        self.files = asyncio.Semaphore(4)
        self.lookups = asyncio.Semaphore(2)
        self._turn = asyncio.Lock()
        self._next = 0

    async def pace(self, size):
        # Recheck on every block. A download can predate Arm by many minutes.
        if not self.studio.capture_protected:
            return
        async with self._turn:
            if not self.studio.capture_protected:
                return
            clock = asyncio.get_running_loop().time
            delay = self._next - clock()
            if delay > 0:
                await asyncio.sleep(delay)
            # Never bank unused credit during a client stall. Neither the drive
            # nor a socket is held under this lock.
            self._next = clock() + size / CAPTURE_BYTES_PER_SECOND

    async def pin(self, read):
        """Resolve a generation and its metadata before acquiring its pin."""
        studio = self.studio
        async with self.lookups:
            for _ in range(3):
                async with studio.lock:
                    if studio.state == 'backing-up':
                        raise StudioError('Wait for the backup operation before downloading')
                    if not studio.capture_protected:
                        # Serialise with rename, deletion, overwrite and backup.
                        result = await asyncio.to_thread(read)
                        studio.storage.pin(result[0])
                        return result
                    # Capture already excludes library changes. A slow metadata
                    # read must leave Stop free to commit a replacement take.
                    active, armed, state = studio.active, studio.armed, studio.state
                result = await asyncio.to_thread(read)
                async with studio.lock:
                    if (studio.active is active and studio.armed is armed and studio.state == state
                            and studio.capture_protected):
                        studio.storage.pin(result[0])
                        return result
                    # The selected generation might have changed during Stop.
            raise StudioError('Transport changed. Retry the download.', 409)


class AudioResponse(web.FileResponse):
    """Keep aiohttp's validation, ranges, conditional requests and HEAD handling."""

    def __init__(self, transfers, path, *, directory=None, headers=None):
        super().__init__(path, headers=headers)
        self.transfers = transfers
        self.directory = directory

    async def prepare(self, request):
        try:
            async with self.transfers.files:
                return await super().prepare(request)
        finally:
            if self.directory is not None:
                self.transfers.studio.storage.unpin(self.directory, defer_cleanup=True)
                self.directory = None

    async def _sendfile(self, request, fobj, offset, count):
        # aiohttp 3.x delegates the validated body range here. A single kernel
        # sendfile for the entire range cannot slow down if a recording starts.
        writer = await web.StreamResponse.prepare(self, request)
        if offset:
            await asyncio.to_thread(fobj.seek, offset)
        while count:
            size = min(CHUNK, count)
            await self.transfers.pace(size)
            data = await asyncio.to_thread(fobj.read, size)
            if not data:
                raise ConnectionResetError('The audio file ended during download')
            async with asyncio.timeout(30):
                await writer.write(data)
            count -= len(data)
        await self.write_eof()
        return writer
