"""Derived pre-roll audio; source recordings and saved musical data stay untouched."""
import copy,math,os,tempfile,wave
from pathlib import Path
from .storage import StudioError

def prepare(path,frames,mapping,plan,song,saved,rate,bars,clips):
    if bars not in ('off','1','2','4'):raise StudioError('Choose off, 1, 2 or 4 count-in bars.',400)
    if bars=='off':return path,frames,plan,0,None
    from .songs import beats
    section=song['arrangement']['sections'][0];first=mapping['anchors'][0]
    if first['section_id']!=section['id'] or first['bar']!=1 or first['beat']!=1:
        raise StudioError('Count-in needs a mapped first beat for the first section.',422)
    count=beats(section.get('meter') or song['meter'],song.get('pulse','dotted'))
    bpm=(section.get('bpm') or song['bpm'])*saved['bpm']/song['bpm']
    interval=60/bpm;duration=int(bars)*count*interval
    first_seconds=first['seconds']+saved['offset_seconds']
    padding=max(0,math.ceil((duration-first_seconds)*rate));shift=padding/rate
    end=first_seconds+shift;start=end-duration
    output=path
    if padding:
        output=path.with_name(f'count-in-{rate}-{padding}.wav')
        if not output.exists():
            fd,name=tempfile.mkstemp(dir=path.parent,suffix='.wav');os.close(fd)
            try:
                with wave.open(str(path),'rb') as src,wave.open(name,'wb') as dst:
                    dst.setparams(src.getparams())
                    remaining=padding
                    while remaining:
                        n=min(remaining,rate);dst.writeframes(bytes(n*4));remaining-=n
                    while data:=src.readframes(rate):dst.writeframes(data)
                Path(name).replace(output)
            finally:
                if Path(name).exists():Path(name).unlink()
    result=copy.deepcopy(plan)
    for a in result['anchors']:a['seconds']+=shift
    for cue in result['cues']:
        cue['seconds']+=shift;cue['end_seconds']+=shift
    result['count_in']={'start':start,'end':end,'interval':interval,'beats':count}
    label=section.get('spoken_label') or section['name'];clip=clips.get(label)
    if clip and clip['seconds']<=count*interval:
        result['cues'].insert(0,{'seconds':end-count*interval,'end_seconds':end,
            'path':str(clip['path']),'duration_seconds':clip['seconds'],'text':label,'fixed':True})
    return output,frames+padding,result,padding,{'start':start-shift,'end':first_seconds,
        'interval':interval,'beats':count,'bars':int(bars),'bpm':bpm}
