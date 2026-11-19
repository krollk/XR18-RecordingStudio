"""Derived pre-roll audio; source recordings and saved musical data stay untouched."""
import copy,math,os,tempfile,wave
from pathlib import Path
from .storage import StudioError

def prepare(path,frames,mapping,plan,song,saved,rate,bars,clips,section_id=None,*,virtual=False):
    if bars not in ('off','1','2','4'):raise StudioError('Choose off, 1, 2 or 4 count-in bars.',400)
    if bars=='off':return path,frames,plan,0,None
    from .songs import beats
    sections=song['arrangement']['sections']
    section=next((item for item in sections if item['id']==section_id),None) if section_id is not None else sections[0]
    if section is None:
        raise StudioError('Choose a section in the playing arrangement.',422)
    origin=mapping['anchors'][0]['seconds']
    first=next((a for a in mapping['anchors'] if a['section_id']==section['id'] and a['bar']==a['beat']==1),None)
    if first is None or (section_id is None and first != mapping['anchors'][0]):
        raise StudioError('Count-in needs a mapped first beat for the destination section.',422)
    count=beats(section.get('meter') or song['meter'],song.get('pulse','dotted'))
    bpm=(section.get('bpm') or song['bpm'])*saved['bpm']/song['bpm']
    scale=song['bpm']/saved['bpm']
    if section_id is not None:
        second=next((a for a in mapping['anchors'] if a['section_id']==section_id and a['bar']==1 and a['beat']==2),None)
        if second:
            mapped_bpm=60/((second['seconds']-first['seconds'])*scale)
            if 15<=mapped_bpm<=600:
                bpm=mapped_bpm
    interval=60/bpm;duration=int(bars)*count*interval
    first_seconds=origin+(first['seconds']-origin)*scale+saved['offset_seconds']
    if section_id is not None and not 0<=first_seconds<frames/rate:
        raise StudioError('The destination downbeat falls outside the reference recording.',422)
    padding=max(0,math.ceil((duration-first_seconds)*rate));shift=padding/rate
    end=first_seconds+shift;start=end-duration
    output=path
    if padding and not virtual:
        output=path.with_name(f'count-in-{rate}-{padding}.wav')
        if not output.exists():
            fd,name=tempfile.mkstemp(dir=path.parent,suffix='.wav');os.close(fd)
            try:
                if plan.get('stem_sources'):
                    from .reference_stems import ffmpeg
                    ffmpeg('-i', path, '-af', f'adelay={padding}S:all=1', '-c:a', 'pcm_f32le', name)
                else:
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
    result['count_in']={'start':max(0,start),'end':end,'interval':interval,'beats':count,
        'isolated':section_id is not None}
    label=section.get('spoken_label') or section['name'];clip=clips.get(label)
    if section_id is None and clip and clip['seconds']<=count*interval:
        result['cues'].insert(0,{'seconds':end-count*interval,'end_seconds':end,
            'path':str(clip['path']),'duration_seconds':clip['seconds'],'text':label,'fixed':True})
    return output,frames+padding,result,padding,{'start':start-shift,'end':first_seconds,
        'interval':interval,'beats':count,'bars':int(bars),'bpm':bpm,'section_id':section['id'],
        'isolated':section_id is not None}
