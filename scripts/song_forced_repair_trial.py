"""Cloud vocal separation and paired forced alignment; no local ML imports."""
import asyncio,copy,fcntl,hashlib,importlib.util,json,math,os,pwd,re,statistics,sys,time
from pathlib import Path
from urllib.parse import urlsplit
import aiohttp
sys.path.insert(0,'/opt/xr18-studio/current')
sys.path.insert(0,'/home/xradmin')
spec=importlib.util.spec_from_file_location('transport','/opt/xr18-studio/cloud-analysis/playability_trial.py')
t=importlib.util.module_from_spec(spec);spec.loader.exec_module(t)
MODELS={'repair_vocals_v1':('cjwbw/demucs',.000225),
 'repair_stable_v1':('cureau/force-align-wordstamps',.0001),
 'repair_mms_v1':('quinten-kamphuis/forced-alignment',.000225),
 'repair_qwen_v1':('twangodev/qwenasr',.000225)}
ROOT=t.ROOT/'sanctuary-forced-repair-v1'
JOB=Path('/var/lib/xr18-studio/song-cloud-jobs/75751bbd-52da-44b6-ae49-4ea06d176d40')

def log(message):
    path=ROOT/'activity.json';rows=json.loads(path.read_text()) if path.exists() else []
    rows.append({'time':time.time(),'message':message});t.save(path,rows)
    print(json.dumps({'message':message}),flush=True)

async def preflight(session):
    results=[]
    for kind,(model,rate) in MODELS.items():
        value=await t.request(session,'GET','/models/'+model)
        assert value['visibility']=='public'
        t.save(t.ROOT/(kind+'-model.json'),value)
        schema=value['latest_version']['openapi_schema']['components']['schemas']
        results.append({'kind':kind,'model':model,'version':value['latest_version']['id'],
            'input':schema['Input'],'output':schema['Output']})
    print(json.dumps(results),flush=True)

def tokens(text):return re.findall(r"[a-z]+(?:'[a-z]+)?",text.lower().replace('’',"'"))

async def crop(source,path,start,duration):
    if path.exists():return
    process=await asyncio.create_subprocess_exec('ffmpeg','-nostdin','-v','error','-y',
        '-ss',str(start),'-i',str(source),'-t',str(duration),'-ar','44100','-ac','2',
        '-codec:a','libmp3lame','-b:a','192k',str(path),stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.PIPE)
    _,error=await asyncio.wait_for(process.communicate(),25)
    if process.returncode:raise ValueError('Excerpt preparation failed: '+error.decode(errors='replace')[:300])

async def predict(session,budget,region,kind,inputs,duration,deadline=150):
    baseline=json.loads((ROOT/'budget-before.json').read_text())
    if t.committed(budget)-t.committed(baseline)+t.RATES[kind]*deadline*1.2+.01>.45:
        raise ValueError('This repair trial reached its additional $0.45 guard; no request submitted.')
    result=await t.predict(session,budget,'sanctuary-forced-repair-v1/'+region,kind,inputs,duration,deadline)
    if result['status']!='succeeded':
        log(kind+' stopped: '+result['status']+' '+str(result.get('error')))
        raise ValueError('Cloud stage did not succeed: '+kind)
    return result['output']

def check(info,stable,mms,quality):
    a=stable.get('wordstamps',[]);b=mms
    wanted=info['transcript'].split()
    def mapping(words):
        normalized=[];indices=[]
        for i,w in enumerate(words):
            for word in tokens(w.get('word','')):normalized.append(word);indices.append(i)
        # Forced alignment must preserve the supplied word sequence exactly.
        if normalized!=wanted:return {},False
        return {i:words[indices[i]] for i in range(len(indices))},True
    aa,ok_a=mapping(a);bb,ok_b=mapping(b)
    valid=lambda w:all(type(w.get(k)) in (int,float) and math.isfinite(w[k]) for k in ('start','end')) and 0<=w['start']<w['end']<=info['duration_seconds']+.05
    rows=[]
    for line in info['lines']:
        positions=[i for i,n in enumerate(info['owners']) if n==line['line_number']]
        aw=[aa.get(i,{}) for i in positions];bw=[bb.get(i,{}) for i in positions]
        good=ok_a and ok_b and all(valid(w) for w in aw+bw)
        if good:good=all(y['start']>=x['start'] and y['start']-x['end']<=2 for ws in (aw,bw) for x,y in zip(ws,ws[1:]))
        delta=abs(aw[0]['start']-bw[0]['start']) if good else None
        probability=statistics.median([w.get('probability',0) for w in aw]) if good else 0
        accepted=good and delta<=.5 and probability>=.5 and abs(aw[0]['start']+info['offset_seconds']-line['start_seconds'])<=3
        prior=quality[line['line_number']]
        control=prior['status']=='audio_estimate'
        control_delta=abs(aw[0]['start']+info['offset_seconds']-line['start_seconds']) if good and control else None
        rows.append({'line_number':line['line_number'],'accepted':accepted,'control':control,
            'control_delta':control_delta,'start_seconds':aw[0].get('start',0)+info['offset_seconds'] if good else None,
            'end_seconds':aw[-1].get('end',0)+info['offset_seconds'] if good else None,
            'onset_disagreement_seconds':delta,'median_probability':probability,'complete_word_coverage':good})
    controls=[r for r in rows if r['control']]
    passed=len(controls)>=3 and all(r['accepted'] and r['control_delta']<=.5 for r in controls) and any(r['accepted'] for r in rows if not r['control'])
    return {'passed':passed,'lines':rows,'new_accepted':sum(r['accepted'] and not r['control'] for r in rows),
        'supplied_words':len(wanted),'stable_words':len(a),'mms_words':len(b),'calibrated_accuracy':False}

async def short(session,budget):
    job=json.loads((JOB/'job.json').read_text());song=job['song'];manifest=job['quality']['source_manifest']
    reference=Path('/var/lib/xr18-studio/song-cloud-jobs/0667a471-e1cb-4351-a977-44bed221ed90/reference/reference.webm')
    assert hashlib.sha256(reference.read_bytes()).hexdigest()==manifest['audio_sha256']
    region='short';folder=ROOT/region;folder.mkdir(exist_ok=True)
    lines=[r for s in song['arrangement']['sections'] for r in s['lyrics']
        if 157<=r['start_seconds']<183.2 and not r.get('timing_origin')]
    words=[];owners=[]
    for row in lines:
        parts=tokens(row['text']);words.extend(parts);owners.extend([row['line_number']]*len(parts))
    info={'offset_seconds':157,'duration_seconds':26.2,'transcript':' '.join(words),'owners':owners,'lines':lines,
        'source_audio_sha256':manifest['audio_sha256'],'source':'Existing published lyric cues; audio-derived duplicate fragments excluded from transcript.'}
    t.save(folder/'input.json',info)
    clip=folder/'mix.mp3';await crop(reference,clip,157,26.2)
    uploaded=await t.upload(session,clip,folder)
    log('Short test: isolating vocals in the cloud for three unresolved lyric cues and four control cues.')
    vocals=await predict(session,budget,region,'repair_vocals_v1',{'audio':uploaded['urls']['get'],
        'stem':'vocals','model_name':'htdemucs','shifts':1,'output_format':'mp3'},26.2)
    assert urlsplit(vocals['vocals']).hostname.endswith('replicate.delivery')
    log('Aligning the sourced lyric transcript with two cloud aligners.')
    results=await asyncio.gather(
        predict(session,budget,region,'repair_stable_v1',{'audio_file':vocals['vocals'],'transcript':info['transcript'],'show_probabilities':True},26.2),
        predict(session,budget,region,'repair_mms_v1',{'audio':vocals['vocals'],'script':info['transcript']},26.2),return_exceptions=True)
    for result in results:
        if isinstance(result,BaseException):raise result
    report=check(info,*results,{r['line_number']:r for r in job['quality']['lyrics']})
    t.save(folder/'quality.json',report);print(json.dumps(report),flush=True)
    log('Short quality gate '+('passed' if report['passed'] else 'did not pass')+'; '+str(report['new_accepted'])+' unresolved cues have paired alignment evidence.')

async def qwen_short(session,budget,retry=False):
    kind='repair_qwen_v1'
    model=await t.request(session,'GET','/models/'+MODELS[kind][0])
    schemas=model['latest_version']['openapi_schema']['components']['schemas'];schema=schemas['Input']
    assert {'audio','mode','text','language'}<=set(schema['properties'])
    mode=schema['properties']['mode'];mode=schemas[mode['allOf'][0]['$ref'].rsplit('/',1)[1]] if 'allOf' in mode else mode
    assert 'align' in mode['enum']
    t.save(t.ROOT/(kind+'-model.json'),model)
    folder=ROOT/'short';info=json.loads((folder/'input.json').read_text())
    vocals=json.loads((folder/'repair_vocals_v1-response.json').read_text())['output']['vocals']
    log('Qwen forced alignment: using published words on the cached cloud-separated vocal excerpt; no transcription requested.')
    region='short-qwen-retry' if retry else 'short'
    if retry:
        previous=json.loads((folder/'repair_qwen_v1-response.json').read_text())
        assert previous['status']=='aborted' and previous.get('output') is None
    output=await predict(session,budget,region,kind,{'audio':vocals,'mode':'align',
        'text':info['transcript'],'language':'English'},info['duration_seconds'],150 if retry else 90)
    words=output.get('timestamps',[])
    normalized=[{'word':w['text'],'start':w['start_time'],'end':w['end_time']} for w in words]
    stable=json.loads((folder/'repair_stable_v1-response.json').read_text())['output']
    job=json.loads((JOB/'job.json').read_text())
    report=check(info,stable,normalized,{r['line_number']:r for r in job['quality']['lyrics']})
    report['comparison_provider']='qwen';report['qwen_word_count']=len(normalized)
    report['mms_words_excluded']=True
    t.save(folder/'qwen-quality.json',report)
    print(json.dumps(report),flush=True)

async def line_short(session,budget):
    job=json.loads((JOB/'job.json').read_text())
    rows=[r for s in job['song']['arrangement']['sections'] for r in s['lyrics'] if not r.get('timing_origin')]
    quality={r['line_number']:r for r in job['quality']['lyrics']}
    reference=Path('/var/lib/xr18-studio/song-cloud-jobs/0667a471-e1cb-4351-a977-44bed221ed90/reference/reference.webm')
    assert hashlib.sha256(reference.read_bytes()).hexdigest()==job['quality']['source_manifest']['audio_sha256']
    async def one(n):
        row=next(r for r in rows if r['line_number']==n);i=rows.index(row)
        start=max(0,row['start_seconds']-1.1)
        duration=min(8,rows[i+1]['start_seconds']-.15-start)
        region='line-'+str(n);folder=ROOT/region;folder.mkdir(exist_ok=True)
        info={'line_number':n,'offset_seconds':start,'duration_seconds':duration,'text':row['text'],
            'control':quality[n]['status']=='audio_estimate','prior_start_seconds':row['start_seconds']}
        t.save(folder/'input.json',info)
        clip=folder/'mix.mp3';await crop(reference,clip,start,duration)
        uploaded=await t.upload(session,clip,folder)
        output=await predict(session,budget,region,'repair_stable_v1',
            {'audio_file':uploaded['urls']['get'],'transcript':row['text'],'show_probabilities':True},duration,45)
        words=output.get('wordstamps',[])
        valid=bool(words) and tokens(' '.join(w['word'] for w in words))==tokens(row['text'])
        valid=valid and all(0<=w['start']<w['end']<=duration+.05 for w in words)
        valid=valid and all(b['start']>=a['start'] and b['start']-a['end']<=2 for a,b in zip(words,words[1:]))
        probability=statistics.median(w.get('probability',0) for w in words) if words else 0
        onset=start+words[0]['start'] if words else None
        delta=abs(onset-row['start_seconds']) if onset is not None else None
        return {**info,'complete_word_coverage':valid,'median_probability':probability,
            'start_seconds':onset,'end_seconds':start+words[-1]['end'] if words else None,
            'source_delta_seconds':delta,'accepted':bool(valid and probability>=.5 and delta<=.5)}
    log('Final short test: aligning three published lines and three existing control lines separately; no transcription requested.')
    results=await asyncio.gather(*(one(n) for n in (1,2,3,9,10,27)),return_exceptions=True)
    reports=[r if not isinstance(r,BaseException) else {'accepted':False,'error':str(r)} for r in results]
    passed=all(r.get('accepted') for r in reports if r.get('control')) and any(r.get('accepted') for r in reports if r.get('control') is False) and not any('error' in r for r in reports)
    report={'passed':passed,'lines':reports,'calibrated_accuracy':False}
    t.save(ROOT/'line-short-quality.json',report);print(json.dumps(report),flush=True)

async def main(token):
    ROOT.mkdir(parents=True,exist_ok=True)
    with (t.ROOT/'controller.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        b=t.ledger()
        assert b['limit_usd']==5
        for kind,(model,rate) in MODELS.items():t.MODELS[kind]=model;t.RATES[kind]=rate
        if not (ROOT/'budget-before.json').exists():t.save(ROOT/'budget-before.json',b)
        async with aiohttp.ClientSession(headers={'Authorization':'Bearer '+token},
                timeout=aiohttp.ClientTimeout(total=45,connect=12),trust_env=False) as session:
            if sys.argv[1]=='preflight':await preflight(session)
            elif sys.argv[1]=='short':await short(session,b)
            elif sys.argv[1]=='qwen-short':await qwen_short(session,b)
            elif sys.argv[1]=='qwen-short-retry':await qwen_short(session,b,True)
            elif sys.argv[1]=='line-short':await line_short(session,b)
            elif sys.argv[1]=='search':
                for query in ('forced alignment','Qwen align'):
                    async with session.get('https://api.replicate.com/v1/search',params={'query':query,'limit':10},allow_redirects=False) as response:
                        response.raise_for_status();data=await response.json()
                    t.save(ROOT/('search-'+query.replace(' ','-')+'.json'),data)
                    print(json.dumps({'query':query,'keys':list(data),'models':[
                        {k:m.get(k) for k in ('owner','name','description','url')} for m in data.get('models',[])]}),flush=True)
            else:raise ValueError('Unsupported trial operation')

if __name__=='__main__':
    from replicate_connection import read_token
    token=read_token()
    # Keep every artifact and shared-ledger write owned by Studio, not root.
    user=pwd.getpwnam('xr18-studio');os.setgroups([]);os.setgid(user.pw_gid);os.setuid(user.pw_uid)
    os.umask(0o077)
    asyncio.run(main(token))
