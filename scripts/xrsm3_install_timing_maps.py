"""Publish reviewed estimates without editing any saved arrangement."""
import importlib.util,json,sys,time
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError

ROOT=Path('/home/xradmin/xrsm-3/timing-maps')
CANDIDATE=Path('/home/xradmin/xrsm-3/phase3/candidate')
OLD='studio-20261114-reference-playback';NEW='studio-20261114-reference-maps'
def api(path,payload=None):
    try:
        with urlopen(Request('http://127.0.0.1:8080/api/'+path,None if payload is None else json.dumps(payload).encode(),
            {'Content-Type':'application/json','X-Studio-Client':'1'}),timeout=200) as response:return json.load(response)
    except HTTPError as error:raise RuntimeError(error.read().decode()) from error
def idle():
    s=api('status');assert s['state']=='idle' and not s['armed'] and not s['active'] and s['engine_online']
    assert not s['click_return_active'] and not s['stereo_return_active'] and not s['soundcheck']['return_available']
    return s
def switch(action,name):
    idle();api('appliance',{'action':action,'confirmed':True,'release':name})
    for _ in range(90):
        time.sleep(1)
        try:s=api('status')
        except Exception:continue
        if s['appliance']['job']['state']=='failed':raise RuntimeError(s['appliance']['job'])
        if s['appliance']['current']==name and s['appliance']['job']['state']=='complete' and s['engine_online']:return idle()
    raise RuntimeError('Release did not become ready')

songs=json.loads((ROOT/'songs.json').read_text());assert api('songs',{'action':'read'})['songs']==songs
assert idle()['appliance']['current']==OLD
sys.path.insert(0,str(CANDIDATE))
from studio.song_reference_store import ReferenceStore
from studio.storage import Storage
from studio.config import Config
store=ReferenceStore(Storage(Config.load('/etc/xr18-studio.toml')),Path('/var/lib/xr18-studio'))
maps=[]
for song in songs:
    key=(song.get('audio_quality') or {}).get('source_manifest',{}).get('audio_sha256')
    if not key:continue
    path=ROOT/key/'timing-map.json';mapping=json.loads(path.read_text());store.validate_map(song,mapping)
    assert not store.map_path(song).exists(),'Existing map requires explicit replacement review'
    maps.append((song,mapping))
assert len(maps)==4
spec=importlib.util.spec_from_file_location('manager','/var/lib/xr18-appliance/openai-https-vipyue0q/source/deploy/manage-releases.py')
manager=importlib.util.module_from_spec(spec);spec.loader.exec_module(manager)
manager.stage(CANDIDATE,NEW,'XRSM-3: audio-screened maps for revised arrangements, section uncertainty and silent preparation')
report={'release':NEW,'previous':OLD,'songs':[]}
try:
    switch('update',NEW)
    for song,mapping in maps:
        result=api('songs',{'action':'reference-map','song':song,'map':mapping})
        assert result['timing']=='unverified' and result['review']['sections']==mapping['review']['sections']
        report['songs'].append({'title':song['title'],'anchors':len(result['anchors']),'timing':result['timing'],'unmapped_ranges':result['review']['unmapped_ranges']})
    assert api('songs',{'action':'read'})['songs']==songs
    # Exercise code rollback with the new map files present, then restore the UI.
    switch('rollback',OLD);assert api('songs',{'action':'read'})['songs']==songs
    switch('update',NEW);report['rollback_tested']=True
    for song,_ in maps:
        print('Preparing '+song['title'],flush=True)
        result=api('songs',{'action':'reference-prepare','song':song,'accept_unverified':True})
        assert result['prepared'] and result['timing']=='unverified'
        item=next(item for item in report['songs'] if item['title']==song['title'])
        item['prepared_frames']=result['frames'];item['sample_rate']=result['sample_rate']
        (ROOT/'installation-report.json').write_text(json.dumps(report,indent=2))
    assert api('songs',{'action':'read'})['songs']==songs
    report['arrangements_unchanged']=True;report['final_state']=idle()['state']
    (ROOT/'installation-report.json').write_text(json.dumps(report,indent=2));print(json.dumps(report),flush=True)
except BaseException:
    if Path('/opt/xr18-studio/current').resolve().name!=OLD:switch('update',OLD)
    raise
