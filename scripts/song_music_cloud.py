"""One bounded hosted transcription; never infer missing words or claim calibration."""
import asyncio
import difflib
import hashlib
import math
import re
import time

import aiohttp
from studio.music_provider import client,request
from studio.storage import atomic_json


def align(song,output,duration):
    norm=lambda s:re.findall(r"\w+(?:'\w+)?",s.lower().replace('’',"'"))
    rows=[r for s in song['arrangement']['sections'] for r in s.get('lyrics',[])]
    words=[w for w in output.get('words') or [] if w.get('type')=='word']
    valid=lambda w:all(type(w.get(k)) in (int,float) and math.isfinite(w[k]) for k in ('start','end')) and 0<=w['start']<w['end']<=duration
    # Invalid timestamps stay in the transcript, so deleting them cannot make an incomplete match pass.
    wanted=[]; positions=[]
    for row in rows:
        start=len(wanted);wanted.extend(norm(row.get('text') or ''));positions.append(list(range(start,len(wanted))))
    heard=[];owners=[]
    for i,w in enumerate(words):
        parts=norm(w.get('text',''));heard.extend(parts);owners.extend([i]*len(parts))
    mapping={}
    for block in difflib.SequenceMatcher(None,wanted,heard,autojunk=False).get_matching_blocks():
        for i in range(block.size):mapping[block.a+i]=block.b+i
    report=[];previous=-1
    for row,indices in zip(rows,positions):
        matched=[mapping[i] for i in indices if i in mapping]
        complete=bool(indices) and len(matched)==len(indices) and matched==list(range(matched[0],matched[0]+len(matched)))
        selected=[words[owners[i]] for i in matched] if complete else []
        accepted=bool(selected) and all(valid(w) for w in selected)
        begin=selected[0]['start'] if accepted else None
        end=selected[-1]['end'] if accepted else None
        accepted=accepted and begin>=previous and end>begin and all(b['start']>=a['start'] for a,b in zip(selected,selected[1:]))
        source=row.get('start_seconds')
        delta=abs(begin-source) if begin is not None and type(source) in (int,float) else None
        # A large disagreement needs review. Source times are never silently replaced by another chorus.
        accepted=accepted and (delta is None or delta<=3)
        if accepted:
            row.update(start_seconds=begin,end_seconds=end,start_bar=None,start_beat=None)
            previous=end
        report.append({'line_number':row.get('line_number'),'status':'audio_estimate' if accepted else 'needs_review',
            'candidate_start_seconds':begin,'candidate_end_seconds':end,'source_delta_seconds':delta})
    source_rows=[r for s in song.get('source_map',{}).get('sections',[]) for r in s.get('lyrics',[])]
    if len(source_rows)==len(rows):
        for source,row,result in zip(source_rows,rows,report):
            if result['status']=='audio_estimate' and source.get('line_number')==row.get('line_number'):
                for key in ('start_seconds','end_seconds','start_bar','start_beat'):source[key]=row.get(key)
    return report


async def analyse(runner,reference,manifest,song):
    duration=manifest['decoded_duration_seconds']
    if not 0<duration<=600 or not 0<reference.stat().st_size<=25*1024*1024:
        raise ValueError('Fast audio checking supports recordings up to ten minutes and 25 MB.')
    if runner.remaining()<20:raise ValueError('Too little time remains for an audio check; sourced research is preserved.')
    stage='music-lyrics'
    if any(r.get('stage')==stage for r in runner.job['results']):
        raise ValueError('This audio check was already submitted. Its saved result must be reviewed before another charge.')
    expected=math.ceil(duration/60)*.003667
    reserve=expected*1.2+.01
    budget=runner.job['budget']
    if sum(r.get('cost_guard_usd',0) for r in runner.job['results'])+budget.get('compute_reserve_usd',0)+reserve>budget['limit_usd']:
        raise ValueError('The remaining budget cannot cover the audio check.')
    row={'stage':stage,'provider':'replicate','model':'elevenlabs/scribe-v2','status':'uploading',
        'budget_id':budget['id'],'cost_guard_usd':reserve,'reserved_usd':reserve,
        'audio_sha256':hashlib.sha256(reference.read_bytes()).hexdigest()}
    runner.job['results'].append(row)
    runner.save('Uploading the album audio for one cloud lyric timing check.')
    started=time.monotonic()
    try:
        async with client(min(45,runner.remaining())) as session:
            form=aiohttp.FormData();form.add_field('content',reference.read_bytes(),filename='reference.webm',content_type='audio/webm')
            uploaded=await request(session,'POST','/files',form=form)
            atomic_json(runner.folder/'music-upload.json',uploaded)
            payload={'input':{'audio':uploaded['urls']['get'],'timestamps_granularity':'word',
                'tag_audio_events':False,'no_verbatim':False,'diarize':False,'temperature':0,'seed':42}}
            atomic_json(runner.folder/'music-request.json',payload)
            row['status']='submitting';runner.save('Cloud model is locating sung words in the recording.')
            deadline=max(5,min(100,int(runner.remaining())-5))
            result=await request(session,'POST','/models/elevenlabs/scribe-v2/predictions',payload=payload,deadline=deadline)
            atomic_json(runner.folder/'music-lyrics.json',result)
            row['prediction_id']=result['id'];runner.save()
            while result['status'] in ('starting','processing'):
                if runner.remaining()<5:raise TimeoutError()
                await asyncio.sleep(2)
                result=await request(session,'GET','/predictions/'+row['prediction_id'])
                atomic_json(runner.folder/'music-lyrics.json',result)
            row['status']=result['status']
            count=(result.get('metrics') or {}).get('generic_output_count')
            if type(count) in (int,float) and 0<=count<=math.ceil(duration/60)+1:
                row['usage_priced_usd']=count*.003667;row['cost_guard_usd']=row['usage_priced_usd']
            row['cost_basis']='Published per-minute rate applied to provider usage; invoice not reconciled.'
            if result['status']!='succeeded':raise ValueError('Cloud lyric check '+result['status']+'; sourced information is preserved.')
            runner.save('Checking complete lyric matches, timestamp order and recording coverage.')
            return align(song,result.get('output') or {},duration)
    except (Exception,asyncio.CancelledError):
        # Cancel-After bounds paid work even if the Pi loses its connection. Never replay the POST.
        if row.get('status') not in ('succeeded','failed','canceled','aborted'):row['status']='unconfirmed'
        raise
    finally:
        row['seconds']=round(time.monotonic()-started,3);runner.save()
