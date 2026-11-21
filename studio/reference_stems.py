"""Immutable source-bound stem generations and bounded offline PCM assets.

No inference libraries belong in the recorder environment. FFmpeg decoding is
streamed to temporary files; all Python audio buffers are bounded by eight seconds.
"""
from array import array
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import signal
import wave

from .storage import StudioError, atomic_json, sync_dir
from .song_reference_store import digest
from .timing_cache import file_stamp, read_cache, write_cache

STEMS = ('vocals', 'guitar', 'bass', 'drums', 'other')
SOURCES = ('master', *STEMS)
CLOUD_SOURCES = ('vocals', 'guitar', 'bass', 'drums', 'piano', 'other')
MODEL = 'cjwbw/demucs'
VERSION = '25a173108cff36ef9f80f854c162d01df9e6528be175794b81158fa03836d953'
SETTINGS = {'model_name': 'htdemucs_6s', 'output_format': 'wav', 'float32': True,
            'clip_mode': 'clamp', 'shifts': 1, 'overlap': .25}
RATE = 48000
CHUNK_SECONDS = 8
PLAYBACK_VERIFICATION = 'playback-verification-v1.json'
INPUT_RATE = 44100
INPUT_ATTENUATION = .125
# Leave room for the multipart envelope under Replicate's 100 MB input limit.
UPLOAD_LIMIT_BYTES = 99_000_000


def generation_key(sha):
    return hashlib.sha256(json.dumps([sha, VERSION, SETTINGS, 1], sort_keys=True).encode()).hexdigest()


def validate_binding(value):
    if value is not None and (not isinstance(value, dict) or set(value) != {'audio_sha256', 'generation'}
            or any(not isinstance(value.get(k), str) or not re.fullmatch('[a-f0-9]{64}', value[k])
                   for k in ('audio_sha256', 'generation'))):
        raise StudioError('Invalid reference stem generation.', 422)


def load(store, song, *, verify=False, playback_only=False):
    binding = song.get('_reference_stems')
    validate_binding(binding)
    if not binding:
        return None
    folder, source = store.asset(song)
    if binding['audio_sha256'] != source['audio_sha256']:
        raise StudioError('Stems belong to another reference recording.', 422)
    root = store.storage.safe(folder / 'stems' / binding['generation'])
    try:
        manifest = json.loads(store.storage.safe(root / 'manifest.json').read_text())
        if (manifest['generation'] != binding['generation'] or manifest['audio_sha256'] != binding['audio_sha256']
                or manifest['sample_rate'] != RATE or type(manifest['frames']) is not int or manifest['frames'] < 1
                or set(manifest['files']) != set(SOURCES)):
            raise ValueError()
        end = 0
        if not isinstance(manifest['chunks'], list) or not 1 <= len(manifest['chunks']) <= 225:
            raise ValueError()
        if type(manifest.get('pcm_gain')) not in (int, float) or not math.isfinite(manifest['pcm_gain']) or manifest['pcm_gain'] < 1:
            raise ValueError()
        for chunk in manifest['chunks']:
            if (chunk['start_frame'] != end or type(chunk['frames']) is not int
                    or not 0 < chunk['frames'] <= RATE * CHUNK_SECONDS or chunk['bytes'] != chunk['frames'] * 24):
                raise ValueError()
            end += chunk['frames']
        if end != manifest['frames']:
            raise ValueError()
        items = list(manifest['files'].values())
        if not playback_only:
            items.extend(manifest['chunks'])
        cache_path = store.storage.safe(root / PLAYBACK_VERIFICATION) if playback_only else None
        previous = read_cache(cache_path) if cache_path else {}
        verified = {}
        for item in items:
            name = item['name']
            if not re.fullmatch(r'(master|vocals|guitar|bass|drums|other|pcm-[0-9]{4})\.(wav|pcm)', name):
                raise ValueError()
            expected = item['sha256']
            if not isinstance(expected, str) or not re.fullmatch('[a-f0-9]{64}', expected):
                raise ValueError()
            path = store.storage.safe(root / name)
            stat = path.stat()
            if not path.is_file() or stat.st_size != item['bytes']:
                raise ValueError()
            if verify:
                stamp = file_stamp(stat)
                key = (str(path), *stamp, expected)
                cache = getattr(store, '_stem_verified_files', set())
                if key not in cache and previous.get(name) != [stamp, expected]:
                    if digest(path) != expected or file_stamp(path.stat()) != stamp:
                        raise ValueError()
                    if len(cache) >= 512:
                        cache.clear()
                    cache.add(key)
                    store._stem_verified_files = cache
                verified[name] = [stamp, expected]
        if cache_path and verify and verified != previous:
            write_cache(cache_path, verified)
        return root, manifest
    except (OSError, KeyError, ValueError, TypeError, OverflowError, RecursionError) as error:
        raise StudioError('The retained stem generation is incomplete or damaged. Retry splitting to recover it.', 422) from error


def ffmpeg(*args, checkpoint=None):
    prefix = ['nice', '-n', '10'] if os.name == 'posix' else []
    if checkpoint:
        checkpoint()
    command = [*prefix, 'ffmpeg', '-v', 'error', '-nostdin', '-y', *map(str, args)]
    with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
        import time
        started = time.monotonic()
        try:
            while True:
                try:
                    code = process.wait(timeout=.2)
                    if code:
                        raise subprocess.CalledProcessError(code, command)
                    return
                except subprocess.TimeoutExpired:
                    if checkpoint and os.name == 'posix':
                        process.send_signal(signal.SIGSTOP)
                        checkpoint()
                        process.send_signal(signal.SIGCONT)
                    if time.monotonic() - started > 180 and not checkpoint:
                        raise subprocess.TimeoutExpired(command, 180)
        except BaseException:
            if process.poll() is None:
                if os.name == 'posix':
                    process.send_signal(signal.SIGCONT)
                process.terminate()
                try: process.wait(timeout=5)
                except subprocess.TimeoutExpired: process.kill()
            raise


def floats(path, count):
    values = array('f')
    raw = path.read(count * 4)
    values.frombytes(raw)
    if sys.byteorder != 'little':
        values.byteswap()
    return values


def write_floats(stream, values):
    if sys.byteorder != 'little':
        values.byteswap()
    stream.write(values.tobytes())


def item(path, **extra):
    return {'name': path.name, 'sha256': digest(path), 'bytes': path.stat().st_size, **extra}


def prepare_upload(reference, stage, checkpoint=None):
    master = stage / 'input.wav'
    ffmpeg('-i', reference, '-ar', INPUT_RATE, '-ac', 2, '-af', f'volume={INPUT_ATTENUATION}',
           '-c:a', 'pcm_f32le', master, checkpoint=checkpoint)
    if master.stat().st_size <= UPLOAD_LIMIT_BYTES:
        return master

    # Retain the float decode for the local master and reconstruction check.
    # FLAC carries 24-bit PCM with the same rate, channels and frame positions.
    compressed = stage / 'upload.flac'
    ffmpeg('-i', master, '-c:a', 'flac', '-sample_fmt', 's32', '-bits_per_raw_sample', 24,
           compressed, checkpoint=checkpoint)
    if compressed.stat().st_size > UPLOAD_LIMIT_BYTES:
        raise StudioError('This recording exceeds Replicate’s upload limit even as FLAC. No paid split was created.', 413)
    return compressed


def assemble(stage, source_sha, checkpoint=lambda: None, report=lambda *_: None):
    """Validate provider frames/reconstruction before publishing anything.

    input.wav is the exact reference decoded to 44.1 kHz at 1/8 gain.
    Returned float WAVs must not have hit the provider's clipping ceiling.
    """
    stage = Path(stage)
    def convert(*args):
        ffmpeg(*args, checkpoint=checkpoint)
    names = CLOUD_SOURCES
    checkpoint()
    convert('-i', stage / 'input.wav', '-f', 'f32le', '-c:a', 'pcm_f32le', stage / 'original.raw')
    expected = (stage / 'original.raw').stat().st_size
    if not expected or expected % 8:
        raise StudioError('Invalid separation input.', 422)
    for name in names:
        checkpoint()
        convert('-i', stage / (name + '.wav'), '-ar', 44100, '-ac', 2,
               '-f', 'f32le', '-c:a', 'pcm_f32le', stage / (name + '.raw'))
        if (stage / (name + '.raw')).stat().st_size != expected:
            raise StudioError('Separation changed the audio frame count. No stems were published.', 422)
    streams = {n: (stage / (n + '.raw')).open('rb') for n in names}
    report('Checking stem alignment against the reference.')
    energy = cross = rebuilt_energy = 0.
    peak = 0.
    try:
        with (stage / 'original.raw').open('rb') as original, (stage / 'other-combined.raw').open('wb') as combined:
            while original.tell() < expected:
                checkpoint()
                master = floats(original, 44100 * 2)
                blocks = {n: floats(s, len(master)) for n, s in streams.items()}
                for values in blocks.values():
                    if any(not math.isfinite(v) for v in values):
                        raise StudioError('Separation returned invalid audio samples.', 422)
                    peak = max(peak, max(map(abs, values), default=0))
                # Strong zero-lag agreement of the summed sources with the input
                # detects unexplained shifts. It is not musical verification.
                for i in range(0, len(master), 32):
                    value = sum(blocks[n][i] for n in names)
                    energy += master[i] ** 2
                    rebuilt_energy += value ** 2
                    cross += master[i] * value
                write_floats(combined, array('f', (a + b for a, b in zip(blocks['piano'], blocks['other']))))
    finally:
        for stream in streams.values():
            stream.close()
    correlation = cross / math.sqrt(energy * rebuilt_energy) if energy and rebuilt_energy else 0
    if peak >= .999 or correlation < .9:
        raise StudioError('Stem clipping or unexplained timing/reconstruction disagreement. No stems were published.', 422)
    output = stage / 'generation'
    output.mkdir(exist_ok=True)
    report('Preparing studio playback audio.')
    # Restore the ONE common input gain, including on the master; never normalise
    # individual stems. Native playback reads float PCM before final mixing.
    for name in SOURCES:
        checkpoint()
        raw = 'original' if name == 'master' else 'other-combined' if name == 'other' else name
        convert('-f', 'f32le', '-ar', 44100, '-ac', 2, '-i', stage / (raw + '.raw'),
               '-af', 'volume=8', '-ar', RATE, '-c:a', 'pcm_f32le', output / (name + '.wav'))
    manifest = {'version': 1, 'audio_sha256': source_sha, 'generation': generation_key(source_sha),
                'model': MODEL, 'model_version': VERSION, 'settings': SETTINGS,
                'sample_rate': RATE, 'files': {}, 'alignment_correlation': correlation,
                'input_attenuation': .125, 'provider_peak': peak, 'chunks': []}
    peak = 0
    # Decode at the same rate for portable chunking; raw float output avoids
    # assumptions about WAV extensible headers produced by FFmpeg.
    playback_verification = {}
    for name in SOURCES:
        checkpoint()
        path = output / (name + '.wav')
        convert('-i', path, '-f', 'f32le', stage / (name + '-48.raw'))
        manifest['files'][name] = item(path)
        playback_verification[path.name] = [file_stamp(path.stat()), manifest['files'][name]['sha256']]
        with (stage / (name + '-48.raw')).open('rb') as stream:
            while values := floats(stream, RATE * 2):
                checkpoint()
                peak = max(peak, max(map(abs, values), default=0))
    sizes = {(stage / (n + '-48.raw')).stat().st_size for n in SOURCES}
    if len(sizes) != 1:
        raise StudioError('Converted stem lengths differ.', 422)
    frames = sizes.pop() // 8
    manifest.update(frames=frames, pcm_gain=max(1., peak / .98))
    chunk_frames = RATE * CHUNK_SECONDS
    chunks = range(0, frames, chunk_frames)
    report('Preparing offline playback audio.', {'completed': 0, 'total': len(chunks), 'unit': 'blocks'})
    streams = [(stage / (name + '-48.raw')).open('rb') for name in SOURCES]
    try:
        for start in chunks:
            checkpoint()
            count = min(chunk_frames, frames - start)
            samples = array('h', [0]) * (count * 12)
            for channel, stream in enumerate(streams):
                values = floats(stream, count * 2)
                pcm = array('h', (max(-32768, min(32767, round(v / manifest['pcm_gain'] * 32767))) for v in values))
                samples[channel*2::12] = pcm[0::2]
                samples[channel*2+1::12] = pcm[1::2]
            if sys.byteorder != 'little':
                samples.byteswap()
            path = output / f'pcm-{len(manifest["chunks"]):04d}.pcm'
            path.write_bytes(samples.tobytes())
            manifest['chunks'].append(item(path, start_frame=start, frames=count))
            report('Preparing offline playback audio.', {
                'completed': len(manifest['chunks']), 'total': len(chunks), 'unit': 'blocks'})
    finally:
        for stream in streams:
            stream.close()
    # A generation names the actual assets, not just model parameters. The
    # provider can use random shifts, so a later paid run must never silently
    # replace the stems referenced by an earlier song version.
    manifest['separation_key'] = generation_key(source_sha)
    manifest['generation'] = hashlib.sha256(json.dumps([
        manifest['separation_key'], manifest['files'], manifest['chunks'], manifest['pcm_gain']
    ], sort_keys=True).encode()).hexdigest()
    atomic_json(output / 'manifest.json', manifest)
    write_cache(output / PLAYBACK_VERIFICATION, playback_verification)
    for path in output.iterdir():
        with path.open('rb') as stream:
            os.fsync(stream.fileno())
    sync_dir(output)
    return output, manifest


def playback(store, song, rate):
    """One float file with six stereo sources and a common disk cursor."""
    loaded = load(store, song, verify=True)
    if not loaded:
        return None
    root, manifest = loaded
    output = store.storage.safe(root / f'playback-{rate}.wav')
    if not output.is_file():
        store.storage.check(store.storage.config.reserve_bytes + math.ceil(manifest['frames'] * rate / RATE) * 48)
        with tempfile.TemporaryDirectory(dir=root) as temporary:
            stage = Path(temporary) / 'all.wav'
            args = []
            for name in SOURCES:
                args.extend(('-i', root / manifest['files'][name]['name']))
            ffmpeg(*args, '-filter_complex', 'amerge=inputs=6', '-ar', rate, '-c:a', 'pcm_f32le', stage)
            stage.replace(output)
    result = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries',
                             'stream=duration_ts,sample_rate,channels', '-of', 'json', str(output)],
                            check=True, capture_output=True, text=True, timeout=15)
    stream = json.loads(result.stdout)['streams'][0]
    frames = int(stream['duration_ts'])
    if (int(stream['sample_rate']) != rate or stream['channels'] != 12
            or abs(frames - manifest['frames'] * rate / RATE) > 1):
        raise StudioError('Invalid prepared reference stem playback file.', 422)
    return output, frames


def playback_sources(store, song):
    """Use the retained stereo WAVs directly at their original sample rate."""
    loaded = load(store, song, verify=True, playback_only=True)
    if not loaded:
        return None
    root, manifest = loaded
    return tuple(root / manifest['files'][name]['name'] for name in SOURCES), manifest['frames']
