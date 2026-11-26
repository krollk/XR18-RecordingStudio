"""Bounded cloud-only playability trial using the existing shared spending limit."""
import asyncio
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import random
import re
import sys
import time
from urllib.parse import urlsplit
import aiohttp

sys.path.insert(0,'/opt/xr18-studio/current')
sys.path.insert(0,'/home/xradmin')
from studio.song_reference import retrieve

ROOT=Path('/var/lib/xr18-studio/song-playability/20261112')
JOBS=Path('/var/lib/xr18-studio/song-cloud-jobs')
PRIOR=['e4f174a5-32d1-41ad-b376-a8e353b4db1e','a35d9099-1484-4fc9-b70e-614163857756',
       'd2363a6a-5623-47dc-aeb5-4a37f71a38c9','df203008-d26d-4adb-8ec6-bf0d42274e72']
MODELS={'structure':'sakemin/all-in-one-music-structure-analyzer','chords':'triadmusic/chord-detection-cnn-lstm',
        'lyrics':'elevenlabs/scribe-v2','beatcheck':'xavriley/beat_this',
        'forced':'quinten-kamphuis/forced-alignment'}
# Conservative A100 80GB ceiling for the legacy A100 40GB model; invoice pending.
RATES={'structure':.0014,'chords':.000225,'beatcheck':.000225,'forced':.000225}
INPUTS={'structure':{'model':'harmonix-all','activ':False,'embed':False,'sonify':False,'visualize':False,
                    'include_embeddings':False,'include_activations':False},
        'chords':{'chord_vocabulary':'submission','return_lab_file':False},
        'lyrics':{'language_code':'en','timestamps_granularity':'word','tag_audio_events':False,
                  'no_verbatim':False,'diarize':False,'temperature':0,'seed':42},
        'beatcheck':{'constant_tempo':False,'use_dbn':False}}
REFERENCES={
 'motorcycle':{'url':'https://www.youtube.com/watch?v=JCgBAj97d2Q','title':'Motorcycle Emptiness (Remastered)',
  'artist':'Manic Street Preachers','album':'Generation Terrorists','channel_id':'UCEZZSrWEalYfps7ald2v18w',
  'evidence':'https://www.youtube.com/watch?v=JCgBAj97d2Q','duration':369},
 'sympathy':{'url':'https://www.youtube.com/watch?v=uWepTCBBnLo','title':'Sympathy For The Devil (50th Anniversary Edition)',
  'artist':'The Rolling Stones','album':'Beggars Banquet','channel_id':'UCNYhhkQqeFLUc-YEDcLpSYQ',
  'evidence':'https://www.abkco.com/store/beggars-banquet/','duration':378}}

def save(path,value):
    if path == ROOT/'budget.json' and '_uncapped' in value:
        value = {key: item for key, item in value.items() if key != '_uncapped'}
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    temp=path.with_suffix('.pending');temp.write_text(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False),encoding='utf8')
    temp.chmod(0o600);temp.replace(path)

def ledger(*, uncapped=False):
    path=ROOT/'budget.json'
    if path.exists():
        value = json.loads(path.read_text())
        if uncapped:
            value['_uncapped'] = True
        return value
    if uncapped:
        return {'limit_usd': 5, 'prior': [], 'prior_guard_usd': 0, 'results': [], '_uncapped': True}
    prior=[]
    for identity in PRIOR:
        j=json.loads((JOBS/identity/'job.json').read_text())
        if j['status']=='running':raise ValueError('An earlier paid job is still running.')
        prior.append({'job_id':identity,'guard_usd':sum(r.get('cost_guard_usd',0) for r in j['results']),
            'compute_reserve_usd':j.get('budget',{}).get('compute_reserve_usd',0)})
    value={'limit_usd':5,'prior':prior,'prior_guard_usd':sum(r['guard_usd']+r['compute_reserve_usd'] for r in prior),'results':[]}
    save(path,value);return value

def committed(budget):return budget['prior_guard_usd']+sum(r['cost_guard_usd'] for r in budget['results'])


def job_budget(runner):
    if not hasattr(runner, 'research_budget'):
        runner.research_budget = ledger(uncapped=True) if runner.job.get('enforce_spend_cap') is False else ledger()
    return runner.research_budget

def spending_limit(budget):
    return None if budget.get('_uncapped') else budget['limit_usd']


def prediction_timing(result):
    """Report only intervals supported by provider timestamps."""
    def interval(first, last):
        try:
            a, b = (datetime.fromisoformat(result[key].replace('Z','+00:00')) for key in (first,last))
            if a.tzinfo is not None and b.tzinfo is not None and b >= a:
                return round((b-a).total_seconds(), 3)
        except (AttributeError, KeyError, TypeError, ValueError):
            pass
        return None
    return {'queue_seconds':interval('created_at','started_at'),
            'execution_seconds':interval('started_at','completed_at'),
            'total_seconds':interval('created_at','completed_at')}

class ProviderHTTPError(ValueError):
    def __init__(self, status, retry_after=None):
        self.status = status
        self.retry_after = retry_after
        action = {401: 'Check the saved token.', 403: 'Check the token permissions.',
                  402: 'Check the account quota or billing.'}.get(status, '')
        super().__init__(f'Replicate HTTP {status}. {action}'.strip())


async def request(session,method,path,payload=None,form=None,deadline=None):
    attempts = 3 if method == 'GET' else 1
    retry_until = time.monotonic() + 20
    for attempt in range(attempts):
        try:
            return await request_once(session, method, path, payload, form, deadline)
        except (aiohttp.ClientError, TimeoutError, ProviderHTTPError) as error:
            if attempt+1 == attempts or isinstance(error, ProviderHTTPError) and error.status not in (408, 429, 500, 502, 503, 504):
                raise
            delay = 2**attempt + random.uniform(0, .25)
            if isinstance(error, ProviderHTTPError) and error.retry_after:
                value = error.retry_after
                try:
                    seconds = int(value) if value.isdigit() else (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()
                    delay = max(delay, seconds)
                except (TypeError, ValueError, OverflowError):
                    pass
            if delay >= retry_until - time.monotonic():
                raise
            await asyncio.sleep(delay)


async def request_once(session,method,path,payload=None,form=None,deadline=None):
    if not re.fullmatch(r'/(account|files|models/[a-z0-9_-]+/[a-z0-9_-]+|predictions(?:/[a-z0-9]+(?:/cancel)?)?|models/elevenlabs/scribe-v2/predictions)',path):
        raise ValueError('Unsupported cloud endpoint.')
    async with session.request(method,'https://api.replicate.com/v1'+path,json=payload,data=form,
        headers={'Cancel-After':f'{deadline}s'} if deadline else {},allow_redirects=False) as response:
        raw=bytearray()
        async for chunk in response.content.iter_chunked(65536):
            raw.extend(chunk)
            if len(raw)>8*1024*1024:raise ValueError('Cloud response exceeds limit.')
        if response.status>=300:raise ProviderHTTPError(response.status, response.headers.get('Retry-After'))
        return json.loads(raw)

async def preflight(session):
    await request(session,'GET','/account')
    async def one(kind,model):
        value=await request(session,'GET','/models/'+model)
        if value.get('visibility')!='public':raise ValueError('Only public models are permitted.')
        save(ROOT/(kind+'-model.json'),value)
        version=value['latest_version'];schemas=version['openapi_schema']['components']['schemas']
        return {'kind':kind,'model':model,'version':version['id'],'input':schemas['Input'],'output':schemas['Output']}
    print(json.dumps(await asyncio.gather(*(one(k,m) for k,m in MODELS.items()))),flush=True)

async def upload(session,path,folder):
    if not path.is_file() or not 0<path.stat().st_size<=25*1024*1024:raise ValueError('Missing or oversized audio.')
    cached=folder/'upload.json'
    # Give the URL enough lifetime to cover a full prediction and retry.
    if cached.exists() and time.time()-cached.stat().st_mtime < 45*60:
        return json.loads(cached.read_text())
    form=aiohttp.FormData();form.add_field('content',path.read_bytes(),filename=path.name,content_type='application/octet-stream')
    result=await request(session,'POST','/files',form=form);save(cached,result);return result

def output_files(value):
    urls=[]
    def walk(item):
        if isinstance(item,dict):
            for key,entry in item.items():
                if isinstance(entry,str) and entry.startswith('https://'):urls.append((key,entry))
                elif isinstance(entry,(dict,list)):walk(entry)
        elif isinstance(item,list):
            for entry in item:walk(entry)
        elif isinstance(item,str) and item.startswith('https://'):urls.append(('result',item))
    walk(value)
    for i,(key,url) in enumerate(urls):
        parsed=urlsplit(url)
        if not parsed.hostname or not (parsed.hostname=='replicate.delivery' or parsed.hostname.endswith('.replicate.delivery')):continue
        if not re.search(r'\.(json|txt|tsv|csv)$',parsed.path,re.I):continue
        yield re.sub('[^a-zA-Z0-9_-]','_',key)+f'-{i}'+Path(parsed.path).suffix, url


async def collect_output(value,folder):
    # Never send account credentials to delivery URLs.
    folder.mkdir(parents=True,exist_ok=True)
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25),trust_env=False) as client:
        for name, url in output_files(value):
            destination=folder/name
            # The enclosing prediction cache checks the request fingerprint.
            # Provider delivery URLs expire; retain already downloaded evidence.
            if destination.is_file() and 0<destination.stat().st_size<=4*1024*1024:
                try:
                    if destination.suffix.lower()=='.json':json.loads(destination.read_text())
                    continue
                except (ValueError,UnicodeError):pass
            async with client.get(url,allow_redirects=False) as response:
                if response.status!=200:raise ValueError('Cloud result download failed.')
                data=bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    data.extend(chunk)
                    if len(data)>4*1024*1024:raise ValueError('Cloud result too large.')
                pending=destination.with_suffix('.pending')
                pending.write_bytes(data)
                pending.replace(destination)

def aborted_before_start(result):
    # Replicate can omit started_at entirely for never-started predictions.
    return result.get('status')=='aborted' and not result.get('started_at') and not (result.get('metrics') or {}).get('predict_time')


def same_recording_request(previous, current, folder):
    """A refreshed upload URL can address the same fingerprinted input."""
    if not (folder/'measurement-identity.json').is_file():
        return False
    before, after = dict(previous['input']), dict(current['input'])
    media_key = next((key for key in ('audio','music_input') if key in before and key in after),None)
    if media_key is None:
        return False
    before.pop(media_key);after.pop(media_key)
    return {**previous,'input':before} == {**current,'input':after}


MEASUREMENT_FIELDS = {'structure':'downbeats', 'beatcheck':'beats', 'chords':'chord_segments', 'lyrics':'words'}


def attempt_name(kind, attempt):
    return kind + ('-retry1' if attempt else '')


def attempt_row(budget, song, kind, attempt):
    stage = song+'-'+attempt_name(kind, attempt)
    return next((row for row in budget.get('results', []) if row['stage'] == stage), None)


def stage_request(folder, kind, inputs, row, name):
    version = json.loads((ROOT/(kind+'-model.json')).read_text())['latest_version']['id']
    payload = {'input':inputs} if kind.startswith('lyrics') else {'version':version,'input':inputs}
    fingerprint = hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()
    if row and row['request_sha256'] != fingerprint:
        try:
            old=json.loads((folder/(name+'-request.json')).read_text())
        except (OSError, ValueError):
            old=None
        if (not old or hashlib.sha256(json.dumps(old,sort_keys=True).encode()).hexdigest()!=row['request_sha256']
                or not same_recording_request(old,payload,folder)):
            raise ValueError('Saved stage input changed.')
    if row and (row.get('version') != version or row.get('model') != MODELS[kind]):
        raise ValueError('Saved stage model changed.')
    return payload, fingerprint, version


def beat_tsv(text):
    if not isinstance(text,str) or len(text)>4*1024*1024:
        return None
    beats, labels = [], []
    for line in text.splitlines():
        if not line.strip():
            continue
        fields=line.split()
        if len(fields)!=2:
            return None
        try:
            seconds, position = float(fields[0]), int(fields[1])
        except ValueError:
            return None
        if not math.isfinite(seconds) or seconds<0 or beats and seconds<=beats[-1] or not 1<=position<=32:
            return None
        beats.append(seconds)
        labels.append(position)
    if len(beats)<2:
        return None
    return {'beats':beats,'beat_positions':labels,'downbeats':[t for t,p in zip(beats,labels) if p==1]}


def measurement_output(result, folder, field):
    def valid(value):
        if not isinstance(value,dict) or not isinstance(value.get(field),list):
            return False
        events = value[field]
        if field in ('downbeats','beats'):
            return (len(events)>=2 and all(type(t) in (int,float) and math.isfinite(t) and t>=0 for t in events)
                    and all(a < b for a,b in zip(events,events[1:])))
        return all(isinstance(event,dict) for event in events)

    inline = result.get('output')
    if valid(inline):
        return inline
    if field=='beats' and (decoded := beat_tsv(inline)):
        return decoded
    matches = []
    for name, _ in output_files(inline):
        path = folder/name
        if path.suffix.lower() != '.json' and (field!='beats' or path.suffix.lower() not in ('.tsv','.txt')):
            continue
        try:
            if not 0 < path.stat().st_size <= 4*1024*1024:
                continue
            text = path.read_text(encoding='utf8')
            data = json.loads(text) if path.suffix.lower()=='.json' else beat_tsv(text)
        except (OSError, ValueError):
            continue
        if valid(data):
            matches.append(data)
    return matches[0] if len(matches) == 1 else None


def cached_measurement(budget, song, kind, inputs):
    folder = ROOT/song
    receipts = [(attempt, attempt_row(budget, song, kind, attempt)) for attempt in (0, 1)]
    successes = [(attempt, row) for attempt, row in receipts if row and row['status'] == 'succeeded']
    for attempt, row in successes:
        name = attempt_name(kind, attempt)
        try:
            stage_request(folder, kind, inputs, row, name)
            result = json.loads((folder/(name+'-response.json')).read_text(encoding='utf8'))
        except (OSError, ValueError, KeyError):
            continue
        if result.get('status') != 'succeeded' or not result.get('id') or result['id'] != row.get('prediction_id'):
            continue
        output = measurement_output(result, folder/(name+'-artifacts'), MEASUREMENT_FIELDS[kind])
        # Older attempts used the same output directory. Reuse it only when every
        # other receipt is conclusively terminal and there is a single success.
        if output is None and len(successes) == 1 and all(other is row or not other or
                other['status'] in ('aborted','canceled','failed') for _, other in receipts):
            output = measurement_output(result, folder/kind, MEASUREMENT_FIELDS[kind])
        if output is not None:
            return {**result, 'measurement':output, 'selected_attempt':attempt}
    return None


async def predict(session,budget,song,kind,inputs,duration,deadline,*,attempt=0):
    if attempt not in (0,1):raise ValueError('Only one bounded retry is allowed.')
    name=attempt_name(kind,attempt)
    stage=song+'-'+name;folder=ROOT/song;path=folder/(name+'-response.json')
    row=attempt_row(budget,song,kind,attempt)
    request_path=folder/(name+'-request.json')
    artifacts=folder/(name+'-artifacts')
    payload,fingerprint,version=stage_request(folder,kind,inputs,row,name)
    if row:
        if row['status']=='succeeded' and path.exists():
            result=json.loads(path.read_text())
            if result.get('id') != row.get('prediction_id') or result.get('status') != 'succeeded':
                raise ValueError('Saved prediction does not match its receipt.')
            await collect_output(result.get('output'),artifacts)
            return measured_result(result,kind,artifacts,attempt)
        if not row.get('prediction_id') and path.exists():
            saved = json.loads(path.read_text())
            if re.fullmatch(r'[a-z0-9]+', saved.get('id', '')):
                row['prediction_id'] = saved['id']
                save(ROOT/'budget.json',budget)
        if not row.get('prediction_id'):raise ValueError('Previous submission uncertain; no retry.')
        result=await request(session,'GET','/predictions/'+row['prediction_id'])
        save(path, result)
    else:
        cost=math.ceil(duration/60)*.003667 if kind.startswith('lyrics') else RATES[kind]*deadline
        reserved=cost*1.2+.01
        limit = spending_limit(budget)
        if limit is not None and committed(budget)+reserved>limit:raise ValueError('Remaining shared budget would be exceeded.')
        row={'stage':stage,'model':MODELS[kind],'version':version,'status':'submitting','request_sha256':fingerprint,
            'reserved_usd':reserved,'cost_guard_usd':reserved,'deadline_seconds':deadline,'started_unix':time.time()}
        budget['results'].append(row);save(ROOT/'budget.json',budget);save(request_path,payload)
        result=await request(session,'POST','/models/elevenlabs/scribe-v2/predictions' if kind.startswith('lyrics') else '/predictions',payload,deadline=deadline)
        save(path,result);row['prediction_id']=result['id'];save(ROOT/'budget.json',budget)
    started=time.monotonic()
    print(json.dumps({'stage':stage,'status':result['status'],'prediction_id':row['prediction_id']}),flush=True)
    while result['status'] in ('starting','processing'):
        if time.monotonic()-started>deadline+15:
            await request(session,'POST','/predictions/'+row['prediction_id']+'/cancel')
            row['status']='cancel_requested';save(ROOT/'budget.json',budget)
            raise ValueError('Cloud stage exceeded deadline; cancellation requested.')
        await asyncio.sleep(3)
        result=await request(session,'GET','/predictions/'+row['prediction_id']);save(path,result)
    row['status']=result['status'];metrics=result.get('metrics') or {};seconds=metrics.get('predict_time')
    row['provider_timing'] = prediction_timing(result)
    row['terminal_reason'] = (str(result.get('error') or result['status'])[:500]
                              if result['status'] != 'succeeded' else None)
    units=metrics.get('generic_output_count')
    if aborted_before_start(result):cost=0
    elif kind.startswith('lyrics') and type(units) in (int,float):cost=units*.003667
    elif kind in RATES and type(seconds) in (int,float):cost=seconds*RATES[kind]
    else:cost=None
    if cost is not None:row.update(usage_estimate_usd=cost,cost_guard_usd=cost*1.2+.001)
    if aborted_before_start(result):
        row.update(cost_guard_usd=0,cost_basis='Public prediction aborted before starting; uncharged under Replicate deadline billing.')
    row['metrics']=metrics;row['wall_seconds']=round(time.monotonic()-started,3);save(ROOT/'budget.json',budget)
    if result['status']=='succeeded':await collect_output(result.get('output'),artifacts)
    limit = spending_limit(budget)
    print(json.dumps({'stage':stage,'status':result['status'],'seconds':row['wall_seconds'],'usage_estimate_usd':cost,
        'output_type':type(result.get('output')).__name__,'remaining_guard_usd':limit-committed(budget) if limit is not None else None}),flush=True)
    return measured_result(result,kind,artifacts,attempt)


def measured_result(result, kind, artifacts, attempt):
    if result['status'] != 'succeeded' or kind not in MEASUREMENT_FIELDS:
        return result
    measurement = measurement_output(result, artifacts, MEASUREMENT_FIELDS[kind])
    if measurement is None:
        raise ValueError('Successful prediction output unavailable or invalid.')
    return {**result,'measurement':measurement,'selected_attempt':attempt}

async def main():
    from replicate_connection import read_token
    os.umask(0o077);ROOT.mkdir(parents=True,exist_ok=True)
    with (ROOT/'controller.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        budget=ledger()
        async with aiohttp.ClientSession(headers={'Authorization':'Bearer '+read_token()},
            timeout=aiohttp.ClientTimeout(total=45,connect=12),trust_env=False) as session:
            command=sys.argv[1]
            if command=='preflight':await preflight(session);return
            if command=='budget':print(json.dumps(budget));return
            if command not in ('retrieve','analyse','beatcheck','alignshort','lyricrepair'):raise ValueError('Unknown operation.')
            song=sys.argv[2]
            if song not in REFERENCES:raise ValueError('Unknown recording.')
            folder=ROOT/song;folder.mkdir(exist_ok=True)
            audio,manifest=await retrieve(REFERENCES[song],folder/'reference')
            if abs(manifest['decoded_duration_seconds']-REFERENCES[song]['duration'])>3:raise ValueError('Reference duration mismatch.')
            print(json.dumps({'song':song,'reference':manifest}),flush=True)
            if command=='retrieve':return
            if command=='alignshort':
                if song!='motorcycle':raise ValueError('Short alignment gate is Motorcycle only.')
                model=await request(session,'GET','/models/'+MODELS['forced'])
                save(ROOT/'forced-model.json',model)
                rows=json.loads((JOBS/'df203008-d26d-4adb-8ec6-bf0d42274e72'/'draft.json').read_text())['arrangement']['sections'][1]['lyrics']
                clip=folder/'short-15-45.wav'
                proc=await asyncio.create_subprocess_exec('ffmpeg','-nostdin','-v','error','-y','-ss','15','-i',str(audio),'-t','30','-ar','16000','-ac','1',str(clip))
                await asyncio.wait_for(proc.wait(),30)
                if proc.returncode:raise ValueError('Audio crop failed.')
                uploaded=await upload(session,clip,folder/'forced-short')
                result=await predict(session,budget,song,'forced',{'audio':uploaded['urls']['get'],'script':' '.join(r['text'] for r in rows)},30,90)
                print(json.dumps({'output':result.get('output')}),flush=True)
                return
            uploaded=await upload(session,audio,folder);url=uploaded['urls']['get'];duration=manifest['decoded_duration_seconds']
            if command=='lyricrepair':
                kind='lyrics_prompted_v2';MODELS[kind]=MODELS['lyrics']
                save(ROOT/(kind+'-model.json'),json.loads((ROOT/'lyrics-model.json').read_text()))
                source=json.loads((JOBS/'df203008-d26d-4adb-8ec6-bf0d42274e72'/'draft.json').read_text())
                terms=list(dict.fromkeys(re.sub(r'[^\w\s\x27]','',r['text']) for s in source['arrangement']['sections'] for r in s['lyrics']))
                terms=[' '.join(t.split()[:5]) for t in terms]
                terms=[t for t in terms if 0<len(t)<=50]
                await predict(session,budget,song,kind,{**INPUTS['lyrics'],'audio':url,'keyterms':','.join(terms)},duration,45)
                return
            kinds=['beatcheck'] if command=='beatcheck' else ['structure','chords','lyrics']
            results=await asyncio.gather(*(predict(session,budget,song,kind,
                {**INPUTS[kind],('music_input' if kind=='structure' else 'audio'):url},duration,150)
                for kind in kinds),return_exceptions=True)
            failures=[type(r).__name__ if not isinstance(r,ValueError) else str(r) for r in results if isinstance(r,BaseException)]
            if failures:raise ValueError('; '.join(failures))

if __name__=='__main__':
    try:asyncio.run(main())
    except Exception as error:
        print(str(error) if type(error) is ValueError else type(error).__name__,file=sys.stderr);raise SystemExit(1)
