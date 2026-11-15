"""Use the existing Replicate credential for official cloud transcription."""
import asyncio
import fcntl
import json
import os
import subprocess
import sys

import aiohttp
import song_replicate_trial as trial
from replicate_connection import read_token


async def main():
    os.umask(0o077)
    name, filename = sys.argv[1:3]
    path = trial.FOLDER / filename
    if path.parent != trial.FOLDER or not path.is_file():
        raise ValueError('Only cached trial audio is allowed')
    duration = float(subprocess.check_output(['ffprobe','-v','error','-show_entries',
        'format=duration','-of','default=noprint_wrappers=1:nokey=1',str(path)],text=True))
    with (trial.FOLDER/'controller.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        async with aiohttp.ClientSession(headers={'Authorization':'Bearer '+read_token()},
                timeout=aiohttp.ClientTimeout(total=90,connect=15),trust_env=False) as session:
            uploaded = await trial.upload(session,path)
            await trial.predict(session, {'stage':name,'model':'scribe',
                'hardware':'audio-minutes','audio_seconds':duration,'deadline_seconds':300,
                'input':{'audio':uploaded['urls']['get'],'language_code':'en',
                         'timestamps_granularity':'word','tag_audio_events':False,
                         'no_verbatim':False,'diarize':False,'temperature':0,'seed':42}})
            result=json.loads((trial.FOLDER/(name+'.json')).read_text())
            output=result.get('output') or {}
            print(json.dumps({'status':result['status'],'keys':list(output),
                              'word_count':len(output.get('words',[]))}))
            job=json.loads(trial.JOB.read_text())
            job.update(status='ready',message='Cloud lyric trial returned; quality checks pending. Chords preserved.')
            trial.save(trial.JOB,job)


if __name__=='__main__': asyncio.run(main())
