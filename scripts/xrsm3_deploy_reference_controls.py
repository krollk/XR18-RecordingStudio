"""Activate the tested mix update, exercise rollback, and preserve saved data."""
import importlib.util,json,time
from pathlib import Path
from urllib.request import Request,urlopen
ROOT=Path('/home/xradmin/xrsm-3/reference-mix')
OLD='studio-20261114-reference-mix';NEW='studio-20261114-reference-controls'
def api(path,payload=None):
    with urlopen(Request('http://127.0.0.1:8080/api/'+path,None if payload is None else json.dumps(payload).encode(),
        {'Content-Type':'application/json','X-Studio-Client':'1'}),timeout=600) as response:return json.load(response)
def idle():
    s=api('status')
    assert s['state']=='idle' and not s['armed'] and not s['active'] and s['engine_online']
    assert not s['click_return_active'] and not s['stereo_return_active']
    return s
def switch(action,name):
    idle();api('appliance',{'action':action,'confirmed':True,'release':name})
    for _ in range(90):
        time.sleep(1)
        try:s=api('status')
        except Exception:continue
        assert s['appliance']['job']['state']!='failed',s['appliance']['job']
        if s['appliance']['current']==name and s['appliance']['job']['state']=='complete' and s['engine_online']:return idle()
    raise RuntimeError('Release did not become ready')
hardware=json.loads((ROOT/'hardware/report.json').read_text())
analysis=json.loads((ROOT/'hardware/physical-analysis.json').read_text())
assert hardware['routing_restored'] and hardware['usb_restored'] and all(hardware['checks'].values())
assert analysis['reference_and_click_verified_as_one_render']
assert idle()['appliance']['current']==OLD
current=Path('/opt/xr18-studio/current')
assert (ROOT/'candidate/build/xr18-engine').read_bytes()==(current/'xr18-engine').read_bytes()
for path in (current/'studio').glob('*.py'):
    assert path.read_bytes()==(ROOT/'candidate/studio'/path.name).read_bytes(),path.name
songs=api('songs',{'action':'read'})['songs']
maps={s['id']:api('songs',{'action':'reference-status','song':s}) for s in songs if (s.get('audio_quality') or {}).get('source_manifest',{}).get('audio_sha256')}
(ROOT/'songs-before.json').write_text(json.dumps(songs,indent=2))
spec=importlib.util.spec_from_file_location('manager','/var/lib/xr18-appliance/openai-https-vipyue0q/source/deploy/manage-releases.py')
manager=importlib.util.module_from_spec(spec);spec.loader.exec_module(manager)
manager.stage(ROOT/'candidate',NEW,'Unified Play song controls with optional reference audio')
try:
    switch('update',NEW)
    switch('rollback',OLD)
    switch('update',NEW)
    assert api('songs',{'action':'read'})['songs']==songs
    for song in songs:
        if song['id'] not in maps:continue
        result=api('songs',{'action':'reference-status','song':song});old=maps[song['id']]
        assert all(result[k]==old[k] for k in ('anchors','review','audio_sha256','structure_sha256','timing'))
    report={'release':NEW,'rollback_tested':OLD,'saved_songs_unchanged':True,'maps_unchanged':True,'final_state':idle()['state']}
    (ROOT/'controls-deployment-report.json').write_text(json.dumps(report,indent=2));print(json.dumps(report),flush=True)
except BaseException:
    if idle()['appliance']['current']==NEW:switch('rollback',OLD)
    raise

