"""Install only after hardware evidence passes, exercise rollback, reinstall."""
import hashlib, importlib.util, json, subprocess, time, sys
from pathlib import Path
from urllib.request import Request,urlopen

ROOT=Path('/home/xradmin/xrsm-3/phase3')
NEW='studio-20261114-reference-playback'
OLD='studio-20261114-one-bar-announcements'
BASE=Path('/opt/xr18-studio')
def api(path,payload=None):
    request=Request('http://127.0.0.1:8080/api/'+path,
        None if payload is None else json.dumps(payload).encode(),
        {'Content-Type':'application/json','X-Studio-Client':'1'})
    with urlopen(request,timeout=30) as response:return json.load(response)
def idle():
    s=api('status')
    assert s['state']=='idle' and not s['armed'] and not s['active']
    assert s['engine_online'] and s['engine']['mode']=='idle' and not s['engine']['error']
    assert not s['soundcheck']['return_available'] and not s['click_return_active']
    assert s['render']['state'] not in ('queued','rendering')
    return s
def snapshot(name):
    raw=subprocess.check_output(['/opt/xr18-studio/.venv/bin/python','-B','/home/xradmin/group-order-release/capture-console.py'],timeout=40)
    data=json.loads(raw);(ROOT/name).write_text(json.dumps(data,indent=2));return data
def inventory():
    root=Path('/mnt/xr18/recordings')
    return {str(p.relative_to(root)):[p.stat().st_size,p.stat().st_mtime_ns]
        for p in root.rglob('*') if p.is_file() and not p.name.startswith('.songs')}
def switch(action,expected,release=None):
    idle();payload={'action':action,'confirmed':True}
    if release:payload['release']=release
    api('appliance',payload)
    for _ in range(90):
        time.sleep(1)
        try:s=api('status')
        except Exception:continue
        assert s['appliance']['job']['state']!='failed',s['appliance']['job']
        if s['appliance']['current']==expected and s['appliance']['job']['state']=='complete' and s['engine_online']:
            return idle()
    raise RuntimeError('Release activation not confirmed')

hardware=json.loads((ROOT/'hardware-r4/report.json').read_text())
analysis=json.loads((ROOT/'hardware-r4/physical-analysis.json').read_text())
assert hardware['routing_restored'] and hardware['usb_restored']
assert set(hardware['checks']) >= {'missing_map_blocks_start','retained_original_survives_cache_removal',
    'unverified_requires_acknowledgement','edited_arrangement_invalidates_map','linear_eof_and_no_xruns',
    'recording_excluded','pause_resume_and_bidirectional_beat_bar_navigation','stop_restores_return'}
assert all(hardware['checks'].values())
assert analysis['reference_and_click_verified_as_one_render']
assert len(analysis['physical_seek_segments'])==4
resume='--resume' in sys.argv
assert (BASE/'current').resolve().name==(NEW if resume else OLD)
idle()
if resume:
    before=json.loads((ROOT/'deploy-console-before.json').read_text())
    library=json.loads((ROOT/'deploy-library-before.json').read_text())
    original_files=json.loads((ROOT/'deploy-recordings-before.json').read_text())
    files=inventory()
    assert all(files[k]==v for k,v in original_files.items())
    assert all(k.startswith('.song-references/') for k in files.keys()-original_files.keys())
else:
    before=snapshot('deploy-console-before.json')
    library=api('songs',{'action':'read'})['songs'];files=inventory()
    (ROOT/'deploy-library-before.json').write_text(json.dumps(library))
    (ROOT/'deploy-recordings-before.json').write_text(json.dumps(files))
spec=importlib.util.spec_from_file_location('manager','/var/lib/xr18-appliance/openai-https-vipyue0q/source/deploy/manage-releases.py')
manager=importlib.util.module_from_spec(spec);spec.loader.exec_module(manager)
if not resume:manager.stage(ROOT/'candidate',NEW,'XRSM-3: durable references, synchronised playback and beat/bar navigation')
else:manager.control.verify_release(NEW)
report=json.loads((ROOT/'deployment-report.json').read_text()) if resume else {'installed':NEW,'rollback_release':OLD,'stages':[]}
steps=[('update',NEW,NEW),('rollback',OLD,None),('update',NEW,NEW)]
if resume:
    assert len(report['stages'])==1
    steps=steps[1:]
try:
    for action,expected,release in steps:
        state=switch(action,expected,release)
        after=snapshot('deploy-console-'+str(len(report['stages']))+'.json')
        assert before['values']==after['values'] and before['routing']==after['routing']
        assert api('songs',{'action':'read'})['songs']==library
        assert inventory()==files
        if expected==NEW:
            assert 'reference_frame' in state['engine']
            reference_statuses=[]
            for value in library:
                status=api('songs',{'action':'reference-status','song':value})
                assert status['timing'] in ('missing','unavailable','unverified')
                if not report['stages'] and status.get('audio_sha256'):
                    status=api('songs',{'action':'reference-retain','song':value})
                    assert status['asset']=='retained'
                reference_statuses.append({'title':value['title'],'asset':status['asset'],'timing':status['timing']})
            if not report['stages']:
                retained_inventory=inventory()
                assert all(retained_inventory[k]==v for k,v in files.items())
                assert all(k.startswith('.song-references/') for k in retained_inventory.keys()-files.keys())
                files=retained_inventory
                report['reference_statuses']=reference_statuses
            for name in ('song_reference_store.py','song_reference_transport.py','songs.py','backups.py','static/ui/index.html'):
                assert (BASE/'current/studio'/name).read_bytes()==(ROOT/'candidate/studio'/name).read_bytes()
            assert (BASE/'current/xr18-engine').read_bytes()==(ROOT/'candidate/build/xr18-engine').read_bytes()
        report['stages'].append({'action':action,'release':expected,'healthy':True,'routing_library_recordings_preserved':True})
        (ROOT/'deployment-report.json').write_text(json.dumps(report,indent=2))
        print(json.dumps(report['stages'][-1]),flush=True)
except BaseException:
    if (BASE/'current').resolve().name!=OLD:
        switch('update',OLD,OLD)
    raise
(ROOT/'final-status.json').write_text(json.dumps(idle(),indent=2))
