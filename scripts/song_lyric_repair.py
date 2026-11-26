"""Check disputed/repeated phrases against a short independent cloud transcript."""
import copy,hashlib,json,math
from collections import Counter
from pathlib import Path

def lexical(text):
    from studio.song_forced_quality import tokens
    return tokens(text)

def repeated(a,b):
    filler={'hey','yeah','oh','ah','ooh','whoa'}
    x=[w for w in lexical(a) if w not in filler];y=[w for w in lexical(b) if w not in filler]
    if not x or not y:return lexical(a)==lexical(b)
    return x==y or len(x)<len(y) and y[-len(x):]==x or len(y)<len(x) and x[-len(y):]==y

def occurrence_groups(rows,bad):
    groups=[]
    for row in rows:
        if not groups:groups.append([row]);continue
        previous=groups[-1][-1]
        a,b=previous.get('start_seconds'),row.get('start_seconds')
        nonlexical=all(w in {'hey','yeah','oh','ah','ooh','whoa'} for w in lexical(row['text']))
        near=all(type(t) in (int,float) for t in (a,b)) and abs(b-a)<1.5
        if repeated(previous['text'],row['text']) and (near or nonlexical):groups[-1].append(row)
        else:groups.append([row])
    return [g for g in groups if any(r['line_number'] in bad for r in g)]

async def repair_occurrences(runner,transport,reference,manifest,song,output):
    from studio.song_cue import CueClient,pair_decision
    rows=output['line_alignments'];bad=conflicts(output)
    if not bad:return output
    revised=copy.deepcopy(output);by={r['line_number']:r for r in revised['line_alignments']}
    omitted=[];evidence=[];duration=manifest['decoded_duration_seconds']
    async with CueClient(runner,reference,manifest,transport,transport.job_budget(runner)) as cue:
        for group in occurrence_groups(rows,bad):
            if runner.remaining()<12:break
            # Forced alignment cannot prove that repeated source occurrences
            # are duplicates. Preserve them all until independently resolved.
            if len(group)>1:continue
            # Prefer the fullest sourced phrase when two rows claim one occurrence.
            chosen=max(group,key=lambda r:len(lexical(r['text'])))
            row={**chosen,'start_seconds':None,'end_seconds':None}
            times=[r['start_seconds'] for r in group if type(r.get('start_seconds')) in (int,float)]
            if not times:continue
            t=min(times)
            nonlexical=all(w in {'hey','yeah','oh','ah','ooh','whoa'} for w in lexical(row['text']))
            after=next((r.get('start_seconds') for r in rows if r['line_number']>group[-1]['line_number'] and type(r.get('start_seconds')) in (int,float) and r['start_seconds']>t+1),duration)
            start=max(0,t-1.4);end=min(duration,after-.12,t+9)
            variants=[None]
            if nonlexical:variants=[' '.join(lexical(row['text'])[:2])]
            elif lexical(row['text']) and lexical(row['text'])[0] in {'hey','yeah'}:
                variants.append(row['text'].split(None,1)[1])
            if len(lexical(row['text']))>=6:variants.append(' '.join(lexical(row['text'])[:5]))
            decision=None
            for variant in variants:
                samples=[]
                try:
                    for shift in (0,-.4):
                        lo=max(0,start+shift)
                        q,res=await cue.align([row],lo,end,variant)
                        samples.append((q['lines'][0],res,(lo,end)))
                except ValueError as error:
                    runner.save('Lyric occurrence repair stopped: '+str(error));break
                candidate=pair_decision(row,samples[0][0],samples[1][0],samples[0][2],samples[1][2],variant is not None)
                evidence.append({'source_line_numbers':[r['line_number'] for r in group],'analysis_text':variant or row['text'],
                    'bounds':[s[2] for s in samples],'responses':[s[1] for s in samples],'decision':candidate})
                if candidate['accepted']:
                    decision=candidate
                    if variant is not None:
                        decision.update(end_seconds=None,ending_measured=False,scope='line onset')
                        decision['limitations'].append('Only the first reliable sung words are timed; omitted pickup syllables or repeated backing vocals are not individually timed.')
                    break
            if decision is None:continue
            # A merged hypothesis must yield a distinct onset before its next cue.
            if decision['start_seconds']>=after-.15:continue
            by[row['line_number']]=decision
            for other in group:
                if other['line_number']==row['line_number']:continue
                omitted.append({'line':copy.deepcopy(other),'merged_into_line_number':row['line_number'],
                    'reason':'Overlapping or ambiguous repeated source occurrences grouped as one cloud-aligned playback cue; original text retained here.'})
            runner.save('Repaired lyric '+str(row['line_number'])+' at '+f"{decision['start_seconds']:.2f}s"+
                ('; grouped '+str(len(group))+' overlapping/repeated source rows into one playback cue.' if len(group)>1 else '.'))
    removed={o['line']['line_number'] for o in omitted}
    revised['line_alignments']=[by[r['line_number']] for r in rows if r['line_number'] not in removed]
    revised['occurrence_groups']=omitted
    revised['id']=hashlib.sha256(json.dumps([manifest['audio_sha256'],revised['line_alignments']],sort_keys=True).encode()).hexdigest()
    for section in song['arrangement']['sections']:
        section['lyrics']=[r for r in section.get('lyrics',[]) if r.get('line_number') not in removed]
    song['reference_lyric_occurrence_groups']=omitted
    transport.save(runner.folder/'music-lyric-occurrence-repair.json',{'evidence':evidence,'groups':omitted,'output':revised,'new_requests':cue.calls})
    return revised

def conflicts(output):
    rows=output.get('line_alignments',[]);bad={r['line_number'] for r in rows if not r.get('accepted')}
    accepted=[r for r in rows if r.get('accepted')]
    for a,b in zip(accepted,accepted[1:]):
        if all(type(r.get('start_seconds')) in (int,float) for r in (a,b)) and b['start_seconds']<=a['start_seconds']+.15:
            bad.update([a['line_number'],b['line_number']])
    return bad

def reject_conflicts(output):
    bad=conflicts(output)
    if not bad:return output
    output=copy.deepcopy(output)
    for row in output['line_alignments']:
        if row['line_number'] in bad and row.get('accepted'):
            row.update(accepted=False,scope='source estimate',end_seconds=None,ending_measured=False)
            row.setdefault('reasons',[]).append('Consecutive lyric occurrences claim the same audio onset.')
    return output


async def inspect(runner,transport,reference,manifest,song,output):
    try:
        output=await repair_context(runner,transport,reference,manifest,output)
    except Exception as error:
        runner.save('Context lyric repair unavailable: '+str(error))
    try:
        output=await repair_occurrences(runner,transport,reference,manifest,song,output)
    except Exception as error:
        runner.save('Occurrence lyric repair unavailable: '+str(error))
    bad=conflicts(output)
    if not bad:return output
    output=reject_conflicts(output)
    if not getattr(runner,'key',None) or runner.remaining()<25:return output
    rows=output['line_alignments'];regions=[]
    for row in rows:
        t=row.get('start_seconds')
        if row['line_number'] not in bad or type(t) not in (int,float):continue
        if regions and 0 <= t-regions[-1][-1]<16:regions[-1].append(t)
        else:regions.append([t])
    folder=transport.ROOT/manifest['audio_sha256'][:24]/'lyric-independent-v1';folder.mkdir(exist_ok=True)
    evidence=[]
    windows=[]
    phrases=Counter(tuple(lexical(r['text'])) for r in rows)
    for i,row in enumerate(rows):
        if row['line_number'] not in bad or phrases[tuple(lexical(row['text']))] < 2:
            continue
        previous=next((r for r in reversed(rows[:i]) if r.get('accepted')),None)
        following=next((r for r in rows[i+1:] if r.get('accepted')),None)
        if not previous or not following:
            continue
        start=max(0,math.floor(previous['start_seconds'])-1)
        end=min(manifest['decoded_duration_seconds'],math.ceil(following['start_seconds'])+2)
        if 0 < end-start <= 42 and (start,end) not in windows:
            windows.append((start,end))
    for times in regions:
        start=max(0,math.floor(min(times))-6)
        end=min(manifest['decoded_duration_seconds'],math.ceil(max(times))+12,start+42)
        if not any(a <= min(times) and max(times) <= b for a,b in windows):
            windows.append((start,end))
    for start,end in windows[:3]:
        name=f'{start}-{end}';path=folder/(name+'.json')
        if path.exists():
            state=json.loads(path.read_text())
            if state.get('status')!='completed':continue
        else:
            state={'status':'submitted','start':start,'end':end,'audio_sha256':manifest['audio_sha256'],
                   'preprocessing':'90 Hz to 5 kHz vocal-band mix'}
            transport.save(path,state)
            runner.save(f'Checking disputed lyric occurrences in a {end-start:.0f}-second cloud transcript; accepted timings remain available.')
            runner.reference_audio=reference
            try:
                audio=await runner.audio.crop(runner,start,end-start,vocal_band=True)
                response=await runner.audio.native_request(runner,'lyric-independent-'+name,'whisper-1',math.ceil(end-start)/60*.006,
                    '/audio/transcriptions',file=audio,fields=[('model','whisper-1'),('response_format','verbose_json'),
                        ('timestamp_granularities[]','word'),('language','en'),('temperature','0')])
                state.update(status='completed',response=response)
            except Exception as error:state.update(status='failed_or_uncertain',error=str(error))
            transport.save(path,state)
        evidence.append(state)
    output=transcript_recovery(output,evidence)
    transport.save(runner.folder/'music-lyric-independent-repair.json',{'regions':evidence,'disputed_lines':sorted(bad)})
    return output


async def repair_context(runner,transport,reference,manifest,output):
    """Align disputed occurrences together before attempting individual repairs."""
    from studio.song_cue import CueClient,pair_decision,finite
    bad=conflicts(output)
    if not bad:return output
    revised=copy.deepcopy(output);rows=revised['line_alignments'];evidence=[]
    groups=[]
    for i,row in enumerate(rows):
        if row['line_number'] not in bad:continue
        lo=max(0,i-1);hi=min(len(rows),i+2)
        if groups and lo<=groups[-1][1]:groups[-1]=(groups[-1][0],hi)
        else:groups.append((lo,hi))
    async with CueClient(runner,reference,manifest,transport,transport.job_budget(runner)) as cue:
        for lo,hi in groups[:3]:
            if runner.remaining()<15:break
            group=rows[lo:hi];times=[r.get('start_seconds') for r in group if finite(r.get('start_seconds'))]
            if not times:continue
            start=max(0,min(times)-1.8)
            following=rows[hi].get('start_seconds') if hi<len(rows) else manifest['decoded_duration_seconds']
            end=min(manifest['decoded_duration_seconds'],max(times)+12,following-.15 if finite(following) else max(times)+12)
            if end-start<1 or end-start>40:continue
            hypotheses=[dict(r,start_seconds=None,end_seconds=None) for r in group]
            try:
                samples=[]
                for shift in (0,-.43):
                    bounds=(max(0,start+shift),end)
                    q,raw=await cue.align(hypotheses,*bounds);samples.append((q,raw,bounds))
                decisions=[pair_decision(r,a,b,samples[0][2],samples[1][2]) for r,a,b in zip(hypotheses,samples[0][0]['lines'],samples[1][0]['lines'])]
                # Do not use context that moves an accepted neighbouring control.
                controls_ok=all(not original.get('accepted') or (decision['accepted'] and abs(decision['start_seconds']-original['start_seconds'])<=.15) for original,decision in zip(group,decisions))
                evidence.append({'samples':samples,'decisions':decisions,'controls_passed':controls_ok})
                if controls_ok:
                    for original,decision in zip(group,decisions):
                        if original['line_number'] in bad and decision['accepted']:original.update(decision)
            except ValueError as error:
                runner.save('Context lyric repair stopped: '+str(error));break
    transport.save(runner.folder/'music-lyric-context-repair.json',{'evidence':evidence,'output':revised})
    return revised


def transcript_recovery(output,regions):
    """Use unique exact transcript phrases as independent onset estimates.

    Preserve source text and reject ambiguous repeats or order conflicts.
    Transcript disagreement never rewrites a lyric to fit the recognizer.
    """
    from studio.song_cue import finite
    revised=copy.deepcopy(output)
    rows=revised['line_alignments']
    occurrences=Counter(tuple(lexical(row['text'])) for row in rows)
    controls = [(index, row['start_seconds']) for index, row in enumerate(rows)
                if row.get('accepted') and finite(row.get('start_seconds'))]
    for index, row in enumerate(rows):
        if row.get('accepted'):continue
        phrase=lexical(row['text']);hits=[]
        if len(phrase)<3:continue
        repeated_phrase = occurrences[tuple(phrase)] > 1
        before = max((time for i,time in controls if i < index), default=None)
        after = min((time for i,time in controls if i > index), default=None)
        if repeated_phrase:
            if before is None or after is None or before >= after:
                continue
            left = max(i for i,_ in controls if i < index)
            right = min(i for i,_ in controls if i > index)
            if sum(lexical(other['text']) == phrase for other in rows[left+1:right]) != 1:
                continue
        for region in regions:
            if region.get('status')!='completed':continue
            if repeated_phrase and (region['start'] > before or region['end'] < after):
                continue
            words=region.get('response',{}).get('words',[])
            stream=[];owners=[]
            for i,word in enumerate(words):
                parts=lexical(word.get('word',word.get('text','')))
                stream.extend(parts);owners.extend([i]*len(parts))
            for j in range(len(stream)-len(phrase)+1):
                if stream[j:j+len(phrase)]!=phrase:continue
                selected=words[owners[j]:owners[j+len(phrase)-1]+1]
                if any(not finite(w.get('start')) or not finite(w.get('end')) or not 0<=w['start']<w['end']<=region['end']-region['start'] for w in selected):continue
                if any(b['start']<a['end']-.02 or b['start']-a['end']>2 for a,b in zip(selected,selected[1:])):continue
                hits.append(region['start']+selected[0]['start'])
        hits=sorted({t for t in hits if (before is None or t > before+.15) and
                                       (after is None or t < after-.15)})
        if len(hits)!=1:continue
        row.update(accepted=True,start_seconds=hits[0],end_seconds=None,ending_measured=False,
                   scope='line onset',word_timings_verified=False,reasons=[],
                   timing_basis=('bracketed repeated transcript phrase' if repeated_phrase else 'unique exact independent transcript phrase'),
                   limitations=['Independent transcript onset estimate; ending remains unmeasured.'])
    return revised
