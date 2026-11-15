"""Conditional full-song cloud analysis; no local inference or chord changes."""
import asyncio
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import urllib.parse

import aiohttp
import song_replicate_trial as t
from run_replicate_short import stage
from replicate_connection import read_token

SOURCE=Path('/var/lib/xr18-studio/song-local-jobs/96c74017-4aa2-4c80-bcd4-168a830a2143')
SOURCE_SHA='4749555b1f7d052f70402b19eb72ed12af30f706c940893043542b4d69aec0ea'

def duration(path):
    return float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration',
        '-of','default=noprint_wrappers=1:nokey=1',str(path)],text=True))

async def download(url,path):
    parsed=urllib.parse.urlsplit(url)
    if parsed.scheme!='https' or not (parsed.hostname=='replicate.delivery' or (parsed.hostname or '').endswith('.replicate.delivery')):
        raise ValueError('Unexpected cloud output host')
    if path.exists():return
    # Separate anonymous session: never send the account token to delivery hosts.
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120),trust_env=False) as s:
        async with s.get(url,allow_redirects=False) as r:
            if r.status!=200:raise ValueError('Cloud audio download failed')
            tmp=path.with_suffix('.pending');count=0
            with tmp.open('wb') as out:
                async for data in r.content.iter_chunked(65536):
                    count+=len(data)
                    if count>25*1024*1024:raise ValueError('Cloud audio exceeds limit')
                    out.write(data)
            tmp.replace(path)

async def main():
    os.umask(0o077)
    gate=json.loads((t.FOLDER/'scribe-acoustic-quality.json').read_text())
    if not gate['short_gate_passed']:raise ValueError('Full song requires passing short check')
    if hashlib.sha256((SOURCE/'reference.webm').read_bytes()).hexdigest()!=SOURCE_SHA:
        raise ValueError('Reference audio changed')
    previous=json.loads((t.FOLDER/'qwen-start.json').read_text())
    for name,digest in previous['previous_chord_sha256'].items():
        if hashlib.sha256((t.FOLDER/(name+'.json')).read_bytes()).hexdigest()!=digest:
            raise ValueError('Existing chord evidence changed')
    with (t.FOLDER/'controller.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        async with aiohttp.ClientSession(headers={'Authorization':'Bearer '+read_token()},
            timeout=aiohttp.ClientTimeout(total=90,connect=15),trust_env=False) as s:
            uploaded=await t.upload(s,SOURCE/'reference.webm')
            vocals=await stage(s,'vocals','scribe-full-vocals',{
                'audio':uploaded['urls']['get'],'stem':'vocals','model_name':'htdemucs',
                'shifts':1,'output_format':'mp3','mp3_bitrate':192},300)
            path=t.FOLDER/'scribe-full-vocals.mp3'
            await download(vocals['vocals'],path)
            measured=duration(path);expected=duration(SOURCE/'reference.webm')
            if abs(measured-expected)>.1:raise ValueError('Cloud stem duration changed')
            t.save(t.FOLDER/'scribe-full-input.json',{'source_sha256':SOURCE_SHA,
                'duration_seconds':measured,'reference_duration_seconds':expected,
                'saved_timestamps_used_for_inference':False,'local_models_run':False})
            file=await t.upload(s,path)
            await t.predict(s,{'stage':'scribe-full-transcribe','model':'scribe',
                'hardware':'audio-minutes','audio_seconds':measured,'deadline_seconds':300,
                'input':{'audio':file['urls']['get'],'language_code':'en',
                    'timestamps_granularity':'word','tag_audio_events':False,
                    'no_verbatim':False,'diarize':False,'temperature':0,'seed':42}})
            result=json.loads((t.FOLDER/'scribe-full-transcribe.json').read_text())
            if result['status']!='succeeded':raise ValueError('Full transcription failed')
            text=' '.join(w['text'] for w in result['output']['words'] if w['type']=='word')
            await stage(s,'crosscheck','scribe-full-acoustic-align',{
                'audio_file':file['urls']['get'],'transcript':text,'show_probabilities':True},300)
            await stage(s,'transcribe','scribe-full-whisperx',{
                'audio_file':file['urls']['get'],'language':'en','align_output':True,
                'diarization':False,'temperature':0},180)
            job=json.loads(t.JOB.read_text());job.update(status='ready',
                message='Full cloud lyric outputs received; automatic quality checks pending. Chords preserved.')
            t.save(t.JOB,job)
            print('Full-song cloud outputs saved; no local inference or library changes.')

if __name__=='__main__':asyncio.run(main())
