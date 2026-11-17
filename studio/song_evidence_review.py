"""Conservative reconciliation of timestamped harmonic estimates."""
import re
import math


def inferred_meter(structure):
    positions=structure.get('beat_positions',[])
    if len(positions)<32 or any(type(p) is not int or not 1<=p<=4 for p in positions):return None
    agreement=sum(b==a%4+1 for a,b in zip(positions,positions[1:]))/(len(positions)-1)
    return '4/4' if agreement>=.95 and set(positions)=={1,2,3,4} else None


def review_bars(structure, independent):
    beats=independent.get('beats',[])
    if len(structure.get('downbeats', [])) < 2 or not beats or any(type(t) not in (int,float) or not math.isfinite(t) for t in beats):
        return {'status':'unavailable','verified':False,'disputed_intervals':[]}
    intervals=[]
    for a,b in zip(structure['downbeats'],structure['downbeats'][1:]):
        count=sum(a-.1<=t<b-.1 for t in beats)
        intervals.append({'start':a,'end':b,'independent_beat_count':count})
    disputed=[r for r in intervals if r['independent_beat_count']!=4]
    return {'status':'disputed' if disputed else 'model_agreement','verified':False,
            'four_beat_intervals':len(intervals)-len(disputed),'disputed_intervals':disputed}


def reconcile_chords(first, second):
    """Retain agreement; never choose a major/minor third by majority vote.

    Both inputs must describe the same recording. Output remains an estimate.
    Unknown spans remain explicit rather than sustaining the previous chord.
    """
    identity=first.get('reference_sha256')
    if not identity or identity!=second.get('reference_sha256'):
        raise ValueError('Chord evidence belongs to different recordings.')
    result=[]
    for a in first['chord_segments']:
        for b in second['chord_segments']:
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
