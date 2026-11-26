"""Convert measured cloud events to the editor's bar-based playback contract.

No signal processing or model runs here. Source text is immutable; audio-derived
estimates and retained source timings remain distinguishable in the audit.
"""
import bisect
import copy
import difflib
import math
import re
import statistics
from collections import Counter


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def grid_from(structure, duration, meter):
    if meter != '4/4':
        raise ValueError('This measured-grid adapter currently requires sourced 4/4 meter.')
    grid = structure.get('downbeats', [])
    if len(grid) < 8 or any(not finite(t) or not 0 <= t < duration for t in grid):
        raise ValueError('Cloud downbeat grid is missing or invalid.')
    intervals = [b-a for a,b in zip(grid,grid[1:])]
    if min(intervals) <= 0: raise ValueError('Cloud downbeats are not strictly ordered.')
    period = statistics.median(intervals)
    def labelled_bar(a,b):
        observations=[(t,p) for t,p in zip(structure.get('beats',[]),structure.get('beat_positions',[]))
                      if finite(t) and a-.01<=t<b-.01]
        if [p for _,p in observations]!=[1,2,3,4] or abs(observations[0][0]-a)>.02:return False
        steps=[y-x for x,y in zip([t for t,_ in observations],[t for t,_ in observations][1:]+[b])]
        return min(steps)>0 and max(steps)/min(steps)<=1.6 and 30<=240/(b-a)<=300
    recovered=[]
    beats=structure.get('beats',[])
    # Recover isolated missing downbeats only when the beat observations support
    # every expected beat. Never turn arbitrary tempo changes into extra bars.
    expanded=[grid[0]]
    for a,b in zip(grid,grid[1:]):
        count=round((b-a)/period)
        if not labelled_bar(a,b) and 2<=count<=4 and abs((b-a)/count-period)<=.08*period:
            step=(b-a)/(4*count)
            expected=[a+step*i for i in range(1,4*count)]
            if all(any(finite(t) and abs(t-x)<=min(.08,step*.2) for t in beats) for x in expected):
                for i in range(1,count):
                    t=a+(b-a)*i/count;expanded.append(t);recovered.append(t)
        expanded.append(b)
    grid=expanded
    intervals=[b-a for a,b in zip(grid,grid[1:])]
    if not 30 <= 240/period <= 300 or any(not .65*period <= b-a <= 1.5*period and not labelled_bar(a,b) for a,b in zip(grid,grid[1:])):
        raise ValueError('Cloud downbeat grid has a tempo jump or missing bars needing review.')
    grid = list(grid)
    measured = sum(.65*period<=b-a<=1.5*period or labelled_bar(a,b) for a,b in zip(structure['downbeats'],structure['downbeats'][1:]))
    head_end=grid[0];head_bars=0
    if head_end>1.5*period:
        # A detector can miss the instrumental opening. Preserve every observed
        # boundary and its phase; reconstruct navigation only, not measurements.
        prefix=[head_end-period*i for i in range(math.floor(head_end/period),0,-1)]
        if prefix and prefix[0]<.65*period:prefix=prefix[1:]
        prefix=[0.0]+prefix
        head_bars=len(prefix)
        grid=prefix+grid
    tail = duration-grid[-1]
    # A held ending is not a measured sequence of bars. Extrapolate navigation
    # only, label it explicitly and retain the exact last measured boundary.
    tail_bars = max(1, round(tail/statistics.median(intervals[-4:])))
    tail_start=grid[-1]
    grid.extend(tail_start + tail*i/tail_bars for i in range(1,tail_bars+1))
    return grid, {'measured_bar_intervals':measured, 'estimated_tail_bars':tail_bars,
                  'recovered_downbeats_seconds':recovered,'recovered_downbeats_are_estimates':bool(recovered),
                  'estimated_head_bars':head_bars,'estimated_head_end_seconds':head_end,
                  'estimated_tail_start_seconds':tail_start, 'bpm':round(240/period,3)}


def bar_position(grid, seconds):
    if not finite(seconds) or seconds < grid[0]-.08 or seconds > grid[-1]+.001:
        return None
    seconds=max(grid[0],min(seconds,grid[-1]))
    i=min(len(grid)-2,max(0,bisect.bisect_right(grid,seconds)-1))
    return i+(seconds-grid[i])/(grid[i+1]-grid[i])


def norm(text):
    text=re.sub(r'(?<=\w)[\-‐‑](?=\w)','',text.lower().replace('’',"'"))
    return re.findall(r"\w+(?:'\w+)?",text)


def source_clock(rows,words,tokens,owners):
    """Estimate source-recording speed drift from unique, exact audio phrases.

    A robust fit rejects mistaken chorus anchors. This calibrates a source
    clock to model observations, not absolute acoustic timing accuracy.
    """
    counts=Counter(tuple(norm(r.get('text') or '')) for r in rows)
    pairs=[]
    for row in rows:
        phrase=norm(row.get('text') or '');source=row.get('source_original_start_seconds',row.get('start_seconds'))
        if len(phrase)<4 or counts[tuple(phrase)]!=1 or not finite(source):continue
        hits=[]
        for j in range(len(tokens)-len(phrase)+1):
            if tokens[j:j+len(phrase)]!=phrase:continue
            selected=[words[k] for k in sorted(set(owners[j:j+len(phrase)]))]
            if any(not finite(w.get('start')) or not finite(w.get('end')) or w['end']<=w['start'] for w in selected):continue
            if any(b['start']-a['end']>2 or b['start']<a['start'] for a,b in zip(selected,selected[1:])):continue
            hits.append(selected[0]['start'])
        if len(hits)==1:pairs.append((source,hits[0]))
    pairs.sort()
    slopes=[(b[1]-a[1])/(b[0]-a[0]) for i,a in enumerate(pairs) for b in pairs[i+1:] if b[0]-a[0]>30]
    if len(pairs)<8 or not slopes or pairs[-1][0]-pairs[0][0]<60:return None
    scale=statistics.median(slopes);offset=statistics.median(y-scale*x for x,y in pairs)
    errors=[abs(y-scale*x-offset) for x,y in pairs]
    inliers=[error for error in errors if error<=1]
    if not .9<scale<1.1 or len(inliers)<max(8,.8*len(pairs)) or (abs(scale-1)<.003 and abs(offset)<1):return None
    return {'scale':scale,'offset_seconds':offset,'anchor_count':len(pairs),'inlier_count':len(inliers),
            'median_inlier_residual_seconds':statistics.median(inliers),'independently_calibrated':False}


def lyric_rows(song):
    return [row for section in song['arrangement']['sections'] for row in section.get('lyrics',[])] + song.get('unplaced_lyrics',[])


def align_rows(song, output, duration):
    """Accept each phrase from one provider; never splice word streams."""
    if 'line_alignments' in output:
        observations={r['line_number']:r for r in output['line_alignments']}
        report=[]
        batches = [section.get('lyrics', []) for section in song['arrangement']['sections']]
        for rows in [*batches, song.get('unplaced_lyrics', [])]:
            for row in rows:
                source=row.get('start_seconds');evidence=observations.get(row.get('line_number'),{})
                start=evidence.get('start_seconds');end=evidence.get('end_seconds')
                accepted=(evidence.get('accepted') is True and evidence.get('text')==row['text'] and
                    finite(start) and 0<=start<duration and (end is None or finite(end) and start<end<=duration+.03))
                if accepted:row.update(start_seconds=start,end_seconds=end,start_bar=None,start_beat=None)
                report.append({'line_number':row.get('line_number'),'source_start_seconds':source,
                    'start_seconds':row.get('start_seconds'),'end_seconds':row.get('end_seconds'),
                    'status':'audio_estimate' if accepted else 'source_estimate' if finite(source) else 'unresolved',
                    'timing_provider':output.get('provider'),
                    'scope':evidence.get('scope'),'word_timings_verified':False,'alignment_evidence':evidence,
                    'source_delta_seconds':round(start-source,3) if accepted and finite(source) else None})
        return report
    original=copy.deepcopy(song)
    report=_align_rows(song,output,duration)
    rows=[r for s in song['arrangement']['sections'] for r in s.get('lyrics',[])]
    for alternative in output.get('alternatives',[]):
        candidate=copy.deepcopy(original)
        checked=_align_rows(candidate,alternative,duration)
        other=[r for s in candidate['arrangement']['sections'] for r in s.get('lyrics',[])]
        for i,(current,new) in enumerate(zip(report,checked)):
            if current['status']!='audio_estimate' and new['status']=='audio_estimate':
                rows[i].clear();rows[i].update(other[i])
                report[i]={**new,'timing_provider':alternative.get('provider','alternative cloud transcript')}
    return report


def _align_rows(song, output, duration):
    """Local phrase search prevents an omitted repeat shifting every later line."""
    words=[w for w in output.get('words',[]) if w.get('type')=='word']
    tokens=[];owners=[]
    for i,w in enumerate(words):
        for token in norm(w.get('text','')): tokens.append(token);owners.append(i)
    all_rows=[r for s in song['arrangement']['sections'] for r in s.get('lyrics',[])]
    clock=source_clock(all_rows,words,tokens,owners)
    valid=lambda w: all(finite(w.get(k)) for k in ('start','end')) and 0<=w['start']<w['end']<=duration
    report=[];snapshots=[];claims=[]
    for section in song['arrangement']['sections']:
        for row in section.get('lyrics',[]):
            original=row.get('source_original_start_seconds',row.get('start_seconds'))
            source=original*clock['scale']+clock['offset_seconds'] if clock and finite(original) else row.get('start_seconds')
            if clock and finite(original):
                row['source_original_start_seconds']=original
                row['start_seconds']=source
            wanted=norm(row.get('text') or '')
            candidates=[]
            if finite(source) and wanted:
                for i,token in enumerate(tokens):
                    first=words[owners[i]]
                    if token!=wanted[0] or not valid(first) or abs(first['start']-source)>3: continue
                    for length in range(max(1,len(wanted)-1),len(wanted)+2):
                        got=tokens[i:i+length]
                        selected=[words[j] for j in sorted(set(owners[i:i+length]))]
                        if not selected or not all(valid(w) for w in selected):continue
                        if any(b['start']<a['start'] or b['start']-a['end']>2 for a,b in zip(selected,selected[1:])):continue
                        ratio=difflib.SequenceMatcher(None,wanted,got,autojunk=False).ratio()
                        # Exact short phrases, or one internal variation with an
                        # exact onset word. Source agreement is an additional gate.
                        if ratio<.85 or (len(wanted)<=2 and got!=wanted):continue
                        candidates.append((ratio,-abs(first['start']-source),selected))
            best=max(candidates,key=lambda x:x[:2]) if candidates else None
            snapshots.append(copy.deepcopy(row))
            claims.append({id(w) for w in best[2]} if best else set())
            if best:
                selected=best[2]
                row.update(start_seconds=selected[0]['start'],end_seconds=selected[-1]['end'],
                           start_bar=None,start_beat=None)
            report.append({'line_number':row.get('line_number'),'source_start_seconds':source,
                'start_seconds':row.get('start_seconds'),'end_seconds':row.get('end_seconds'),
                'status':'audio_estimate' if best else 'source_estimate',
                'phrase_similarity':best[0] if best else None,
                'source_delta_seconds':round(row['start_seconds']-source,3) if best else None})
            if clock:report[-1].update(source_original_start_seconds=original,source_clock=clock)
    # A partial phrase and its later full repetition must not both claim the
    # same observed words. Prefer the closest source occurrence on equal fit.
    occupied=set()
    order=sorted(range(len(report)),key=lambda i:(report[i]['phrase_similarity'] or 0,
        -abs(report[i]['source_delta_seconds'] or 0),len(claims[i])),reverse=True)
    for i in order:
        if not claims[i]:continue
        if claims[i]&occupied:
            all_rows[i].clear();all_rows[i].update(snapshots[i])
            report[i].update(status='source_estimate',start_seconds=all_rows[i].get('start_seconds'),
                end_seconds=all_rows[i].get('end_seconds'),phrase_similarity=None,source_delta_seconds=None,
                rejection_reason='Cloud words are already assigned to a better matching lyric occurrence.')
        else:occupied.update(claims[i])
    return report


def chord_symbol(label):
    if label in ('N','X'):return None
    if re.fullmatch(r'[A-G][#b]?5',label):return label
    match=re.fullmatch(r'([A-G](?:#|b)?):(maj|min|dim|aug|sus2|sus4|7|maj7|min7)(?:/(b?\d+))?',label)
    if not match:raise ValueError('Unsupported measured chord label: '+str(label))
    root,kind,inversion=match.groups()
    symbol=root+{'maj':'','min':'m','dim':'dim','aug':'aug','sus2':'sus2','sus4':'sus4',
                 '7':'7','maj7':'maj7','min7':'m7'}[kind]
    if inversion:
        semitones={'1':0,'b2':1,'2':2,'b3':3,'3':4,'4':5,'b5':6,'5':7,'b6':8,'6':9,'b7':10,'7':11}
        pcs={'C':0,'C#':1,'Db':1,'D':2,'D#':3,'Eb':3,'E':4,'F':5,'F#':6,'Gb':6,'G':7,'G#':8,'Ab':8,'A':9,'A#':10,'Bb':10,'B':11}
        if inversion not in semitones:raise ValueError('Unsupported chord inversion.')
        notes=['C','Db','D','Eb','E','F','Gb','G','Ab','A','Bb','B'] if 'b' in root else ['C','C#','D','D#','E','F','F#','G','G#','A','A#','B']
        symbol+='/'+notes[(pcs[root]+semitones[inversion])%12]
    return symbol


def restore_detected_repeats(song,output,duration):
    """Restore omitted occurrences only when an existing sourced phrase is heard."""
    if 'line_alignments' in output:return 0
    align_rows(song,output,duration)
    sections=song['arrangement']['sections']
    existing=[r for s in sections for r in s.get('lyrics',[]) if r.get('text')]
    templates={tuple(norm(r['text'])):r for r in existing}
    words=[w for w in output.get('words',[]) if w.get('type')=='word']
    tokens=[];owners=[]
    for i,w in enumerate(words):
        for token in norm(w.get('text','')):tokens.append(token);owners.append(i)
    spans=[(min(r['start_seconds'] for r in s['lyrics'] if finite(r.get('start_seconds'))),s)
           for s in sections if any(finite(r.get('start_seconds')) for r in s.get('lyrics',[]))]
    added=0
    for phrase,template in templates.items():
        if len(phrase)<2:continue
        for i in range(len(tokens)-len(phrase)+1):
            if tuple(tokens[i:i+len(phrase)])!=phrase:continue
            selected=[words[j] for j in sorted(set(owners[i:i+len(phrase)]))]
            if any(not finite(w.get('start')) or not finite(w.get('end')) or not 0<=w['start']<w['end']<=duration for w in selected):continue
            if any(b['start']<a['start'] or b['start']-a['end']>2 for a,b in zip(selected,selected[1:])):continue
            start=selected[0]['start'];end=selected[-1]['end']
            if end-start>12:continue
            if any(norm(r['text'])==list(phrase) and finite(r.get('start_seconds')) and abs(r['start_seconds']-start)<3 for r in existing):continue
            # A short template may be contained within another complete line.
            # Do not turn that fragment into a duplicate lyric occurrence.
            if any(finite(r.get('start_seconds')) and finite(r.get('end_seconds')) and
                   r['start_seconds']-.15<=start<r['end_seconds']+.15 for r in existing):continue
            candidates=[s for t,s in spans if t<=start]
            if not candidates:continue
            row=copy.deepcopy(template);row.update(start_seconds=start,end_seconds=end,start_bar=None,start_beat=None,
                cue_bar=None,source_original_start_seconds=None,timing_origin='repeated sourced phrase detected in cloud audio')
            candidates[-1]['lyrics'].append(row);existing.append(row);added+=1
    number=0
    for s in sections:
        s['lyrics'].sort(key=lambda r:r.get('start_seconds') if finite(r.get('start_seconds')) else float('inf'))
        for row in s['lyrics']:number+=1;row['line_number']=number
    return added


def review_evidence(song, structure, grid):
    return {'song':{k:song.get(k) for k in ('title','artist','recording','bpm','meter')},
        'bar_boundaries':[{'index':i,'seconds':t} for i,t in enumerate(grid)],
        'recording_end_seconds':grid[-1] if grid else None,
        'detected_segments':structure['segments'],
        'source_sections':[{'id':s['id'],'name':s['name'],'source_bars':s.get('bars'),
            'start_seconds':s.get('start_seconds'),'end_seconds':s.get('end_seconds'),
            'lyric_onsets':[r.get('start_seconds') for r in s.get('lyrics',[])],
            'lyric_endings':[r.get('end_seconds') for r in s.get('lyrics',[])],
            'chords':[{k:c.get(k) for k in ('chord','bar','beat','start_seconds','end_seconds','duration_beats','timing_basis')}
                       for c in s.get('chords',[])]} for s in song['arrangement']['sections']]}


def beat_anchors(structure, grid):
    beats = structure.get('beats',[])
    labels = structure.get('beat_positions',[])
    if (not isinstance(beats,list) or not isinstance(labels,list) or len(beats) != len(labels)
            or any(not finite(t) for t in beats) or any(b<=a for a,b in zip(beats,beats[1:]))):
        return []
    downbeats = set(structure['downbeats'])
    result = []
    for start,end in zip(grid,grid[1:]):
        first = bisect.bisect_left(beats,start-.02)
        limit = bisect.bisect_left(beats,end-.02)
        times = [start,*beats[first+1:limit]]
        valid = (start in downbeats and end in downbeats and labels[first:limit] == [1,2,3,4]
                 and abs(beats[first]-start) <= .02 and all(a < b for a,b in zip(times,[*times[1:],end])))
        result.append(times if valid else None)
    return result if any(result) else []


def recording_clock(evidence, sections):
    """Build the exact reference beat clock only when the section geometry still fits."""
    if not isinstance(evidence, dict) or not sections:
        return []
    boundaries, rows = evidence.get('boundaries'), evidence.get('bars')
    if not isinstance(boundaries, list) or not isinstance(rows, list) or not 0 < len(rows) <= 5000:
        return []
    if len(boundaries) != len(rows)+1 or not all(finite(t) for t in boundaries) or any(
            end <= start for start,end in zip(boundaries,boundaries[1:])):
        return []
    cursor = 0
    for section in sections:
        count = section.get('bars')
        if type(count) is not int or count < 1 or cursor+count > len(rows) or (
                section.get('start_bar') != cursor+1 or section.get('start_seconds') != boundaries[cursor]
                or section.get('end_seconds') != boundaries[cursor+count]):
            return []
        cursor += count
    if cursor != len(rows):
        return []
    times = []
    for start,end,row in zip(boundaries,boundaries[1:],rows):
        if isinstance(row,list) and len(row)==4 and row[0]==start and all(finite(t) for t in row) and all(
                a < b for a,b in zip(row,[*row[1:],end])):
            times.extend(row)
        else:
            times.extend(start+(end-start)*i/4 for i in range(4))
    return times+[boundaries[-1]]


def infer_plan(song, structure, lyrics, manifest):
    """Join sourced form to measured downbeats, preserving evidence limitations."""
    source=copy.deepcopy(song)
    align_rows(source,lyrics,manifest['decoded_duration_seconds'])
    grid,_=grid_from(structure,manifest['decoded_duration_seconds'],source['meter'])
    nearest=lambda t:min(range(len(grid)),key=lambda i:abs(grid[i]-t))
    sections=source['arrangement']['sections']
    if sections and all(type(s.get('bars')) is int and s['bars']>0 for s in sections):
        entries=[];start=0;consistent=True
        for s in sections:
            if start>=len(grid)-1:consistent=False;break
            vocal=[r['start_seconds'] for r in s.get('lyrics',[]) if finite(r.get('start_seconds'))]
            if vocal and not re.search('outro|fade',s['name'],re.I):
                if not grid[max(0,start-1)]<=min(vocal)<grid[min(len(grid)-1,start+2)]:consistent=False;break
            entries.append({'id':s['id'],'start_index':start,'reason':'Published section bar count mapped to cloud downbeats; vocal onset corroborates the boundary.'})
            start+=s['bars']
        if consistent:
            return {'sections':entries,'limitations':['Published section bar counts are retained where the measured vocal onsets agree. The last section extends to the full recording duration; fade navigation bars remain estimated.']}
    entries=[];last=-1;prior=None
    for index,s in enumerate(source['arrangement']['sections']):
        vocal=[r for r in s.get('lyrics',[]) if finite(r.get('start_seconds'))]
        if index==0:
            start=0;reason='First measured downbeat.'
        elif vocal:
            t=min(r['start_seconds'] for r in vocal)
            start=nearest(t);reason='Nearest measured downbeat to the sourced section first vocal onset; pickup may precede it.'
        else:
            previous_rows=prior.get('lyrics',[]) if prior else []
            ending=max((r['end_seconds'] for r in previous_rows if finite(r.get('end_seconds'))),default=None)
            last_onset=max((r['start_seconds'] for r in previous_rows if finite(r.get('start_seconds'))),default=grid[last])
            next_vocal=min((r['start_seconds'] for later in source['arrangement']['sections'][index+1:] for r in later.get('lyrics',[]) if finite(r.get('start_seconds'))),default=grid[-1])
            candidates=[g['start'] for g in structure['segments'] if last_onset<g['start']<next_vocal and
                        re.search(r'inst|solo|outro',g['label'])]
            if candidates:
                t=min(candidates);reason='Cloud instrumental boundary after the preceding sourced vocal onset and before the next vocal section.'
            elif ending is not None:
                # Adjacent instrumental boundary can lie just before the last
                # syllable ends. Prefer a model boundary within one measured bar.
                near=[t for t in candidates if abs(t-ending)<=grid[1]-grid[0]]
                t=min(near,key=lambda t:abs(t-ending)) if near else ending
                reason='Measured downbeat at the preceding vocal ending, corroborated by instrumental segmentation where available.'
            else:raise ValueError('No supported instrumental boundary for '+s['name'])
            start=nearest(t)
        if start<=last or start>=len(grid)-1:raise ValueError('Ambiguous section boundary for '+s['name'])
        entries.append({'id':s['id'],'start_index':start,'reason':reason})
        last=start;prior=s
    return {'sections':entries,'limitations':['Section labels follow the published form. Boundaries are estimates anchored to measured downbeats and vocal onsets; they have not been checked against a complete bar-counted score.']}


def apply_plan(original, structure, chords, lyrics, manifest, plan):
    song=copy.deepcopy(original)
    duration=manifest['decoded_duration_seconds']
    grid,grid_report=grid_from(structure,duration,song['meter'])
    sections=song['arrangement']['sections']
    entries=plan.get('sections',[])
    if [e.get('id') for e in entries]!=[s['id'] for s in sections]:
        raise ValueError('Structure review omitted or reordered sourced sections.')
    boundaries=[e.get('start_index') for e in entries]+[len(grid)-1]
    if any(type(i) is not int for i in boundaries) or boundaries[0]!=0 or any(b<=a for a,b in zip(boundaries,boundaries[1:])):
        raise ValueError('Reviewed section bar ranges overlap, are empty or leave an invalid origin.')
    if boundaries[-2]>=len(grid)-1:raise ValueError('Section starts beyond the measured recording.')
    lyric_report=align_rows(song,lyrics,duration)
    original_chords=copy.deepcopy([s.get('chords',[]) for s in sections])
    for section,start,end,entry in zip(sections,boundaries,boundaries[1:],entries):
        section.update(bars=end-start,bar_count=end-start,start_bar=start+1,end_bar=end,
            start_seconds=grid[start],end_seconds=grid[end],meter='4/4',
            bpm=round((end-start)*240/(grid[end]-grid[start]),6),chords=[])
        section['bar_count_basis']='cloud downbeat grid with labelled estimated opening/ending bars; estimated section boundaries'
        section['boundary_notes']=entry.get('reason','')
        placed = []
        for row in section['lyrics']:
            pos=bar_position(grid,row.get('start_seconds'))
            if pos is None or not 0<=pos<end:
                song.setdefault('unplaced_lyrics', []).append(row)
                continue
            row.update(start_bar=math.floor(pos)+1,start_beat=1+(pos%1)*4,cue_bar=None)
            placed.append(row)
        section['lyrics'] = placed
    previous=0
    for event in chords.get('chord_segments',[]):
        begin,finish=event.get('start_time'),event.get('end_time')
        if not finite(begin) or not finite(finish) or not 0<=begin<finish<=duration+.1 or begin<previous:
            raise ValueError('Cloud chord timestamps are invalid or unordered.')
        previous=finish
        if event.get('supported') is False:continue
        symbol=chord_symbol(event['chord'])
        if symbol is None:continue
        begin=max(grid[0],begin);finish=min(duration,finish)
        if finish<=begin:continue
        # Split a sustained chord at section boundaries; never let it disappear
        # just because the next section contains no new harmonic attack.
        for s,start,end in zip(sections,boundaries,boundaries[1:]):
            a=max(begin,grid[start]);b=min(finish,grid[end])
            if b<=a:continue
            p=bar_position(grid,a);q=bar_position(grid,b)
            local=p-start
            s['chords'].append({'chord':symbol,'bar':math.floor(local)+1,'beat':1+(local%1)*4,
                'start_seconds':a,'end_seconds':b,'duration_beats':(q-p)*4,'timing_basis':'estimated',
                'source_url':'https://replicate.com/triadmusic/chord-detection-cnn-lstm'})
    song.update(duration_seconds=duration,bpm=grid_report['bpm'],first_downbeat_seconds=grid[0])
    notes=[f"Cloud bar grid: {grid_report['measured_bar_intervals']} measured bar intervals; "
           f"{grid_report['estimated_tail_bars']} navigation bars extrapolated over the ending after {grid_report['estimated_tail_start_seconds']:.2f}s.",
           'Reference playback uses the recording beat grid. Practice tempo overrides use the section mean.',
           'Cloud chord labels and timings are estimates. Published chord evidence is retained in the audit; inversions have not been independently verified.',
           f"{sum(r['status']=='audio_estimate' for r in lyric_report)}/{len(lyric_report)} lyric lines have accepted audio onset estimates."]
    if grid_report['estimated_head_bars']:
        notes.insert(1,f"Opening: {grid_report['estimated_head_bars']} navigation bars reconstructed before the first measured downbeat at {grid_report['estimated_head_end_seconds']:.2f}s. Opening bar counts and pickup timing are estimates.")
    source_clock_fit=next((r['source_clock'] for r in lyric_report if r.get('source_clock')),None)
    if source_clock_fit:
        notes.append(f"Source lyric clock corrected to this recording with scale {source_clock_fit['scale']:.6f} and offset {source_clock_fit['offset_seconds']:.3f}s, "
            f"using {source_clock_fit['inlier_count']}/{source_clock_fit['anchor_count']} exact-phrase anchors. Median fit residual {source_clock_fit['median_inlier_residual_seconds']:.3f}s; this is not an independent accuracy measurement.")
    song['verification_notes']=notes+list(plan.get('limitations',[]))
    quality={'status':'estimated','all_timings_verified':False,'calibrated':False,
             'source_manifest':manifest,'grid':grid_report,'lyrics':lyric_report,
             'source_chords':original_chords,'issues':notes+list(plan.get('limitations',[])),
             'section_plan':plan,'cloud_chord_events':len(chords.get('chord_segments',[]))}
    anchors = beat_anchors(structure,grid)
    quality['beat_anchors']={'version':2,'boundaries':grid,'bars':anchors or [None]*(len(grid)-1)}
    quality['source_clock']=source_clock_fit
    song['audio_quality']=quality
    return song,quality


def form_from_cloud(song,structure,lyrics,manifest):
    """Fallback form from hosted segmentation; never claim published labels."""
    from uuid import NAMESPACE_URL, uuid5
    align_rows(song,lyrics,manifest['decoded_duration_seconds'])
    rows=[r for s in song['arrangement']['sections'] for r in s.get('lyrics',[])]+song.get('unplaced_lyrics',[])
    grid,_=grid_from(structure,manifest['decoded_duration_seconds'],song['meter'])
    starts=[]
    for segment in structure['segments']:
        if not finite(segment.get('start')):continue
        index=min(range(len(grid)-1),key=lambda i:abs(grid[i]-segment['start']))
        if starts and index<=starts[-1][0]:continue
        starts.append((index,str(segment.get('label') or 'Section')))
    if not starts:raise ValueError('Cloud segmentation returned no usable section boundaries.')
    if starts[0][0]>0:starts.insert(0,(0,'Intro'))
    counts={};sections=[];entries=[]
    template=song['arrangement']['sections'][0]
    for index,label in starts:
        counts[label]=counts.get(label,0)+1
        name=label.replace('_',' ').capitalize()+' '+str(counts[label])
        section=copy.deepcopy(template)
        section_id=uuid5(NAMESPACE_URL, f'{song["id"]}:{index}:{label}').hex
        section.update(id=section_id,name=name,spoken_label=name,lyrics=[],chords=[],bars=None,
            start_seconds=grid[index],end_seconds=None,start_bar=None,end_bar=None,bar_count=None)
        sections.append(section)
        entries.append({'id':section['id'],'start_index':index,'reason':'Hosted audio segmentation mapped to the nearest measured downbeat; label is a model estimate.'})
    song['arrangement']['sections']=sections
    song['arrangement']['cues']=[]
    song['unplaced_lyrics']=rows
    place_researched_lyrics(song, [grid[index] for index,label in starts], manifest['decoded_duration_seconds'])
    return {'sections':entries,'limitations':['Published section form was incomplete. These section labels and boundaries are hosted audio-model estimates, not an independently verified score.']}


def place_researched_lyrics(song, starts, duration):
    sections = song['arrangement']['sections']
    rows = [row for section in sections for row in section.get('lyrics', [])] + song.pop('unplaced_lyrics', [])
    for section in sections:
        section['lyrics'] = []
    unplaced = []
    valid = (len(sections) == len(starts) and bool(starts) and
             all(finite(t) and 0 <= t < duration for t in starts) and
             all(a < b for a, b in zip(starts, starts[1:])))
    for row in rows:
        onset = row.get('start_seconds')
        index = bisect.bisect_right(starts, onset)-1 if valid and finite(onset) and onset < duration else -1
        if index < 0:
            unplaced.append(row)
        else:
            sections[index]['lyrics'].append(row)
    if unplaced:
        song['unplaced_lyrics'] = unplaced
