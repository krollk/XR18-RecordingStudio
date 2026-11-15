"""Independently align audio-derived Scribe text in a second cloud model."""
import asyncio
import fcntl
import json
import aiohttp
import song_replicate_trial as t
from run_replicate_short import stage
from replicate_connection import read_token

async def main():
    output=json.loads((t.FOLDER/'scribe-short-vocals.json').read_text())['output']
    transcript=' '.join(w['text'] for w in output['words'] if w['type']=='word')
    with (t.FOLDER/'controller.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        async with aiohttp.ClientSession(headers={'Authorization':'Bearer '+read_token()},
            timeout=aiohttp.ClientTimeout(total=90,connect=15),trust_env=False) as s:
            file=await t.upload(s,t.FOLDER/'specialist-context-vocals.wav')
            await stage(s,'crosscheck','scribe-short-acoustic-align',
                {'audio_file':file['urls']['get'],'transcript':transcript,'show_probabilities':True},180)

if __name__=='__main__':asyncio.run(main())
