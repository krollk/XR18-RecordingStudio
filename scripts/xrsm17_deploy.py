"""Run on the Pi: stage reviewed files over the verified live release, test rollback."""
import hashlib
import importlib.util
import json
import os
import shutil
import tarfile
import time
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(os.environ.get('XRSM_DEPLOY_ROOT', '/home/xradmin/xrsm-17-deploy'))
OLD = os.environ.get('XRSM_DEPLOY_OLD', 'studio-20261115-song-timing-context')
NEW = os.environ.get('XRSM_DEPLOY_NEW', 'studio-20261115-waveform-review')
PATCHED = {'studio/timing_repair.py', 'studio/timing_timeline.py',
           'studio/reference_count_in.py', 'studio/song_reference_transport.py', 'studio/songs.py'}


def api(path, payload=None):
    request = Request('http://127.0.0.1:8080/api/'+path,
        data=None if payload is None else json.dumps(payload).encode(),
        headers={'Content-Type': 'application/json', 'X-Studio-Client': '1'})
    with urlopen(request, timeout=90) as response: return json.load(response)


def idle():
    state = api('status')
    assert state['state'] == 'idle' and not state['armed'] and not state['active'] and state['engine_online']
    assert not state['click_return_active'] and not state['stereo_return_active'] and not state['soundcheck']['return_available']
    assert state.get('render', {}).get('state') not in ('queued', 'rendering')
    return state


def switch(action, release):
    idle()
    api('appliance', {'action': action, 'confirmed': True, 'release': release})
    consecutive = 0
    for _ in range(120):
        time.sleep(1)
        try: state = api('status')
        except Exception: consecutive = 0; continue
        job = state.get('appliance', {}).get('job', {})
        assert job.get('state') != 'failed', job
        if state['appliance']['current'] == release and job.get('state') == 'complete' and state['engine_online']:
            consecutive += 1
            if consecutive >= 5:
                idle(); return
        else: consecutive = 0
    raise RuntimeError('Release did not settle within two minutes')


def jobs():
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in Path('/var/lib/xr18-studio/timing-repairs').glob('*/job.json')}


assert idle()['appliance']['current'] == OLD
spec = importlib.util.spec_from_file_location('manager', ROOT/'manage-releases.py')
manager = importlib.util.module_from_spec(spec); spec.loader.exec_module(manager)
manager.control.verify_release(OLD)
old = Path('/opt/xr18-studio/releases')/OLD
manifest = json.loads((old/'release.json').read_text())['files']
candidate = ROOT/'candidate'; candidate.mkdir()
for name in manifest:
    if name.startswith('studio/static/ui/') or name in PATCHED: continue
    target = candidate/('build/xr18-engine' if name == 'xr18-engine' else name)
    target.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(old/name, target)
with tarfile.open(ROOT/'patch.tar') as archive:
    files = {m.name for m in archive.getmembers() if m.isfile()}
    assert PATCHED <= files
    assert all(not m.issym() and not m.islnk() and '..' not in Path(m.name).parts and
               (m.name in PATCHED or m.name.startswith('studio/static/ui/')) for m in archive.getmembers())
    archive.extractall(candidate, filter='data')
expected = json.loads((ROOT/'patch-hashes.json').read_text())
assert files == set(expected)
for name, sha in expected.items(): assert hashlib.sha256((candidate/name).read_bytes()).hexdigest() == sha
baseline = api('songs', {'action': 'read'}); pending = jobs()
(ROOT/'library-before.json').write_text(json.dumps(baseline))
manager.stage(candidate, NEW, 'XRSM-17: waveform review for chords and lyrics; current Songs dependencies')
newmanifest = json.loads((Path('/opt/xr18-studio/releases')/NEW/'release.json').read_text())['files']
unchanged = {k:v for k,v in manifest.items() if k not in PATCHED and not k.startswith('studio/static/ui/')}
assert all(newmanifest[k] == v for k,v in unchanged.items())
for name, sha in expected.items(): assert newmanifest[name] == sha
try:
    switch('update', NEW)
    switch('rollback', OLD)
    switch('update', NEW)
    assert api('songs', {'action': 'read'}) == baseline
    assert jobs() == pending
    for name, sha in newmanifest.items():
        if not name.startswith('studio/static/ui/'): continue
        with urlopen('http://127.0.0.1:8080/'+name.removeprefix('studio/'), timeout=15) as response:
            assert hashlib.sha256(response.read()).hexdigest() == sha, name
    report = {'release': NEW, 'rollback_tested': OLD, 'engine_and_unrelated_runtime_unchanged': True,
              'saved_library_unchanged': True, 'pending_reviews_unchanged': True, 'served_assets_verified': True,
              'patched_files': sorted(PATCHED), 'state': idle()['state']}
    (ROOT/'deployment-report.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report), flush=True)
except BaseException:
    if idle()['appliance']['current'] == NEW: switch('rollback', OLD)
    raise
