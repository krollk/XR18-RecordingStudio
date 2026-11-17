"""Compact, regenerable peaks for the retained reference recording."""
from array import array
import math
import subprocess
import sys

from .song_reference_store import digest
from .storage import StudioError
from .timing_cache import file_stamp, read_cache, write_cache


RATE = 8000
MAX_PEAKS = 48000


def load(store, song):
    folder, manifest = store.asset(song)
    source = folder / 'reference.webm'
    cache = folder / 'reference-peaks-v1.json'
    if not source.is_file():
        raise StudioError('The retained recording is missing. Recover it before viewing the waveform.', 404)
    stamp = file_stamp(source.stat())
    cached = read_cache(cache)
    peaks = cached.get('peaks')
    duration, step = cached.get('duration'), cached.get('step')
    if (cached.get('source') == stamp and isinstance(peaks, list) and 0 < len(peaks) <= MAX_PEAKS
        and type(duration) in (float, int) and 0 < duration <= 1801
        and type(step) in (float, int) and 0 < step <= duration
        and all(type(peak) in (int, float) and 0 <= peak <= 1 for peak in peaks)):
        return {'duration': duration, 'step': step, 'peaks': peaks}
    if digest(source) != manifest['audio_sha256']:
        raise StudioError('Retained reference failed its fingerprint check.', 422)
    try:
        decoded = subprocess.run(
            ['ffmpeg', '-v', 'error', '-nostdin', '-i', str(source), '-vn', '-t', '1801',
             '-ar', str(RATE), '-ac', '1', '-f', 's16le', '-c:a', 'pcm_s16le', 'pipe:1'],
            check=True, capture_output=True, timeout=120,
        ).stdout
    except (OSError, subprocess.SubprocessError) as error:
        raise StudioError('Could not decode the retained recording waveform.', 422) from error
    samples = array('h', decoded)
    if sys.byteorder != 'little':
        samples.byteswap()
    if not samples or file_stamp(source.stat()) != stamp:
        raise StudioError('The retained recording is empty or changed while loading the waveform.', 422)
    stride = min(len(samples), max(RATE // 100, math.ceil(len(samples) / MAX_PEAKS)))
    peaks = []
    for start in range(0, len(samples), stride):
        chunk = samples[start:start + stride]
        peaks.append(round(max(-min(chunk), max(chunk)) / 32768, 4))
    result = {'duration': len(samples) / RATE, 'step': stride / RATE, 'peaks': peaks}
    write_cache(cache, {'source': stamp, **result})
    return result
