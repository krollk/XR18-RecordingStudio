"""One automatic, budgeted cloud trial from the Pi; no local inference."""
import asyncio
import fcntl
import json
import os
import sys

import aiohttp
import song_replicate_trial as trial
from replicate_connection import read_token


async def stage(session, model, name, inputs, seconds=300):
    await trial.predict(session, {'stage': name, 'model': model,
        'hardware': trial.HARDWARE[model], 'deadline_seconds': seconds, 'input': inputs})
    value = json.loads((trial.FOLDER/(name+'.json')).read_text())
    if value['status'] != 'succeeded': raise ValueError('Cloud model did not succeed: '+name)
    return value['output']


async def main():
    os.umask(0o077)
    with (trial.FOLDER/'controller.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        async with aiohttp.ClientSession(headers={'Authorization': 'Bearer '+read_token()},
                timeout=aiohttp.ClientTimeout(total=90, connect=15), trust_env=False) as session:
            first = await trial.upload(session, trial.FOLDER/'mix-30-40.mp3')
            audio = first['urls']['get']
            vocals = await stage(session, 'vocals', 'specialist-short-vocals',
                {'audio': audio, 'stem': 'vocals', 'model_name': 'htdemucs',
                 'shifts': 1, 'output_format': 'wav'})
            await stage(session, 'chords', 'specialist-short-chords-30', {'audio': audio})
            shifted = await trial.upload(session, trial.FOLDER/'mix-35-40.mp3')
            await stage(session, 'chords', 'specialist-short-chords-35', {'audio': shifted['urls']['get']})
            text = json.loads((trial.FOLDER/'short-input.json').read_text())['transcript']
            await stage(session, 'crosscheck', 'specialist-short-crosscheck',
                        {'audio_file': vocals['vocals'], 'transcript': text, 'show_probabilities': True})
            await stage(session, 'transcribe', 'specialist-short-whisperx',
                        {'audio_file': vocals['vocals'], 'language': 'en',
                         'align_output': True, 'diarization': False, 'temperature': 0})
            job = json.loads(trial.JOB.read_text())
            job.update(status='ready', message='Specialist short outputs received; quality checks pending. Full song not submitted.')
            trial.save(trial.JOB, job)
            print(json.dumps({'short_outputs_received': True, 'full_submitted': False,
                'replicate_usage_priced_usd': sum(r.get('usage_priced_usd', 0) for r in job['results'] if r.get('provider') == 'replicate')}))


if __name__ == '__main__':
    try: asyncio.run(main())
    except Exception as error:
        job = json.loads(trial.JOB.read_text())
        job.update(status='ready', message='Specialist short trial stopped; no full-song analysis or library changes.')
        trial.save(trial.JOB, job)
        print(str(error) if type(error) is ValueError else type(error).__name__, file=sys.stderr)
        raise SystemExit(1)
