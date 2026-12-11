"""Derived offline assets, with six independently decodable stereo streams per chunk."""

import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

from .reference_stems import RATE, SOURCES, ffmpeg, item
from .practice_pcm import pcm_directory
from .song_reference_store import digest
from .storage import StudioError, atomic_json, sync_dir


FORMAT = 'opus-v1'
CONTEXT = RATE * 120 // 1000
FRAME_BYTES = len(SOURCES) * 4


def read_context(path, frames, *, tail=False):
    with path.open('rb') as audio:
        if tail:
            audio.seek(-frames * FRAME_BYTES, 2)
        return audio.read(frames * FRAME_BYTES)


def opus_frames(data):
    # The first page contains OpusHead and the final page carries the exact
    # end position, including the encoder pre-skip and excluding tail padding.
    if len(data) < 47 or data[:4] != b'OggS' or data[26] != 1 or data[28:36] != b'OpusHead':
        raise StudioError('A practice stream is missing its Opus header.', 503)
    skip = struct.unpack_from('<H', data, 38)[0]
    offset = 0
    while offset + 27 <= len(data) and data[offset:offset + 4] == b'OggS':
        segments = offset + 27 + data[offset + 26]
        end = segments + sum(data[offset + 27:segments])
        if end == len(data) and data[offset + 5] & 4:
            return struct.unpack_from('<Q', data, offset + 6)[0] - skip
        offset = end
    raise StudioError('A practice stream is missing its Opus end position.', 503)


def encode(raw, stage, output, frames, checkpoint):
    split = ';'.join(
        f'[0:a]pan=stereo|c0=c{i * 2}|c1=c{i * 2 + 1}[s{i}]' for i in range(len(SOURCES))
    )
    streams = [stage / f'{name}.opus' for name in SOURCES]
    args = ['-f', 's16le', '-ar', RATE, '-ac', len(SOURCES) * 2, '-i', raw,
            '-filter_complex_threads', '1', '-filter_complex', split]
    for i, path in enumerate(streams):
        args.extend(['-map', f'[s{i}]', '-c:a', 'libopus', '-b:a', '112k', '-application', 'audio', path])
    ffmpeg(*args, checkpoint=checkpoint)
    content = [path.read_bytes() for path in streams]
    if any(opus_frames(data) != frames for data in content):
        raise StudioError('Compressed practice audio did not match the reference timeline.', 503)
    output.write_bytes(struct.pack('<6I', *map(len, content)) + b''.join(content))


def chunks(storage, root, manifest, checkpoint):
    cache = cache_path(storage, root)
    pcm = manifest['chunks']
    source = [chunk['sha256'] for chunk in pcm]
    timeline = []
    for i, chunk in enumerate(pcm):
        before = min(CONTEXT, pcm[i - 1]['frames']) if i else 0
        after = min(CONTEXT, pcm[i + 1]['frames']) if i + 1 < len(pcm) else 0
        timeline.append({'start_frame': chunk['start_frame'], 'frames': chunk['frames'],
                         'trim_start': before, 'encoded_frames': before + chunk['frames'] + after})
    try:
        saved = json.loads(storage.safe(cache / 'index.json').read_text())
        if saved['source'] == source and len(saved['chunks']) == len(pcm):
            for i, chunk in enumerate(saved['chunks']):
                path = storage.safe(cache / f'audio-{i:04}.bin')
                if (chunk['name'] != path.name or chunk['bytes'] != path.stat().st_size
                        or chunk['sha256'] != digest(path)
                        or any(chunk[key] != value for key, value in timeline[i].items())):
                    break
            else:
                return cache, saved['chunks']
    except (OSError, ValueError, KeyError, TypeError):
        pass

    checkpoint()
    try:
        with (pcm_directory(storage, root, manifest, checkpoint) as pcm_root,
              tempfile.TemporaryDirectory(prefix='.practice-build-', dir=root.parent) as tmp):
            storage.check(storage.config.reserve_bytes + manifest['frames'] // RATE * 200_000 + 16 * 1024**2)
            stage = Path(tmp)
            output = stage / 'output'
            output.mkdir()
            raw = stage / 'source.pcm'
            encoded = []
            for i, (chunk, timing) in enumerate(zip(pcm, timeline, strict=True)):
                checkpoint()
                before = timing['trim_start']
                after = timing['encoded_frames'] - chunk['frames'] - before
                with raw.open('wb') as audio:
                    if before:
                        audio.write(read_context(pcm_root / pcm[i - 1]['name'], before, tail=True))
                    with (pcm_root / chunk['name']).open('rb') as source_audio:
                        shutil.copyfileobj(source_audio, audio)
                    if after:
                        audio.write(read_context(pcm_root / pcm[i + 1]['name'], after))
                path = output / f'audio-{i:04}.bin'
                encode(raw, stage, path, timing['encoded_frames'], checkpoint)
                encoded.append(item(path, **timing))
            atomic_json(output / 'index.json', {'source': source, 'chunks': encoded})
            if cache.exists():
                shutil.rmtree(cache)
            output.rename(cache)
            sync_dir(cache.parent)
            return cache, encoded
    except (OSError, subprocess.SubprocessError):
        raise StudioError('Studio could not prepare the compressed practice audio. Try downloading again.', 503) from None


def cache_path(storage, root):
    return storage.safe(root.parent / ('.practice-' + FORMAT + '-' + root.name))
