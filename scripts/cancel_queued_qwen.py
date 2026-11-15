"""Cancel the queued retry without touching another prediction or its ledger."""
import asyncio
import json
import aiohttp
import song_replicate_trial as t
from replicate_connection import read_token

async def main():
    row=json.loads((t.FOLDER/'qwen-short-transcribe-retry.json').read_text())
    async with aiohttp.ClientSession(headers={'Authorization':'Bearer '+read_token()},
        timeout=aiohttp.ClientTimeout(total=30),trust_env=False) as s:
        current=await t.request(s,'GET','/predictions/'+row['id'])
        if current['status']=='starting' and not current.get('started_at'):
            await t.request(s,'POST','/predictions/'+row['id']+'/cancel')
            print('Cancellation requested for never-started Qwen retry; polling controller retains accounting.')
        else: print('Qwen status: '+current['status']+'; no cancellation sent')

if __name__=='__main__':asyncio.run(main())
