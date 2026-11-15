"""One bounded retry after a confirmed never-started queue expiry."""
import asyncio
import fcntl
import json
import aiohttp
import song_replicate_trial as t
from replicate_connection import read_token

async def main():
    previous=json.loads((t.FOLDER/'qwen-short-transcribe.json').read_text())
    if previous['status']!='aborted' or previous.get('started_at'):
        raise ValueError('Retry requires confirmed never-started terminal result')
    with (t.FOLDER/'controller.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        async with aiohttp.ClientSession(headers={'Authorization':'Bearer '+read_token()},
            timeout=aiohttp.ClientTimeout(total=90,connect=15),trust_env=False) as s:
            file=await t.upload(s,t.FOLDER/'specialist-context-vocals.wav')
            await t.predict(s,{'stage':'qwen-short-transcribe-retry','model':'qwen',
                'hardware':'gpu-t4','deadline_seconds':900,
                'input':{'audio':file['urls']['get'],'mode':'transcribe','language':'English'}})

if __name__=='__main__': asyncio.run(main())
