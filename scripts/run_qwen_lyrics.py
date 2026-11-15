"""Cloud-only Qwen lyric candidate; preserve prior chord evidence."""
import asyncio
import fcntl
import hashlib
import json
import os
import sys

import aiohttp
import song_replicate_trial as trial
from run_replicate_short import stage
from replicate_connection import read_token


async def main():
    os.umask(0o077)
    with (trial.FOLDER/'controller.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        record=trial.FOLDER/'qwen-start.json'
        if not record.exists():
            job=json.loads(trial.JOB.read_text())
            trial.save(record,{'previous_chord_sha256':{
                name:hashlib.sha256((trial.FOLDER/(name+'.json')).read_bytes()).hexdigest()
                for name in ('specialist-short-chords-30','specialist-short-chords-35')},
                'starting_shared_guard_usd':sum(r.get('cost_guard_usd',0) for r in job['results']),
                'additional_limit_usd':4.15,'full_song_submitted':False})
        async with aiohttp.ClientSession(headers={'Authorization':'Bearer '+read_token()},
                timeout=aiohttp.ClientTimeout(total=90,connect=15),trust_env=False) as session:
            if sys.argv[1]=='short':
                source=json.loads((trial.FOLDER/'specialist-context-vocals.json').read_text())['output']['vocals']
                text=json.loads((trial.FOLDER/'context-input.json').read_text())['transcript']
                for mode,extra in [('transcribe',{}),('align',{'text':text})]:
                    result=await stage(session,'qwen','qwen-short-'+mode,
                        {'audio':source,'mode':mode,'language':'English',**extra})
                    print(json.dumps({'mode':mode,'keys':list(result),'timestamp_count':len(result.get('timestamps',[]))}))
                job=json.loads(trial.JOB.read_text());job.update(status='ready',message='Qwen short lyric analysis received; quality checks pending. Chord evidence preserved.')
                trial.save(trial.JOB,job)
            else: raise ValueError('Unknown operation')


if __name__=='__main__': asyncio.run(main())
