"""Finish staged release verification through the guarded app API, without sudo."""
import json,time
from pathlib import Path
from urllib.request import Request,urlopen
ROOT=Path('/home/xradmin/xrsm-5-deploy')
OLD='studio-20261114-section-bpm-bypass';NEW='studio-20261114-timing-repair'
def api(path,payload=None):
    with urlopen(Request('http://127.0.0.1:8080/api/'+path,None if payload is None else json.dumps(payload).encode(),
        {'Content-Type':'application/json','X-Studio-Client':'1'}),timeout=30) as response:return json.load(response)
def idle():
    s=api('status')
    assert s['state']=='idle' and not s['armed'] and not s['active'] and s['engine_online']
    assert not s['click_return_active'] and not s['stereo_return_active']
    return s
def switch(action,name):
    time.sleep(8);idle();api('appliance',{'action':action,'confirmed':True,'release':name})
    for _ in range(90):
        time.sleep(1)
        try:s=api('status')
        except Exception:continue
        a=s.get('appliance',{});job=a.get('job',{})
        assert job.get('state')!='failed',job
        if a.get('current')==name and job.get('state')=='complete' and s.get('engine_online'):
            idle();print('Verified '+name,flush=True);return
    raise RuntimeError('Release did not become ready')
baseline=json.loads((ROOT/'library-before.json').read_text())
assert api('songs',{'action':'read'})==baseline
maps={s['id']:api('songs',{'action':'reference-status','song':s}) for s in baseline['songs']}
state=idle();assert state['appliance']['current'] in (NEW,OLD)
if state['appliance']['current']==NEW:switch('rollback',OLD)
switch('update',NEW)
assert api('songs',{'action':'read'})==baseline
for song in baseline['songs']:
    result=api('songs',{'action':'reference-status','song':song});assert result==maps[song['id']]
report={'release':NEW,'rollback_tested':OLD,'saved_library_and_revision_unchanged':True,'reference_maps_unchanged':True,'state':idle()['state'],'engine_online':True}
(ROOT/'verification-final.json').write_text(json.dumps(report,indent=2));print(json.dumps(report),flush=True)
