"""One authorised Hypersonic Missiles qualification, run as xr18-studio.

Uses the enrolled Replicate credential in memory. Never prints credentials,
provider file URLs, the chart, lyric text or recording samples.
"""
import asyncio
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
from urllib.request import Request, urlopen

sys.path.insert(0, '/opt/xr18-studio/current')
from studio.config import Config
from studio.engine import Engine
from studio.service import Studio
from studio import reference_stems


def state():
    return json.load(urlopen('http://127.0.0.1:8080/api/status', timeout=10))


async def main():
    config = Config.load('/etc/xr18-studio.toml')
    studio = Studio(config, Engine(config.socket))
    actual = state()
    if actual['state'] != 'idle' or not actual['engine'].get('reference_stems'):
        raise RuntimeError('Install the reviewed engine and leave Studio idle first.')
    library = studio.songs.read()
    matches = [song for song in library['songs'] if song['title'].casefold() == 'hypersonic missiles'
               and song['artist'].casefold() == 'sam fender']
    if len(matches) != 1:
        raise RuntimeError('The exact retained qualification song must be unambiguous.')
    song = matches[0]
    original = copy.deepcopy(song)
    store = studio.songs.reference.store
    folder, source = store.asset(song)
    assert reference_stems.digest(folder / 'reference.webm') == source['audio_sha256']
    timing_files = [store.map_path(song), store.map_path(song).with_suffix('.alignment.json')]
    hashes = {str(path): reference_stems.digest(path) for path in timing_files if path.is_file()}

    async def monitor():
        while True:
            studio.state = (await asyncio.to_thread(state))['state']
            await asyncio.sleep(.5)
    watching = asyncio.create_task(monitor())
    try:
        # start is idempotent: a ready generation is reused and an uncertain
        # submission is reported rather than paid for again.
        job = await studio.songs.stems.start(song['id'])
        last = None
        while job['status'] in ('queued', 'preparing', 'submitting', 'running', 'downloading', 'converting'):
            if job['status'] != last:
                print(json.dumps({'status': job['status'], 'message': job['message']}), flush=True)
                last = job['status']
            await asyncio.sleep(1)
            job = studio.songs.stems.status(song['id'])
        if job['status'] != 'ready':
            raise RuntimeError(job['message'])
        updated = studio.songs.saved_song(song['id'])
        without_stems = {k: v for k, v in updated.items() if k != '_reference_stems'}
        assert without_stems == {k: v for k, v in original.items() if k != '_reference_stems'}
        assert all(reference_stems.digest(Path(path)) == sha for path, sha in hashes.items())
        root, manifest = reference_stems.load(store, updated, verify=True)
        report = {'song': 'Hypersonic Missiles', 'artist': 'Sam Fender', 'source_sha256': source['audio_sha256'],
                  'generation': manifest['generation'], 'sample_rate': manifest['sample_rate'], 'frames': manifest['frames'],
                  'alignment_correlation': manifest['alignment_correlation'], 'provider_peak': manifest['provider_peak'],
                  'compute_seconds': job.get('compute_seconds'), 'estimated_cost_usd': job.get('estimated_cost_usd'),
                  'chart_and_approved_timing_preserved': True, 'master_map_and_alignment_preserved': True,
                  'listening_acceptance': 'pending', 'tablet_playback': 'pending'}
        (config.routing_backup.parent / 'reference-stem-jobs/qualification-report.json').write_text(json.dumps(report, indent=2))
        print(json.dumps(report), flush=True)
    finally:
        watching.cancel()
        await asyncio.gather(watching, return_exceptions=True)
        await studio.songs.stems.close()


if __name__ == '__main__':
    asyncio.run(main())
