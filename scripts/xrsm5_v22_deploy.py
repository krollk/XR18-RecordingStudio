"""Activate the tested mix update, exercise rollback, and preserve saved data."""
import importlib.util,json,time
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
ROOT=Path('/home/xradmin/xrsm-5-v22-deploy')
OLD='studio-20261114-timing-repair-v21';NEW='studio-20261114-timing-repair-v22'

# Validation imported installed modules under sudo, creating unlisted bytecode.
# Preserve those generated files outside the immutable release; verify every
# manifest-listed byte first and refuse any other discrepancy.
import hashlib, re, shutil
old_path=Path('/opt/xr18-studio/releases')/OLD
manifest=json.loads((old_path/'release.json').read_text())['files']
assert all((old_path/name).is_file() and hashlib.sha256((old_path/name).read_bytes()).hexdigest()==sha for name,sha in manifest.items())
extra=[p for p in old_path.rglob('*') if p.is_file() and p.name!='release.json' and str(p.relative_to(old_path)) not in manifest]
assert all(re.fullmatch(r'studio/__pycache__/[A-Za-z0-9_]+\.cpython-313\.pyc',str(p.relative_to(old_path))) for p in extra)
for p in extra:
    assert p.resolve().is_relative_to(old_path.resolve()) and not p.is_symlink()
    target=ROOT/'unlisted-bytecode'/p.name;target.parent.mkdir(exist_ok=True)
    assert not target.exists()
    shutil.move(str(p),str(target))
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
        appliance=s.get('appliance',{});job=appliance.get('job',{})
        assert job.get('state')!='failed',job
        if appliance.get('current')==name and job.get('state')=='complete' and s.get('engine_online'):return idle()
    raise RuntimeError('Release did not become ready')
if idle()['appliance']['current']==NEW: switch('rollback',OLD)
assert idle()['appliance']['current']==OLD
library=api('songs',{'action':'read'});songs=library['songs']
pending={str(p):p.read_text() for p in Path('/var/lib/xr18-studio/timing-repairs').glob('*/job.json')}
(ROOT/'pending-reviews-before.json').write_text(json.dumps(pending))
(ROOT/'library-before.json').write_text(json.dumps(library,indent=2))
import shutil,tomllib
drive=Path(tomllib.loads(Path('/etc/xr18-studio.toml').read_text())['studio']['drive'])/'recordings'
for name in ('.songs.json','..songs.history.json'):
    if (drive/name).exists():shutil.copy2(drive/name,ROOT/('backup-'+name))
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
    manager.stage(ROOT/'candidate',NEW,'XRSM-5: edit detection, batched phrase refinement and acoustic chord research')
try:
    switch('update',NEW)
    switch('rollback',OLD)
    switch('update',NEW)
    assert api('songs',{'action':'read'})==library
    assert {str(p):p.read_text() for p in Path('/var/lib/xr18-studio/timing-repairs').glob('*/job.json')}==pending
    for song in songs:
        if song['id'] not in maps:continue
        result=api('songs',{'action':'reference-status','song':song});old=maps[song['id']]
        assert all((k in result)==(k in old) and result.get(k)==old.get(k) for k in ('anchors','review','audio_sha256','structure_sha256','timing','saved_alignment'))
    report={'release':NEW,'rollback_tested':OLD,'pending_reviews_unchanged':True,'saved_songs_unchanged':True,'maps_unchanged':True,'final_state':idle()['state']}
    (ROOT/'deployment-report.json').write_text(json.dumps(report,indent=2));print(json.dumps(report),flush=True)
except BaseException:
    if idle()['appliance']['current']==NEW:switch('rollback',OLD)
    raise



