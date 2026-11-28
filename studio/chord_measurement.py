"""Decode the selected recording and run the section chord worker on the Pi."""
import asyncio
import json
import os
from pathlib import Path

from . import timing_audio_worker
from .storage import StudioError, atomic_json

PYTHON = Path('/opt/xr18-studio/song-audio-venv/bin/python')
WORKER = Path(timing_audio_worker.__file__)


def pcm_command(reference, wav, window=None):
    rate = timing_audio_worker.SAMPLE_RATE
    # Trim after resampling so an excerpt has exactly the samples at the same
    # positions in a full decode, including when the reference is compressed.
    filters = f'aformat=sample_fmts=s16:sample_rates={rate}:channel_layouts=mono'
    if window is not None:
        start, end = (round(t*rate) for t in window)
        filters += f',atrim=start_sample={start}:end_sample={end}'
    return ('ffmpeg','-nostdin','-v','error','-y','-i',str(reference),'-map','0:a:0','-vn',
            '-af',filters,'-c:a','pcm_s16le',str(wav))


async def run(command, timeout, folder, env=None):
    proc = await asyncio.create_subprocess_exec(*command, stdout=asyncio.subprocess.DEVNULL,
                                                stderr=asyncio.subprocess.PIPE, env=env)
    try:
        _, error = await asyncio.wait_for(proc.communicate(), timeout)
    except BaseException:
        if proc.returncode is None:
            proc.kill()
        await proc.wait()
        raise
    if proc.returncode:
        atomic_json(folder/'chord-worker-error.json', {'error':error.decode(errors='replace')[-8000:]})
        raise StudioError('Local acoustic chord analysis failed. See the chord worker log.', 422)


async def measure_reference(reference, folder, cache, options, *, window=None, timeout=240):
    if not PYTHON.is_file():
        raise StudioError('Local audio research worker is not installed.', 503)
    folder.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    wav, config, output = folder/'chords.wav', folder/'chord-options.json', folder/'chords.json'
    await run(pcm_command(reference, wav, window), 30, folder)
    if window is not None:
        rate = timing_audio_worker.SAMPLE_RATE
        origin = round(window[0]*rate)
        options = {**options, 'grid':[(round(t*rate)-origin)/rate for t in options['grid']]}
    atomic_json(config, options)
    env = {**os.environ, 'OPENBLAS_NUM_THREADS':'1', 'OMP_NUM_THREADS':'1', 'NUMBA_NUM_THREADS':'1',
           'NUMBA_CACHE_DIR':str(cache.resolve())}
    await run((str(PYTHON), '-B', str(WORKER), str(wav), str(output), str(config)), timeout, folder, env)
    return json.loads(output.read_text())
