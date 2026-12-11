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
PCM_RECIPE = 'pcm-recipe.json'
INPUT_RATE = 44100
INPUT_ATTENUATION = .125
# The pinned Demucs MP3 encoder uses LAME without gapless tags (576 + 529 samples).
MP3_PRIMING_SAMPLES = 1105
MP3_FRAME_SAMPLES = 1152
# Leave room for the multipart envelope under Replicate's 100 MB input limit.
UPLOAD_LIMIT_BYTES = 99_000_000


def separation_settings(output_format):
    if output_format == 'wav':
        return SETTINGS
    if output_format == 'mp3':
        return {**SETTINGS, 'output_format': 'mp3', 'float32': False, 'mp3_bitrate': 320}
    raise StudioError('Choose WAV or MP3 cloud stem output.', 400)


def generation_key(sha, output_format='wav'):
    return hashlib.sha256(json.dumps([sha, VERSION, separation_settings(output_format), 1],
                                     sort_keys=True).encode()).hexdigest()


def validate_binding(value):
    if value is not None and (not isinstance(value, dict) or set(value) != {'audio_sha256', 'generation'}
            or any(not isinstance(value.get(k), str) or not re.fullmatch('[a-f0-9]{64}', value[k])
                   for k in ('audio_sha256', 'generation'))):
        raise StudioError('Invalid reference stem generation.', 422)


def pcm_recipe(manifest):
    return {'generation': manifest['generation'], 'packer': 'ffmpeg-s16-v1'}


def reproducible_pcm(storage, root, manifest):
    try:
        return json.loads(storage.safe(root / PCM_RECIPE).read_text()) == pcm_recipe(manifest)
    except (FileNotFoundError, ValueError):
        return False


def read_manifest(storage, root, binding):
    manifest = json.loads(storage.safe(root / 'manifest.json').read_text())
    if (manifest['generation'] != binding['generation'] or manifest['audio_sha256'] != binding['audio_sha256']
            or manifest['sample_rate'] != RATE or type(manifest['frames']) is not int or manifest['frames'] < 1
            or set(manifest['files']) != set(SOURCES)):
        raise ValueError()
    if not isinstance(manifest['chunks'], list) or not 1 <= len(manifest['chunks']) <= 225:
        raise ValueError()
    gain = manifest.get('pcm_gain')
    if type(gain) not in (int, float) or not math.isfinite(gain) or gain < 1:
        raise ValueError()
    end = 0
    for i, chunk in enumerate(manifest['chunks']):
        if (chunk['name'] != f'pcm-{i:04d}.pcm' or chunk['start_frame'] != end
                or type(chunk['frames']) is not int
                or not 0 < chunk['frames'] <= RATE * CHUNK_SECONDS or chunk['bytes'] != chunk['frames'] * 24):
            raise ValueError()
        end += chunk['frames']
    if end != manifest['frames']:
        raise ValueError()
    for name in SOURCES:
        if manifest['files'][name]['name'] != name + '.wav':
            raise ValueError()
    for item in [*manifest['files'].values(), *manifest['chunks']]:
        if (not isinstance(item['sha256'], str) or not re.fullmatch('[a-f0-9]{64}', item['sha256'])
                or type(item['bytes']) is not int or item['bytes'] < 1):
            raise ValueError()
    return manifest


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
        manifest = read_manifest(store.storage, root, binding)
        wav_only = playback_only or reproducible_pcm(store.storage, root, manifest)
        items = list(manifest['files'].values())
        if not wav_only:
            items.extend(manifest['chunks'])
        cache_path = store.storage.safe(root / PLAYBACK_VERIFICATION) if wav_only else None
        previous = read_cache(cache_path) if cache_path else {}
        verified = {}
        for item in items:
            name = item['name']
            expected = item['sha256']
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


def pack_pcm(output, sources, frames, gain, checkpoint, report, *, retain=True):
    """Interleave stereo sources and retain synced, frame-exact portable chunks."""
    chunk_frames = RATE * CHUNK_SECONDS
    starts = range(0, frames, chunk_frames)
    message = 'Preparing offline playback audio.'
    report(message, {'completed': 0, 'total': len(starts), 'unit': 'blocks'})
    inputs = []
    for source in sources:
        inputs.extend(('-i', source))
    scale = 32767 / 32768 / gain  # FFmpeg's signed 16-bit conversion scales by 32768.
    filters = (f'amerge=inputs={len(sources)},volume={scale:.17g}:precision=double,'
               f'asetnsamples=n={chunk_frames}:p=0')
    chunks = []
    with tempfile.TemporaryDirectory(prefix='stem-pcm-', dir=output.parent) as temporary:
        stage = Path(temporary)
        # One PCM packet per chunk keeps the segment boundaries on exact frames.
        pattern = str(stage).replace('%', '%%') + os.sep + 'pcm-%04d.pcm'
        ffmpeg(*inputs, '-filter_complex', filters, '-c:a', 'pcm_s16le', '-f', 'segment',
               '-segment_time', CHUNK_SECONDS, '-segment_format', 's16le', pattern, checkpoint=checkpoint)
        files = sorted(stage.glob('pcm-*.pcm'))
        if len(files) != len(starts):
            raise StudioError('Offline stem packing changed the audio frame count.', 422)
        for path, start in zip(files, starts):
            checkpoint()
            count = min(chunk_frames, frames - start)
            if path.stat().st_size != count * len(sources) * 4:
                raise StudioError('Offline stem packing changed the audio frame count.', 422)
            chunks.append(item(path, start_frame=start, frames=count))
            if retain:
                with path.open('r+b') as stream:
                    os.fsync(stream.fileno())
                path.replace(output / path.name)
            report(message, {'completed': len(chunks), 'total': len(starts), 'unit': 'blocks'})
        if retain:
            sync_dir(output)
    return chunks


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


def assemble(stage, source_sha, checkpoint=lambda: None, report=lambda *_: None, output_format='wav'):
    """Validate provider frames/reconstruction before publishing anything.

    input.wav is the exact reference decoded to 44.1 kHz at 1/8 gain.
    Returned float WAVs must not have hit the provider's clipping ceiling.
    """
    stage = Path(stage)
    settings = separation_settings(output_format)
    separation_key = generation_key(source_sha, output_format)
    def convert(*args):
        ffmpeg(*args, checkpoint=checkpoint)
    names = CLOUD_SOURCES
    checkpoint()
    convert('-i', stage / 'input.wav', '-f', 'f32le', '-c:a', 'pcm_f32le', stage / 'original.raw')
    expected = (stage / 'original.raw').stat().st_size
    if not expected or expected % 8:
        raise StudioError('Invalid separation input.', 422)
    decoded_sizes = set()
    decoder = ('-xerror', '-f', 'mp3') if output_format == 'mp3' else ()
    for name in names:
        checkpoint()
        convert(*decoder, '-i', stage / (name + '.' + output_format), '-ar', INPUT_RATE, '-ac', 2,
               '-f', 'f32le', '-c:a', 'pcm_f32le', stage / (name + '.raw'))
        decoded_sizes.add((stage / (name + '.raw')).stat().st_size)
    skip = 0
    if decoded_sizes != {expected}:
        # FFmpeg already removes priming and padding for tagged MP3s. For the
        # provider's tagless LAME files, accept only complete, equally sized
        # MPEG frames with plausible priming and end padding.
        decoded = min(decoded_sizes)
        padding = (decoded - expected) // 8 - MP3_PRIMING_SAMPLES
        if (output_format != 'mp3' or len(decoded_sizes) != 1 or decoded % (8 * MP3_FRAME_SAMPLES)
                or not 0 <= padding < 2 * MP3_FRAME_SAMPLES):
            raise StudioError('Separation changed the audio frame count. No stems were published.', 422)
        skip = MP3_PRIMING_SAMPLES
    streams = {n: (stage / (n + '.raw')).open('rb') for n in names}
    report('Checking stem alignment against the reference.')
    energy = cross = rebuilt_energy = 0.
    peak = 0.
    try:
        for stream in streams.values():
            stream.seek(skip * 8)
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
    for name in ('piano', 'other'):
        (stage / (name + '.raw')).unlink()
    output = stage / 'generation'
    output.mkdir(exist_ok=True)
    report('Preparing studio playback audio.')
    # Restore the ONE common input gain, including on the master; never normalise
    # individual stems. Native playback reads float PCM before final mixing.
    for name in SOURCES:
        checkpoint()
        raw = 'original' if name == 'master' else 'other-combined' if name == 'other' else name
        gain_filter = 'volume=8'
        if skip and name not in ('master', 'other'):
            gain_filter = f'atrim=start_sample={skip}:end_sample={skip + expected // 8},asetpts=N/SR/TB,volume=8'
        convert('-f', 'f32le', '-ar', 44100, '-ac', 2, '-i', stage / (raw + '.raw'),
               '-af', gain_filter, '-ar', RATE, '-c:a', 'pcm_f32le', output / (name + '.wav'))
        (stage / (raw + '.raw')).unlink()
    manifest = {'version': 1, 'audio_sha256': source_sha, 'separation_key': separation_key,
                'model': MODEL, 'model_version': VERSION, 'settings': settings,
                'sample_rate': RATE, 'files': {}, 'alignment_correlation': correlation,
                'input_attenuation': .125, 'provider_peak': peak, 'chunks': []}
    peak = 0
    # Decode at the same rate for portable chunking; raw float output avoids
    # assumptions about WAV extensible headers produced by FFmpeg.
    playback_verification = {}
    scan = stage / 'peak-scan.raw'
    sizes = set()
    for name in SOURCES:
        checkpoint()
        path = output / (name + '.wav')
        convert('-i', path, '-f', 'f32le', scan)
        sizes.add(scan.stat().st_size)
        manifest['files'][name] = item(path)
        playback_verification[path.name] = [file_stamp(path.stat()), manifest['files'][name]['sha256']]
        with scan.open('rb') as stream:
            while values := floats(stream, RATE * 2):
                checkpoint()
                peak = max(peak, max(map(abs, values), default=0))
        scan.unlink()
    if len(sizes) != 1:
        raise StudioError('Converted stem lengths differ.', 422)
    frames = sizes.pop() // 8
    manifest.update(frames=frames, pcm_gain=max(1., peak / .98))
    sources = [output / manifest['files'][name]['name'] for name in SOURCES]
    manifest['chunks'] = pack_pcm(output, sources, frames, manifest['pcm_gain'], checkpoint, report, retain=False)
    # A generation names the actual assets, not just model parameters. The
    # provider can use random shifts, so a later paid run must never silently
    # replace the stems referenced by an earlier song version.
    manifest['generation'] = hashlib.sha256(json.dumps([
        separation_key, manifest['files'], manifest['chunks'], manifest['pcm_gain']
    ], sort_keys=True).encode()).hexdigest()
    atomic_json(output / 'manifest.json', manifest)
    atomic_json(output / PCM_RECIPE, pcm_recipe(manifest))
    write_cache(output / PLAYBACK_VERIFICATION, playback_verification)
    for path in sources:
        checkpoint()
        with path.open('r+b') as stream:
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
