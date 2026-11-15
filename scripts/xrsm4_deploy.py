"""Activate the tested mix update, exercise rollback, and preserve saved data."""
import importlib.util,json,time
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
ROOT=Path('/home/xradmin/xrsm-4')
OLD='studio-20261114-library-check-status';NEW='studio-20261114-section-bpm-bypass'
def api(path,payload=None):
    try: return request(path,payload)
    except HTTPError as error:
        print(error.read().decode(),flush=True);raise

def request(path,payload=None):
    with urlopen(Request('http://127.0.0.1:8080/api/'+path,None if payload is None else json.dumps(payload).encode(),
        {'Content-Type':'application/json','X-Studio-Client':'1'}),timeout=600) as response:return json.load(response)
def idle():
    s=api('status')
    assert s['state']=='idle' and not s['armed'] and not s['active'] and s['engine_online']
    assert not s['click_return_active'] and not s['stereo_return_active']
    return s
def switch(action,name):
    time.sleep(8)
    idle();api('appliance',{'action':action,'confirmed':True,'release':name})
    for _ in range(90):
        time.sleep(1)
        try:s=api('status')
        except Exception:continue
        assert s['appliance']['job']['state']!='failed',s['appliance']['job']
        if s['appliance']['current']==name and s['appliance']['job']['state']=='complete' and s['engine_online']:return idle()
    raise RuntimeError('Release did not become ready')
if idle()['appliance']['current']==NEW: switch('rollback',OLD)
assert idle()['appliance']['current']==OLD
songs=api('songs',{'action':'read'})['songs']
maps={s['id']:api('songs',{'action':'reference-status','song':s}) for s in songs if (s.get('audio_quality') or {}).get('source_manifest',{}).get('audio_sha256')}
(ROOT/'songs-before.json').write_text(json.dumps(songs,indent=2))
spec=importlib.util.spec_from_file_location('manager','/var/lib/xr18-appliance/openai-https-vipyue0q/source/deploy/manage-releases.py')
manager=importlib.util.module_from_spec(spec);spec.loader.exec_module(manager)
dest=manager.control.RELEASES/NEW
if dest.exists():
    manager.control.verify_release(NEW)
    assert (dest/'xr18-engine').read_bytes()==(ROOT/'candidate/build/xr18-engine').read_bytes()
    for source in (ROOT/'candidate/studio').rglob('*'):
        if source.is_file() and '__pycache__' not in source.parts and source.suffix!='.pyc':
            assert source.read_bytes()==(dest/'studio'/source.relative_to(ROOT/'candidate/studio')).read_bytes(),str(source)
else:
    manager.stage(ROOT/'candidate',NEW,'XRSM-4: constant-tempo practice with preserved section tempos')
try:
    switch('update',NEW)
    switch('rollback',OLD)
    switch('update',NEW)
    assert api('songs',{'action':'read'})['songs']==songs
    for song in songs:
        if song['id'] not in maps:continue
        result=api('songs',{'action':'reference-status','song':song});old=maps[song['id']]
        assert all((k in result)==(k in old) and result.get(k)==old.get(k) for k in ('anchors','review','audio_sha256','structure_sha256','timing','saved_alignment'))
    report={'release':NEW,'rollback_tested':OLD,'saved_songs_unchanged':True,'maps_unchanged':True,'final_state':idle()['state']}
    (ROOT/'deployment-report.json').write_text(json.dumps(report,indent=2));print(json.dumps(report),flush=True)
except BaseException:
    if idle()['appliance']['current']==NEW:switch('rollback',OLD)
    raise


