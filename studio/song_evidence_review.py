"""Conservative reconciliation of timestamped harmonic estimates."""
import re
import math


def inferred_meter(structure):
    positions=structure.get('beat_positions',[])
    if len(positions)<32 or any(type(p) is not int or not 1<=p<=4 for p in positions):return None
    agreement=sum(b==a%4+1 for a,b in zip(positions,positions[1:]))/(len(positions)-1)
    return '4/4' if agreement>=.95 and set(positions)=={1,2,3,4} else None


def review_bars(structure, independent, meter='4/4'):
    beats=independent.get('beats',[])
    downbeats=structure.get('downbeats',[])
    expected={'3/4':{3},'4/4':{4},'6/8':{2,6}}.get(meter)
    if not expected or not isinstance(downbeats,list) or not isinstance(beats,list) or len(downbeats) < 2 or not beats or any(
            type(t) not in (int,float) or not math.isfinite(t) for t in [*beats,*downbeats]):
        return {'status':'unavailable','verified':False,'disputed_intervals':[]}
    intervals=[]
    for a,b in zip(downbeats,downbeats[1:]):
        count=sum(a-.1<=t<b-.1 for t in beats)
        intervals.append({'start':a,'end':b,'independent_beat_count':count})
    disputed=[r for r in intervals if r['independent_beat_count'] not in expected]
    observed={r['independent_beat_count'] for r in intervals}
    if len(expected) > 1 and len(observed & expected) > 1:
        disputed = intervals
    alternate_downbeats = independent.get('downbeats',[])
    phase = None
    if alternate_downbeats and all(type(t) in (int,float) and math.isfinite(t) for t in alternate_downbeats):
        coverage_start, coverage_end = min(alternate_downbeats), max(alternate_downbeats)
        overlapping = [t for t in downbeats if coverage_start-.1 <= t <= coverage_end+.1]
        if overlapping:
            phase = {'compared':len(overlapping), 'disputed_seconds':[
                t for t in overlapping if not any(abs(t-other)<=.1 for other in alternate_downbeats)]}
    status = 'disputed' if disputed or phase and phase['disputed_seconds'] else 'model_agreement' if phase else 'beat_count_only'
    return {'status':status,'verified':False,'meter':meter,'downbeat_phase':phase,
            'four_beat_intervals':sum(r['independent_beat_count']==4 for r in intervals),'disputed_intervals':disputed}


def reconcile_chords(first, second):
    """Retain agreement; never choose a major/minor third by majority vote.

    Both inputs must describe the same recording. Output remains an estimate.
    Unknown spans remain explicit rather than sustaining the previous chord.
    """
    identity=first.get('reference_sha256')
    if not identity or identity!=second.get('reference_sha256'):
        raise ValueError('Chord evidence belongs to different recordings.')
    result=[]
    # Validated detector segments are chronological and non-overlapping.
    # A finished interval cannot contribute to any subsequent intersection.
    secondary = second['chord_segments']
    cursor = 0
    for a in first['chord_segments']:
        while cursor < len(secondary) and secondary[cursor]['end_time'] <= a['start_time']:
            cursor += 1
        index = cursor
        while index < len(secondary) and secondary[index]['start_time'] < a['end_time']:
            b = secondary[index]
            index += 1
            start=max(a['start_time'],b['start_time']);end=min(a['end_time'],b['end_time'])
            if end<=start:continue
            x,y=a['chord'],b['chord'];label='X'
            if a.get('supported',True) and b.get('supported',True):
                if x==y:label=x
                elif re.fullmatch(r'[A-G][#b]?5',y) and x.split(':')[0]==y[:-1]:label=y
                elif re.fullmatch(r'[A-G][#b]?5',x) and y.split(':')[0]==x[:-1]:label=x
            result.append({'start_time':start,'end_time':end,'chord':label,
                'supported':label!='X','quality_unresolved':label.endswith('5'),
                'evidence_labels':[x,y],'independently_verified':False})
    return {'reference_sha256':identity,'chord_segments':sorted(result,key=lambda e:e['start_time']),
            'independently_verified':False}
