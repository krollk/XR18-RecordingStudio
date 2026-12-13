"""Private, short-lived uploads for exact-recording research."""
import asyncio
import hashlib
import json
import re
import shutil
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from .song_reference import command
from .songs import song_file_io
from .storage import StudioError, atomic_json


MAX_UPLOAD_BYTES = 128 * 1024 * 1024
MAX_DURATION = 900
UPLOAD_TTL = 86400


def upload_id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{32}', value):
        raise StudioError('Invalid audio upload ID.', 400)
    return value


def demuxer(header):
    if header.startswith((b'RIFF', b'RF64')) and header[8:12] == b'WAVE':
        return 'wav'
    if header.startswith(b'fLaC'):
        return 'flac'
    if header.startswith(b'ID3') or len(header) > 1 and header[0] == 255 and header[1] & 224 == 224:
        return 'mp3'
    if header[4:8] == b'ftyp':
        return 'mov'
    raise StudioError('Choose WAV, FLAC, MP3 or M4A audio.', 415)


class ReferenceUploads:
    def __init__(self, root, *, songs=None):
        self.songs = songs
        self.root = Path(root)
        self.lock = asyncio.Lock()

    def purge(self):
        if not self.root.is_dir():
            return
        cutoff = time.time() - UPLOAD_TTL
        for folder in self.root.iterdir():
            if not re.fullmatch(r'[0-9a-f]{32}', folder.name) or folder.is_symlink() or not folder.is_dir():
                continue
            if folder.stat().st_mtime < cutoff:
                (folder/'reference-manifest.json').unlink(missing_ok=True)
                (folder/'reference.webm').unlink(missing_ok=True)
                folder.rmdir()

    async def receive(self, request):
        if request.content_type != 'application/octet-stream':
            raise StudioError('Send the selected file as audio bytes.', 415)
        if request.content_length is not None and request.content_length > MAX_UPLOAD_BYTES:
            raise StudioError('Audio files can be up to 128 MiB.', 413)
        if self.lock.locked():
            raise StudioError('An audio file is already being prepared. Try again when it finishes.', 409)
        async with self.lock:
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.purge()
            if shutil.disk_usage(self.root).free < MAX_UPLOAD_BYTES + 256 * 1024 * 1024:
                raise StudioError('Free some Pi storage before uploading audio.', 507)
            with tempfile.TemporaryDirectory(dir=self.root) as scratch:
                folder = Path(scratch)
                source, audio = folder/'input', folder/'reference.webm'
                digest = hashlib.sha256()
                size = 0
                try:
                    async with asyncio.timeout(180):
                        with source.open('xb') as stream:
                            async for chunk in request.content.iter_chunked(65536):
                                if self.songs is not None:
                                    self.songs.require_processing()
                                size += len(chunk)
                                if size > MAX_UPLOAD_BYTES:
                                    raise StudioError('Audio files can be up to 128 MiB.', 413)
                                await song_file_io(stream.write, chunk)
                                digest.update(chunk)
                    if self.songs is not None:
                        self.songs.require_processing()
                    with source.open('rb') as stream:
                        codec = demuxer(stream.read(12))
                    # Demux only the identified audio container and deny network protocols.
                    await command(['ffmpeg','-nostdin','-v','error','-protocol_whitelist','file,pipe',
                        '-f',codec,'-i',source,'-map','0:a:0','-vn','-sn','-dn','-map_metadata','-1',
                        '-t',str(MAX_DURATION + 1),'-ar','48000','-ac','2',
                        '-c:a','libopus','-b:a','128k','-vbr','off',audio], timeout=120)
                    raw = await command(['ffprobe','-v','error','-show_entries','format=duration',
                                         '-of','json',audio], timeout=15)
                    duration = float(json.loads(raw)['format']['duration'])
                except TimeoutError:
                    raise StudioError('Audio upload or conversion timed out.', 408) from None
                except StudioError as error:
                    if error.status in (409, 413, 415):
                        raise
                    raise StudioError('Could not decode the selected audio file.', 422) from None
                except (OSError, KeyError, ValueError):
                    raise StudioError('Could not decode the selected audio file.', 422) from None
                if not 0 < duration <= MAX_DURATION + .01:
                    raise StudioError('Choose audio no longer than 15 minutes.', 422)
                if not 0 < audio.stat().st_size <= 25 * 1024 * 1024:
                    raise StudioError('Normalized audio is too large for analysis.', 422)
                fingerprint = await song_file_io(lambda: hashlib.sha256(audio.read_bytes()).hexdigest())
                identifier = uuid4().hex
                target = self.root/identifier
                target.mkdir(mode=0o700)
                try:
                    audio.replace(target/audio.name)
                    manifest = {'upload_id':identifier,'selection':'user_file','url':None,
                        'original_audio_sha256':digest.hexdigest(),
                        'audio_sha256':fingerprint,
                        'decoded_duration_seconds':duration,'analysis_offset_seconds':0}
                    atomic_json(target/'reference-manifest.json', manifest)
                except BaseException:
                    (target/audio.name).unlink(missing_ok=True)
                    target.rmdir()
                    raise
                return {'upload_id':identifier,'duration_seconds':duration}

    def claim(self, identifier, job):
        source = self.root/upload_id(identifier)
        target = job/'reference'
        if target.exists():
            manifest = json.loads((target/'reference-manifest.json').read_text(encoding='utf8'))
            if manifest.get('upload_id') == identifier:
                return
            raise StudioError('This job already has a different audio reference.', 409)
        try:
            if source.stat().st_mtime < time.time() - UPLOAD_TTL:
                raise FileNotFoundError
            source.rename(target)
        except FileNotFoundError:
            raise StudioError('Audio upload expired or has already been used. Choose the file again.', 404) from None
