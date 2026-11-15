"""Source-first, cloud-only pilot using ElevenLabs' dedicated alignment API.

Runs on the Pi. Only ffmpeg conversion and deterministic checks run locally.
This trial never saves a song or changes chord events.
"""
import asyncio,fcntl,hashlib,importlib.util,json,os,pwd,sys,time
from pathlib import Path
import aiohttp
from song_forced_quality import assess,supplied_lines,transcript_for,read_limited

sys.path.insert(0,'/home/xradmin')
spec=importlib.util.spec_from_file_location('transport','/opt/xr18-studio/cloud-analysis/playability_trial.py')
t=importlib.util.module_from_spec(spec);spec.loader.exec_module(t)
ROOT=t.ROOT/'sanctuary-cue-v1'
JOB=Path('/var/lib/xr18-studio/song-cloud-jobs/75751bbd-52da-44b6-ae49-4ea06d176d40')
REFERENCE=Path('/var/lib/xr18-studio/song-cloud-jobs/0667a471-e1cb-4351-a977-44bed221ed90/reference/reference.webm')
WINDOWS={'opening':(28,46),'verse':(69,86),'vocals':(116.5,133.5),
    'bridge':(152,183),'outro':(194,231),'tail':(227,252.541)}
SINGLE_LINES=(9,17,18,27,31,35,39,46,49,50,51,52)
_account_cache=None
_account_checked=0
def read(p):return json.loads(p.read_text())
def log(message):
    p=ROOT/'activity.json';events=read(p) if p.exists() else []
    events.append({'unix':time.time(),'message':message});t.save(p,events)
    print(json.dumps({'message':message}),flush=True)

async def account(session):
    global _account_cache,_account_checked
    if _account_cache is not None and time.monotonic()-_account_checked<30:return _account_cache.copy()
    async with session.get('https://api.elevenlabs.io/v1/user/subscription',allow_redirects=False) as response:
        if response.status!=200:raise ValueError('Account allowance check returned HTTP '+str(response.status)+'. No alignment request submitted.')
        data=await response.json()
    result={k:data.get(k) for k in ('tier','status','character_count','character_limit',
        'max_credit_limit_extension','can_extend_character_limit','allowed_to_extend_character_limit','current_overage')}
    result['remaining_credits']=data['character_limit']-data['character_count']
    _account_cache=result.copy();_account_checked=time.monotonic()
    return result

def free_only(state,minimum):
    if state['tier']!='free' or state['status'] not in ('active','free') or state['remaining_credits']<minimum:
        raise ValueError('The free allowance is unavailable or insufficient. No purchase or alignment request submitted.')
    if state.get('max_credit_limit_extension')!=0 or state.get('allowed_to_extend_character_limit') is True:
        raise ValueError('Overages must be disabled for this free-only trial.')
    if float((state.get('current_overage') or {}).get('amount',0))!=0:
        raise ValueError('Account overage exists; stop for billing review.')

async def pcm(path,offset,duration):
    if path.exists():return
    proc=await asyncio.create_subprocess_exec('ffmpeg','-nostdin','-v','error','-y','-ss',str(offset),
        '-i',str(REFERENCE),'-t',str(duration),'-ac','1','-ar','16000','-c:a','pcm_s16le',str(path),
        stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.PIPE)
    _,err=await asyncio.wait_for(proc.communicate(),30)
    if proc.returncode:raise ValueError('Audio conversion failed: '+err.decode(errors='replace')[:200])

async def run(session,budget,mode):
    job=read(JOB/'job.json');song=job['song'];manifest=job['quality']['source_manifest']
    assert hashlib.sha256(REFERENCE.read_bytes()).hexdigest()==manifest['audio_sha256']
    if mode=='full':
        if not (ROOT/'short-quality.json').exists() or not read(ROOT/'short-quality.json')['short_gate_passed']:
            raise ValueError('The short test has not passed. No full-song request submitted.')
        offset=0;duration=manifest['decoded_duration_seconds'];reserve=.25;minimum=2500
    elif mode in ('short','short-recovery'):offset=157;duration=26.2;reserve=.10;minimum=1000
    elif mode.removesuffix('-check') in WINDOWS:
        begin,end=WINDOWS[mode.removesuffix('-check')]
        offset=begin-(.6 if mode.endswith('-check') else 0)
        duration=end-offset;reserve=.10;minimum=1000
    elif mode.startswith('line-'):
        number=int(mode.split('-')[1]);all_rows=supplied_lines(song)
        row=next(r for r in all_rows if r['line_number']==number)
        following=next((r['start_seconds'] for r in all_rows if r['start_seconds']>row['start_seconds']),manifest['decoded_duration_seconds']-1.5)
        offset=max(0,row['start_seconds']-1.5-(.4 if mode.endswith('-check') else 0))
        duration=min(following-.2,row['start_seconds']+5)-offset;reserve=.10;minimum=1000
    else:raise ValueError('Unknown operation.')
    rows=[row.copy()] if mode.startswith('line-') else supplied_lines(song,begin if mode.removesuffix('-check') in WINDOWS else offset,offset+duration)
    text=transcript_for(rows)
    if mode.removesuffix('-check') in WINDOWS:text=text.replace('-',' ')
    folder=ROOT/mode;folder.mkdir(exist_ok=True)
    info={'offset_seconds':offset,'duration_seconds':duration,'source_rows':rows,
        'audio_sha256':manifest['audio_sha256'],'supplied_text':text,
        'source_policy':'Use published lyric text; omit audio-added fragments from the input. No transcription fallback needed.'}
    fingerprint=hashlib.sha256(json.dumps(info,sort_keys=True).encode()).hexdigest()
    stage='sanctuary-cue-v1/'+mode
    entry=next((r for r in budget['results'] if r['stage']==stage),None)
    if entry:
        if entry['request_sha256']!=fingerprint:raise ValueError('Saved alignment input differs; no retry.')
        if entry['status']!='succeeded':raise ValueError('Prior request failed or is uncertain; automatic retry disabled.')
        result=read(folder/'response.json');log('Reusing completed '+mode+' alignment without another request.')
    else:
        before=await account(session);free_only(before,minimum)
        if t.committed(budget)+reserve>budget['limit_usd']:raise ValueError('Shared $5 limit blocks this request.')
        audio=folder/'audio.wav';await pcm(audio,offset,duration)
        t.save(folder/'input.json',info);t.save(folder/'account-before.json',before)
        entry={'stage':stage,'model':'ElevenLabs forced-alignment (Cue)','status':'submitting',
            'request_sha256':fingerprint,'cost_guard_usd':reserve,'reserved_usd':reserve,'started_unix':time.time()}
        budget['results'].append(entry);t.save(t.ROOT/'budget.json',budget)
        form=aiohttp.FormData();form.add_field('file',audio.read_bytes(),filename='album-excerpt.wav',content_type='audio/wav')
        form.add_field('text',text)
        log('Submitting '+mode+' known-lyrics alignment using the free allowance; chords are not sent or recomputed.')
        started=time.monotonic()
        try:
            async with session.post('https://api.elevenlabs.io/v1/forced-alignment',data=form,allow_redirects=False) as response:
                entry['http_status']=response.status
                entry['request_id']=response.headers.get('request-id') or response.headers.get('x-request-id')
                raw=await read_limited(response.content)
                raw=raw.replace(session.headers['xi-api-key'].encode(),b'[REDACTED]')
                (folder/'response-body.json').write_bytes(raw)
                result=json.loads(raw)
                if response.status!=200:
                    t.save(folder/'error.json',result)
                    entry['status']='rejected'
                    raise ValueError('Forced alignment returned HTTP '+str(response.status)+'; exact response saved to error.json.')
            t.save(folder/'response.json',result);entry['status']='succeeded'
        except Exception:
            if entry['status']=='submitting':entry['status']='outcome_uncertain'
            raise
        finally:
            entry['wall_seconds']=round(time.monotonic()-started,3)
            try:
                after=await account(session);t.save(folder/'account-after.json',after)
                used=after['character_count']-before['character_count'];entry['credits_used_observed']=used
                if 0<=used<=before['remaining_credits'] and after['tier']=='free' and float((after.get('current_overage') or {}).get('amount',0))==0:
                    entry.update(usage_estimate_usd=0.0,cost_guard_usd=0.0,
                        cost_basis='Observed free-plan quota usage, within included credits, with no overage. No top-up or subscription purchased.')
                entry['nominal_list_price_usd']=duration/3600*.20
            except Exception as error:entry['allowance_after_error']=type(error).__name__
            t.save(t.ROOT/'budget.json',budget)
    quality=assess(rows,result,offset,duration,{r['line_number']:r for r in job['quality']['lyrics']})
    t.save(ROOT/(mode+'-quality.json'),quality)
    if mode=='short-recovery':t.save(ROOT/'short-quality.json',quality)
    print(json.dumps({'mode':mode,'quality':{k:v for k,v in quality.items() if k!='lines'},
        'line_summary':[{k:r[k] for k in ('line_number','start_seconds','end_seconds','structural_checks_passed','rejection_reasons')} for r in quality['lines']],
        'usage':entry,'remaining_guard_usd':budget['limit_usd']-t.committed(budget)}),flush=True)
    log(mode+' alignment complete. Short gate: '+str(quality['short_gate_passed'])+'. No saved song changed.')

async def main(key):
    ROOT.mkdir(exist_ok=True)
    with (t.ROOT/'controller.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        budget=t.ledger();assert budget['limit_usd']==5
        async with aiohttp.ClientSession(headers={'xi-api-key':key},timeout=aiohttp.ClientTimeout(total=50,connect=12),trust_env=False) as session:
            if sys.argv[1]=='preflight':
                state=await account(session);t.save(ROOT/'account-preflight.json',state)
                print(json.dumps(state),flush=True);free_only(state,1000)
            elif sys.argv[1]=='inspect':
                print(json.dumps({'requests':[r for r in budget['results'] if r['stage'].startswith('sanctuary-cue-v1/')],
                    'allowance':await account(session)}),flush=True)
            elif sys.argv[1]=='windows':
                for mode in WINDOWS:await run(session,budget,mode)
            elif sys.argv[1]=='window-checks':
                for mode in WINDOWS:await run(session,budget,mode+'-check')
            elif sys.argv[1] in ('single-lines','single-checks'):
                for number in SINGLE_LINES:await run(session,budget,'line-'+str(number)+('-check' if sys.argv[1]=='single-checks' else ''))
            else:await run(session,budget,sys.argv[1])

if __name__=='__main__':
    from elevenlabs_connection import read_token
    key=read_token();user=pwd.getpwnam('xr18-studio');os.setgroups([]);os.setgid(user.pw_gid);os.setuid(user.pw_uid);os.umask(0o077)
    asyncio.run(main(key))
