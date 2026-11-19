"""Recording-clock cue scheduling and bounded, independently controlled mix gains."""
import math
from .storage import StudioError


def mix_options(options=None,allow_silent=False):
    supplied={} if options is None else options
    if not isinstance(supplied,dict): raise StudioError('Invalid reference mix options.',400)
    result={}
    from .reference_stems import STEMS
    mode = supplied.get('reference_source', 'master')
    if mode not in ('master', 'stems'):
        raise StudioError('Choose Master or Stems.', 400)
    result['reference_source'] = mode
    stems = supplied.get('stems', {})
    if not isinstance(stems, dict) or stems.keys() - set(STEMS):
        raise StudioError('Invalid reference stems.', 400)
    result['stems'] = {}
    for name in STEMS:
        entry = stems.get(name, {'enabled': True, 'volume': 1.})
        if (not isinstance(entry, dict) or type(entry.get('enabled')) is not bool
                or type(entry.get('volume')) not in (int, float) or not math.isfinite(entry['volume'])
                or not 0 <= entry['volume'] <= 1):
            raise StudioError('Stem levels must be between zero and one.', 400)
        result['stems'][name] = dict(entry)
    if not any(s['enabled'] for s in result['stems'].values()):
        raise StudioError('Keep at least one stem enabled.', 400)
    for name,default in (('reference',True),('click',True),('voice',False)):
        value=supplied.get(name,default)
        if type(value) is not bool: raise StudioError('Audio selections must be on or off.',400)
        result[name]=value
    for name,default in (('reference_volume',.65),('click_volume',.6),('voice_volume',.75)):
        value=supplied.get(name,default)
        if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=1:
            raise StudioError('Playback volumes must be between zero and one.',400)
        result[name]=value
    result['route']=supplied.get('route','mono')
    if result['route'] not in ('mono','left','right'): raise StudioError('Choose Mono, Left only or Right only.',400)
    if not allow_silent and not any(result[k] and result[k+'_volume']>0 for k in ('reference','click','voice')):
        raise StudioError('Select at least one audible track and raise its level.',400)
    return result


def cue_events(song,mapping,clips):
    """Match practice semantics: next section in previous last bar; custom cues override."""
    from .songs import beats
    sections=song['arrangement']['sections'];anchors=mapping['anchors']
    bars={};events=[];warnings=[]
    for a in anchors:bars.setdefault((a['section_id'],a['bar']),{})[a['beat']]=a['seconds']
    requests={}
    for index,section in enumerate(sections):
        if index:
            previous=sections[index-1]
            requests[(previous['id'],previous['bars'])]=section.get('spoken_label') or section['name']
    for cue in song['arrangement']['cues']:requests[(cue['section_id'],cue['bar'])]=cue['text']
    if sections:warnings.append('The first section announcement has no mapped preceding bar and is omitted; reference playback has no count-in.')
    for (sid,bar),text in requests.items():
        index=next(i for i,s in enumerate(sections) if s['id']==sid);section=sections[index]
        next_key=(sid,bar+1) if bar<section['bars'] else ((sections[index+1]['id'],1) if index+1<len(sections) else None)
        points=bars.get((sid,bar),{});end=bars.get(next_key,{}).get(1)
        count=beats(section.get('meter') or song['meter'],song.get('pulse','dotted'))
        if set(points)!=set(range(1,count+1)) or end is None or any(r['start']<end and r['end']>points[1] for r in mapping.get('review',{}).get('unmapped_ranges',[])):
            warnings.append(f'“{text}” omitted: its complete announcement bar is not mapped.');continue
        clip=clips.get(text)
        if not clip:
            warnings.append(f'“{text}” omitted: speech is unavailable.');continue
        if clip['seconds']>end-points[1]:
            warnings.append(f'“{text}” omitted: speech does not fit its mapped announcement bar.');continue
        events.append({'seconds':points[1],'path':clip['path'],'text':text})
    return sorted(events,key=lambda e:e['seconds']),warnings
