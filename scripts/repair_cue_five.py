"""Bounded Pi-run vocal-stem checks for the remaining five cues."""
import asyncio,fcntl,hashlib,importlib.util,json,os,pwd,sys,time
from pathlib import Path
from urllib.parse import urlsplit
import aiohttp
sys.path.insert(0,'/home/xradmin')
from song_cue_alignment_trial import account,free_only
from song_forced_quality import assess,read_limited
spec=importlib.util.spec_from_file_location('transport','/opt/xr18-studio/cloud-analysis/playability_trial.py')
t=importlib.util.module_from_spec(spec);spec.loader.exec_module(t)
ROOT=t.ROOT/'sanctuary-cue-v2'
OLD=t.ROOT/'sanctuary-forced-repair-v1/short'
JOB=Path('/var/lib/xr18-studio/song-cloud-jobs/75751bbd-52da-44b6-ae49-4ea06d176d40')
REFERENCE=Path('/var/lib/xr18-studio/song-cloud-jobs/0667a471-e1cb-4351-a977-44bed221ed90/reference/reference.webm')
def read(p):return json.loads(p.read_text())
async def download(url,path):
    host=urlsplit(url).hostname
    assert host and (host=='replicate.delivery' or host.endswith('.replicate.delivery'))
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25),trust_env=False) as session:
        async with session.get(url,allow_redirects=False) as response:
            if response.status!=200:raise ValueError('Cached vocal stem is unavailable: HTTP '+str(response.status))
            data=await read_limited(response.content,20*1024*1024)
    path.write_bytes(data)
async def crop(source,path,offset,duration):
    if path.exists():return
    proc=await asyncio.create_subprocess_exec('ffmpeg','-nostdin','-v','error','-y','-ss',str(offset),'-i',str(source),
        '-t',str(duration),'-ac','1','-ar','16000','-c:a','pcm_s16le',str(path),stderr=asyncio.subprocess.PIPE)
    _,err=await asyncio.wait_for(proc.communicate(),25)
    if proc.returncode:raise ValueError('PCM conversion failed.')
async def cue(session,budget,name,source,source_origin,start,end,rows):
    folder=ROOT/name;folder.mkdir(exist_ok=True)
    text='\n'.join(r['text'] for r in rows)
    info={'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'origin':source_origin,'start':start,'end':end,'text':text,'rows':rows}
    fingerprint=hashlib.sha256(json.dumps(info,sort_keys=True).encode()).hexdigest();stage='sanctuary-cue-v2/'+name
    existing=next((r for r in budget['results'] if r['stage']==stage),None)
    if existing:
        assert existing['fingerprint']==fingerprint and existing['status']=='succeeded','Prior request is uncertain; no retry.'
        result=read(folder/'response.json')
    else:
        state=await account(session);free_only(state,1000)
        assert t.committed(budget)+.05<=5
        audio=folder/'audio.wav';await crop(source,audio,start-source_origin,end-start)
        t.save(folder/'input.json',info)
        entry={'stage':stage,'model':'ElevenLabs Cue','status':'submitting','cost_guard_usd':.05,'fingerprint':fingerprint}
        budget['results'].append(entry);t.save(t.ROOT/'budget.json',budget)
        form=aiohttp.FormData();form.add_field('file',audio.read_bytes(),filename='vocals.wav',content_type='audio/wav');form.add_field('text',text)
        begin=time.monotonic()
        try:
            async with session.post('https://api.elevenlabs.io/v1/forced-alignment',data=form,allow_redirects=False) as response:
                entry['http_status']=response.status
                raw=await read_limited(response.content);result=json.loads(raw.replace(session.headers['xi-api-key'].encode(),b'[REDACTED]'))
                t.save(folder/'response.json',result)
                if response.status!=200:raise ValueError('Cue HTTP '+str(response.status))
            entry.update(status='succeeded',usage_estimate_usd=0,cost_guard_usd=0,wall_seconds=round(time.monotonic()-begin,3),
                cost_basis='Free quota preflight; no overage allowed. Aggregate account check follows.')
        finally:t.save(t.ROOT/'budget.json',budget)
    quality=assess(rows,result,start,end-start,{r['line_number']:r for r in read(JOB/'job.json')['quality']['lyrics']})
    t.save(folder/'quality.json',quality)
    print(json.dumps({'name':name,'lines':[r for r in quality['lines'] if r['line_number'] in [31,35,39,46,52]],'loss':result.get('loss')}),flush=True)
async def main(key,replicate):
    ROOT.mkdir(exist_ok=True)
    with (t.ROOT/'controller.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);budget=t.ledger()
        rows=[r for s in read(JOB/'job.json')['song']['arrangement']['sections'] for r in s['lyrics'] if not r.get('timing_origin')]
        if sys.argv[-1]=='transcribe':
            kind='lyrics_disputed_v2';t.MODELS[kind]=t.MODELS['lyrics'];t.save(t.ROOT/(kind+'-model.json'),read(t.ROOT/'lyrics-model.json'))
            async with aiohttp.ClientSession(headers={'Authorization':'Bearer '+replicate},timeout=aiohttp.ClientTimeout(total=30),trust_env=False) as session:
                for name,start,end in [('repeats',168.4,183),('vocal',195,204),('end',223.5,252.541)]:
                    folder=ROOT/('asr-'+name);folder.mkdir(exist_ok=True);clip=folder/'clip.wav';await crop(REFERENCE,clip,start,end-start)
                    uploaded=await t.upload(session,clip,folder)
                    result=await t.predict(session,budget,'sanctuary-cue-v2/asr-'+name,kind,
                        {**t.INPUTS['lyrics'],'audio':uploaded['urls']['get']},end-start,40)
                    t.save(folder/'origin.json',{'offset':start,'duration':end-start})
                    if result.get('output'):print(json.dumps({'region':name,'output':result['output']}),flush=True)
            return
        if sys.argv[-1]=='variants':
            variants=[(31,'repeat2','And the world and the world',168.5,173),
                (35,'repeat3','And the world and the world and the world',175.6,180.2),
                (39,'vowel','Yeah',199.5,203.5),(46,'repeat2','And the world the world',223.5,227),
                (52,'tail','Sanctuary',244.5,249)]
            async with aiohttp.ClientSession(headers={'xi-api-key':key},timeout=aiohttp.ClientTimeout(total=30),trust_env=False) as session:
                for n,label,text,start,end in variants:
                    row=next(r.copy() for r in rows if r['line_number']==n);row['text']=text
                    for suffix,shift in [('',0),('-check',-.4)]:await cue(session,budget,label+'-'+str(n)+suffix,REFERENCE,0,start+shift,end,[row])
            return
        stem=ROOT/'full-vocals.mp3'
        if not stem.exists():
            kind='repair_vocals_v2';t.MODELS[kind]='cjwbw/demucs';t.RATES[kind]=.000225
            t.save(t.ROOT/(kind+'-model.json'),read(t.ROOT/'repair_vocals_v1-model.json'))
            folder=ROOT/'separation';folder.mkdir(exist_ok=True)
            assert t.committed(budget)+.05<=5
            async with aiohttp.ClientSession(headers={'Authorization':'Bearer '+replicate},timeout=aiohttp.ClientTimeout(total=30),trust_env=False) as session:
                uploaded=await t.upload(session,REFERENCE,folder)
                prediction=await t.predict(session,budget,'sanctuary-cue-v2/separation',kind,
                    {'audio':uploaded['urls']['get'],'stem':'vocals','model_name':'htdemucs','shifts':1,'output_format':'mp3'},252.541,60)
                assert prediction['status']=='succeeded','Vocal separation did not complete; no repeat submission.'
            await download(prediction['output']['vocals'],stem)
        async with aiohttp.ClientSession(headers={'xi-api-key':key},timeout=aiohttp.ClientTimeout(total=30),trust_env=False) as session:
            for n,start,end in [(31,168.5,173),(35,175.6,180.2),(39,199.5,203.5),(46,223.5,227),(52,244.5,252)]:
                selected=[r for r in rows if r['line_number']==n]
                for suffix,shift in [('',0),('-check',-.4)]:await cue(session,budget,'stem-'+str(n)+suffix,stem,0,start+shift,end,selected)
if __name__=='__main__':
    from elevenlabs_connection import read_token
    from replicate_connection import read_token as replicate_token
    key=read_token();replicate=replicate_token();user=pwd.getpwnam('xr18-studio');os.setgroups([]);os.setgid(user.pw_gid);os.setuid(user.pw_uid);os.umask(0o077)
    asyncio.run(main(key,replicate))
