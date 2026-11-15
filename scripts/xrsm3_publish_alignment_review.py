"""Publish narrowed uncertainty notes; preserve songs and every anchor."""
import json
from pathlib import Path
from urllib.request import Request,urlopen
ROOT=Path('/home/xradmin/xrsm-3/alignment-review')
names={'Whiskey In The Jar':'whiskey','Sympathy for the Devil':'sympathy','Motorcycle Emptiness':'motorcycle','Hypersonic Missiles':'hypersonic'}
def api(path,payload=None):
    with urlopen(Request('http://127.0.0.1:8080/api/'+path,None if payload is None else json.dumps(payload).encode(),
        {'Content-Type':'application/json','X-Studio-Client':'1'}),timeout=200) as response:return json.load(response)
def idle():
    s=api('status');assert s['state']=='idle' and not s['armed'] and not s['active'] and s['engine_online']
    assert not s['click_return_active'] and not s['stereo_return_active']
    return s
songs=api('songs',{'action':'read'})['songs']
assert songs==json.loads((ROOT/'current-songs.json').read_text()),'Saved songs changed since the latest preservation check'
analysed=json.loads(Path('/home/xradmin/xrsm-3/timing-maps/songs.json').read_text())
for old,current in zip(analysed,songs):
    if old['title']=='Hypersonic Missiles':
        assert old['bpm']==131.148 and current['bpm']==131
        old['bpm']=current['bpm']
assert analysed==songs,'Changes beyond the inspected tempo edit require reanalysis'
idle();report={'changes':'review metadata only; no beat time/position or song edits','songs':[]};backups=[]
for song in songs:
    if song['title'] not in names:continue
    name=names[song['title']];value=json.loads((ROOT/f'{name}-reviewed-map.json').read_text())
    existing=api('songs',{'action':'reference-status','song':song})
    assert existing['anchors']==value['anchors'] and existing['structure_sha256']==value['structure_sha256']
    backup={k:existing[k] for k in ('audio_sha256','structure_sha256','anchors','review')}
    (ROOT/f'{name}-previous-map.json').write_text(json.dumps(backup,indent=2))
    backups.append((song,backup,value))
try:
    for song,old,value in backups:
        idle();result=api('songs',{'action':'reference-map','song':song,'map':value})
        assert result['anchors']==old['anchors'] and result['review']==value['review'] and result['timing']=='unverified'
        print('Preparing '+song['title'],flush=True)
        prepared=api('songs',{'action':'reference-prepare','song':song,'accept_unverified':True})
        assert prepared['prepared']
        report['songs'].append({'title':song['title'],'anchors_unchanged':True,'review_published':True,'prepared_frames':prepared['frames']})
        (ROOT/'publication-report.json').write_text(json.dumps(report,indent=2))
    assert api('songs',{'action':'read'})['songs']==songs
    report['saved_songs_unchanged']=True;report['final_state']=idle()['state']
    (ROOT/'publication-report.json').write_text(json.dumps(report,indent=2));print(json.dumps(report),flush=True)
except BaseException:
    for song,old,_ in backups:api('songs',{'action':'reference-map','song':song,'map':old})
    raise
