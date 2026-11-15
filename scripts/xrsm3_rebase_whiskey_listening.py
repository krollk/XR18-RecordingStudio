"""Provide an explicitly unverified listening grid for the added Opening bar."""
import hashlib,json
from pathlib import Path
from urllib.request import Request,urlopen
ROOT=Path('/home/xradmin/xrsm-3/reference-live')
def api(path,payload=None):
    with urlopen(Request('http://127.0.0.1:8080/api/'+path,None if payload is None else json.dumps(payload).encode(),
        {'Content-Type':'application/json','X-Studio-Client':'1'}),timeout=600) as response:return json.load(response)
songs=api('songs',{'action':'read'})['songs']
assert songs==json.loads((ROOT/'songs-before.json').read_text()),'Songs changed during deployment'
song=next(s for s in songs if s['title']=='Whiskey In The Jar')
sections=song['arrangement']['sections']
assert [(s['name'],s['bars']) for s in sections]==[('Opening',1),('Intro 1',8),('Verse 1',16),('Instrumental 1',8),('Verse 2',16),('Chorus 1',8),('Instrumental 2',8),('Verse 3',16),('Chorus 2',8),('Instrumental 3',26),('Verse 4',16),('Chorus 3',8),('Outro 1',21)]
assert all(s['meter']=='4/4' for s in sections)
status=api('status');assert status['state']=='idle' and not status['armed'] and not status['active']
before=api('songs',{'action':'reference-status','song':song});assert before['timing']=='missing'
original=json.loads((ROOT/'whiskey-reviewed-map.json').read_text())
assert original['audio_sha256']==before['audio_sha256']
times=[a['seconds'] for a in original['anchors']]
positions=[{'section_id':s['id'],'bar':bar,'beat':beat} for s in sections for bar in range(1,s['bars']+1) for beat in range(1,5)]
assert len(positions)>len(times)
anchors=[dict(position,seconds=t) for position,t in zip(positions,times)]
mapping={'audio_sha256':original['audio_sha256'],'structure_sha256':before['structure_sha256'],'anchors':anchors,
 'review':{'summary':'Listening alignment starting point for the saved one-bar Opening followed by Intro 1. Existing measured beat times are assigned sequentially to the revised bars; section alignment has NOT been verified against the audio.',
 'sections':[{'section_id':s['id'],'note':'Unverified revised section boundary: use live listening, Nudge and Grid BPM to check alignment. A whole-song adjustment cannot correct local phase errors.'+(' The ending exceeds measured coverage and remains audio-only.' if s==sections[-1] else '')} for s in sections],
 'limitations':['Original beat times and the older map are preserved. Section/bar assignments changed to follow the saved Opening bar; prior section-specific corroboration does not certify these new boundaries.','No new acoustic analysis or human listening verification is claimed. No ending beats were extrapolated.'],
 'unmapped_ranges':original['review']['unmapped_ranges']}}
(ROOT/'whiskey-opening-listening-map.json').write_text(json.dumps(mapping,indent=2))
result=api('songs',{'action':'reference-map','song':song,'map':mapping})
assert result['timing']=='unverified' and result['anchors']==anchors
assert [a['seconds'] for a in result['anchors']]==times
assert api('songs',{'action':'read'})['songs']==songs
print(json.dumps({'title':song['title'],'anchors':len(anchors),'saved_arrangement_unchanged':True,'measured_times_unchanged':True,'timing':result['timing']}),flush=True)
