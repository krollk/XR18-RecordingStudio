"""Budgeted, cached OpenAI cloud-DSP fallback for unavailable chord workers."""
import asyncio,hashlib,json,math
from studio import chord_measurement, timing_audio_worker

VERSION = timing_audio_worker.VERSION

def validate(result,manifest,audio_sha):
    if (result.get('version')!=VERSION or result.get('reference_sha256')!=manifest['audio_sha256'] or
        result.get('audio_sha256')!=audio_sha or abs(result.get('duration_seconds',0)-manifest['decoded_duration_seconds'])>.05):
        raise ValueError('Cloud chord result does not match the supplied audio.')
    events=result.get('chord_segments',[]);last=0
    if not events:raise ValueError('Chord fallback returned no harmonic analysis.')
    for e in events:
        a,b=e.get('start_time'),e.get('end_time')
        if not all(type(t) in (int,float) and math.isfinite(t) for t in (a,b)) or not 0<=a<b<=manifest['decoded_duration_seconds']+.05 or abs(a-last)>.02:
            raise ValueError('Cloud chord fallback returned invalid or incomplete intervals.')
        last=b
    if abs(last-manifest['decoded_duration_seconds'])>.05:raise ValueError('Cloud chord fallback does not cover this recording.')
    if any(type(e.get('supported')) is not bool for e in events):
        raise ValueError('Cloud chords lack per-passage support checks.')
    return result


async def analyse_local(runner, transport, reference, manifest, grid, section_starts=()):
    """Measure harmonies on the Pi with bounded CPU and no provider request."""
    folder = transport.ROOT / manifest['audio_sha256'] / 'local-harmony'
    folder.mkdir(parents=True, exist_ok=True)
    options = {'reference_sha256': manifest['audio_sha256'], 'grid': grid, 'section_starts': section_starts}
    identity = hashlib.sha256(json.dumps([VERSION, options], sort_keys=True).encode()).hexdigest()[:16]
    path = folder / (identity+'.json')
    if path.exists():
        cached = json.loads(path.read_text())
        return {'id':identity, 'status':'succeeded', 'output':validate(cached['result'], manifest, cached['pcm_sha256'])}
    if runner.remaining() < 45:
        raise ValueError('Insufficient time for Pi harmonic analysis. Resume to continue.')
    result = await chord_measurement.measure_reference(reference, folder, folder/'numba', options,
                                                       timeout=max(1, runner.remaining()-25))
    pcm_sha256 = hashlib.sha256((folder/'chords.wav').read_bytes()).hexdigest()
    validate(result, manifest, pcm_sha256)
    result['provider'] = 'Pi harmonic analysis using CQT and STFT'
    transport.save(path, {'pcm_sha256':pcm_sha256, 'result':result})
    return {'id':identity, 'status':'succeeded', 'output':result}


async def analyse(runner,transport,reference,manifest,grid,section_starts=()):
    options={'reference_sha256':manifest['audio_sha256'],'grid':grid,'section_starts':section_starts}
    identity=hashlib.sha256(json.dumps(options,sort_keys=True).encode()).hexdigest()[:16]
    recording=transport.ROOT/manifest['audio_sha256'][:24]
    previous=recording/'cloud-chroma-v3'/'state.json'
    if previous.exists() and json.loads(previous.read_text()).get('status')!='completed':
        raise ValueError('Previous cloud chord fallback is unresolved; duplicate paid submission blocked.')
    folder=recording/VERSION/identity;folder.mkdir(parents=True,exist_ok=True)
    state_path=folder/'state.json';result_path=folder/'result.json';wav=folder/'reference.wav'
    state=json.loads(state_path.read_text()) if state_path.exists() else {}
    if state.get('status')=='completed' and result_path.exists():
        result=validate(json.loads(result_path.read_text()),manifest,state['audio_sha256'])
        runner.save('Reusing the OpenAI cloud chord measurement for this exact recording; no repeat charge.')
        return {'id':state['response_id'],'status':'succeeded','output':result}
    if state:raise ValueError('Previous cloud chord fallback is unresolved; duplicate paid submission blocked. '+str(state.get('error','')))
    if not getattr(runner,'key',None):raise ValueError('OpenAI chord fallback requires Song lookup to be configured.')
    if runner.remaining()<45:raise ValueError('Not enough time remains for the cloud chord fallback; retry reuses saved measurements.')
    uncapped = runner.job.get('enforce_spend_cap') is False
    budget = transport.job_budget(runner)
    reserve=.03
    # Reserve both container and the maximum documented Luna input/output guard.
    token_reserve=(922000*.25+1800*.75)/1e6
    if not uncapped and transport.committed(budget)+reserve+token_reserve>budget['limit_usd']:
        raise ValueError('Remaining shared budget cannot cover the cloud chord fallback; no request submitted.')
    proc=await asyncio.create_subprocess_exec(*chord_measurement.pcm_command(reference,wav),stderr=asyncio.subprocess.PIPE)
    try:_,err=await asyncio.wait_for(proc.communicate(),20)
    except BaseException:proc.kill();await proc.wait();raise
    if proc.returncode:raise ValueError('Chord audio conversion failed before cloud upload.')
    sha=hashlib.sha256(wav.read_bytes()).hexdigest()
    stage=manifest['audio_sha256'][:24]+':'+VERSION+':'+identity+'-container'
    row={'stage':stage,'model':'OpenAI Code Interpreter 1GB','status':'submitted','cost_guard_usd':reserve,'reserved_usd':reserve}
    budget['results'].append(row);transport.save(transport.ROOT/'budget.json',budget)
    state={'status':'submitted','audio_sha256':sha,'reference_sha256':manifest['audio_sha256']}
    transport.save(state_path,state)
    runner.save('Chord service unavailable: using OpenAI cloud harmonic analysis with a $0.03 container and bounded model request.')
    try:
        container=await runner.request('POST','/containers',{'name':'xr18-chord-fallback','memory_limit':'1g','network_policy':{'type':'disabled'},'expires_after':{'anchor':'last_active_at','minutes':20}})
        cid=container['id'];state['container_id']=cid;transport.save(state_path,state)
        row.update(status='completed',usage_estimate_usd=reserve,cost_basis='One 1GB container, published 20-minute rate; invoice reconciliation pending.')
        transport.save(transport.ROOT/'budget.json',budget)
        runner.job['results'].append({**row,'usage_priced_usd':reserve})
        config=folder/'options.json';transport.save(config,options)
        paths=[]
        for file in (wav,chord_measurement.WORKER,config):
            uploaded=await runner.request('POST',f'/containers/{cid}/files',file=file);paths.append(uploaded['path'])
        out='/mnt/data/chords.json'
        command='import runpy,sys; sys.argv='+repr([paths[1],paths[0],out,paths[2]])+'; runpy.run_path('+repr(paths[1])+',run_name="__main__")'
        payload={'model':'gpt-6-luna','input':'Use the python tool exactly once to execute this supplied fixed analysis program. Do not modify its code, install packages, infer chords yourself, or read network sources. If it errors, report the error without retry. Then link the output JSON file.\n'+command,
            'tools':[{'type':'code_interpreter','container':cid}],'tool_choice':'required','max_tool_calls':1,
            'max_output_tokens':1800,'reasoning':{'effort':'low'},'store':False,'include':['code_interpreter_call.outputs']}
        response=await runner.audio.native_request(runner,'cloud-chord-dsp-'+identity,'gpt-6-luna',token_reserve,'/responses',payload)
        state['response_id']=response['id'];transport.save(state_path,state)
        calls=[o for o in response.get('output',[]) if o.get('type')=='code_interpreter_call']
        if not calls or any(c.get('status')!='completed' for c in calls):raise ValueError('OpenAI did not complete the cloud chord program.')
        files=await runner.request('GET',f'/containers/{cid}/files?limit=100')
        matches=[f for f in files.get('data',[]) if f.get('path')==out]
        if len(matches)!=1:raise ValueError('OpenAI cloud chord program produced no result file; tool error is in the full log.')
        result=await runner.request('GET',f"/containers/{cid}/files/{matches[0]['id']}/content")
        transport.save(folder/'raw-result.json',result)
        validate(result,manifest,sha)
        result['provider']='OpenAI Code Interpreter running the section chord analyser'
        transport.save(result_path,result);state['status']='completed';transport.save(state_path,state)
        runner.save('OpenAI cloud chords: '+str(len(result['chord_segments']))+' estimated changes; harmonic-method agreement '+str(round(result['quality']['feature_agreement_fraction']*100))+'% (not calibrated accuracy).')
        return {'id':response['id'],'status':'succeeded','output':result}
    except Exception as error:
        state.update(status='failed_or_uncertain',error=str(error));transport.save(state_path,state)
        raise
    finally:
        transport.save(runner.folder/'music-chord-fallback.json',state)
