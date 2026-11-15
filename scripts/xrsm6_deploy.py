"""Deploy the XRSM-6 browser assets onto a verified copy of the live Pi release."""
import hashlib, importlib.util, json, shutil, tarfile, time
from pathlib import Path
from urllib.request import Request, urlopen
ROOT=Path('/home/xradmin/xrsm-6-deploy')
OLD='studio-20261114-timing-repair-v22'
NEW='studio-20261115-showtime'
def api(path,payload=None):
    with urlopen(Request('http://127.0.0.1:8080/api/'+path, data=None if payload is None else json.dumps(payload).encode(),headers={'Content-Type':'application/json','X-Studio-Client':'1'}),timeout=60) as response:
        return json.load(response)
def idle():
    s=api('status')
    assert s['state']=='idle' and not s['armed'] and not s['active'] and s['engine_online']
    assert not s['click_return_active'] and not s['stereo_return_active']
    assert not s['soundcheck']['return_available']
    return s
def switch(action,release):
    idle();api('appliance',{'action':action,'confirmed':True,'release':release})
    for _ in range(90):
        time.sleep(1)
        try:s=api('status')
        except Exception:continue
        job=s.get('appliance',{}).get('job',{})
        assert job.get('state')!='failed',job
        if s['appliance']['current']==release and job.get('state')=='complete' and s['engine_online']:
            idle();time.sleep(8);return
    raise RuntimeError('Release failed to become healthy')
assert idle()['appliance']['current']==OLD
spec=importlib.util.spec_from_file_location('manager',ROOT/'manage-releases.py')
manager=importlib.util.module_from_spec(spec);spec.loader.exec_module(manager)
manager.control.verify_release(OLD)
old=Path('/opt/xr18-studio/releases')/OLD
candidate=ROOT/'candidate';candidate.mkdir()
manifest=json.loads((old/'release.json').read_text())['files']
for name in manifest:
    if name.startswith('studio/static/ui/'):continue
    target=candidate/('build/xr18-engine' if name=='xr18-engine' else name)
    target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(old/name,target)
with tarfile.open(ROOT/'ui.tar') as archive:
    assert all(m.name=='ui' or m.name.startswith('ui/') for m in archive.getmembers())
    archive.extractall(candidate/'studio/static',filter='data')
library=api('songs',{'action':'read'})
(ROOT/'library-before.json').write_text(json.dumps(library))
pending={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in Path('/var/lib/xr18-studio/timing-repairs').glob('*/job.json')}
manager.stage(candidate,NEW,'XRSM-6: hands-free fullscreen Showtime')
new=Path('/opt/xr18-studio/releases')/NEW
newmanifest=json.loads((new/'release.json').read_text())['files']
assert {k:v for k,v in manifest.items() if not k.startswith('studio/static/ui/')}=={k:v for k,v in newmanifest.items() if not k.startswith('studio/static/ui/')}
try:
    switch('update',NEW)
    switch('rollback',OLD)
    switch('update',NEW)
    assert api('songs',{'action':'read'})==library
    assert pending=={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in Path('/var/lib/xr18-studio/timing-repairs').glob('*/job.json')}
    for name,digest in newmanifest.items():
        if not name.startswith('studio/static/ui/'):continue
        with urlopen('http://127.0.0.1:8080/'+name.removeprefix('studio/'),timeout=10) as response:
            assert hashlib.sha256(response.read()).hexdigest()==digest,name
    report={'release':NEW,'rollback_tested':OLD,'backend_and_engine_unchanged':True,'saved_library_unchanged':True,'pending_reviews_unchanged':True,'served_assets_verified':True,'state':idle()['state']}
    (ROOT/'deployment-report.json').write_text(json.dumps(report,indent=2));print(json.dumps(report),flush=True)
except BaseException:
    if idle()['appliance']['current']==NEW:switch('rollback',OLD)
    raise
