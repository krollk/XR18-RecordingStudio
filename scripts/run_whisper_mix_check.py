"""Independent recognition from the original mix; no supplied transcript."""
import asyncio
import fcntl
import aiohttp
import song_replicate_trial as t
from run_replicate_short import stage
from replicate_connection import read_token

async def main():
    with (t.FOLDER/'controller.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        async with aiohttp.ClientSession(headers={'Authorization':'Bearer '+read_token()},
            timeout=aiohttp.ClientTimeout(total=90,connect=15),trust_env=False) as s:
            file=await t.upload(s,t.FOLDER/'mix-0-70.mp3')
            await stage(s,'transcribe','whisperx-short-mix-sensitive',
                {'audio_file':file['urls']['get'],'language':'en','align_output':True,
                 'diarization':False,'temperature':0,'vad_onset':.3,'vad_offset':.2},120)

if __name__=='__main__':asyncio.run(main())
