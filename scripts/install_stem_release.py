"""Root-only, idle-guarded XRSM-42 staging, activation and rollback exercise.

Run from the reviewed candidate directory on the Pi. No audio data is edited.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import time
import tomllib
import subprocess
from urllib.request import Request, urlopen

BASELINE = 'studio-20261118-shared-showtime-r5'
RELEASE = 'studio-20261118-reference-stems'


def api(path, payload=None):
    request = Request('http://127.0.0.1:8080/api/' + path,
        data=None if payload is None else json.dumps(payload).encode(),
        headers={'Content-Type': 'application/json', 'X-Studio-Client': '1'})
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def idle():
    state = api('status')
    if not (state['state'] == 'idle' and state['engine_online'] and not state['armed']
            and not state['active'] and not state['soundcheck']['return_available']):
        raise RuntimeError('Studio must be idle and returned Live before installation.')
    return state


def switch(action, name):
    idle()
    api('appliance', {'action': action, 'confirmed': True, 'release': name})
    for _ in range(120):
        time.sleep(1)
        try:
            state = api('status')
        except OSError:
            continue
        job = state['appliance'].get('job', {})
        if job.get('state') == 'failed':
            raise RuntimeError(job.get('message'))
        if state['appliance']['current'] == name and job.get('state') == 'complete':
            idle()
            return
    raise RuntimeError('Release did not become ready.')


def protected_data():
    # Byte hashes establish preservation without copying song text into reports.
    config = tomllib.loads(Path('/etc/xr18-studio.toml').read_text())['studio']
    roots = [Path(config['drive']) / 'recordings/.song-references', Path('/var/lib/xr18-studio/timing-repairs')]
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for root in roots for p in root.rglob('*.json')
            if 'stems' not in p.parts and not any(part.startswith('stem-work-') for part in p.parts)}


def main():
    if os.geteuid() != 0:
        raise SystemExit('Administrator authentication is required to stage the reviewed release.')
    root = Path(__file__).resolve().parent
    state = idle()
    if state['appliance']['current'] != BASELINE:
        raise SystemExit('Installed release changed; rebase the candidate before installation.')
    spec = importlib.util.spec_from_file_location('manager', root / 'deploy/manage-releases.py')
    manager = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(manager)
    manager.control.verify_release(BASELINE)
    before = api('songs', {'action': 'read'})
    evidence = protected_data()
    old_manifest = json.loads((Path('/opt/xr18-studio/releases') / BASELINE / 'release.json').read_text())['files']
    manager.stage(root, RELEASE, 'XRSM-42: synchronised reference stems and versioned offline practice')
    try:
        switch('update', RELEASE)
        assert api('status')['engine']['reference_stems'] is True
        switch('rollback', BASELINE)
        switch('update', RELEASE)
        assert api('songs', {'action': 'read'}) == before, 'Song library changed during installation'
        assert protected_data() == evidence, 'Timing or alignment data changed during installation'
        new_manifest = json.loads((Path('/opt/xr18-studio/releases') / RELEASE / 'release.json').read_text())['files']
        assert all(new_manifest[k] == v for k, v in old_manifest.items() if k.startswith('studio/cloud-analysis/'))
        for name, expected in new_manifest.items():
            if name.startswith('studio/static/ui/'):
                with urlopen('http://127.0.0.1:8080/' + name.removeprefix('studio/'), timeout=30) as response:
                    assert hashlib.sha256(response.read()).hexdigest() == expected, name
        report = {'release': RELEASE, 'rollback_tested': BASELINE, 'library_preserved': True,
                  'timing_and_alignment_preserved': True, 'research_worker_preserved': True,
                  'served_assets_verified': True, 'state': idle()['state']}
        (root.parent / 'deployment-report.json').write_text(json.dumps(report, indent=2))
        print(json.dumps(report), flush=True)
    except BaseException:
        if api('status')['appliance']['current'] == RELEASE:
            switch('rollback', BASELINE)
        raise
    # This single paid trial is explicitly authorised by the owner. Use the
    # web service identity and its existing credential mount, without exporting
    # any decrypted credential or adding an administrative HTTP endpoint.
    environment = {**os.environ, 'CREDENTIALS_DIRECTORY': '/run/credentials/xr18-web.service',
                   'STATE_DIRECTORY': '/var/lib/xr18-studio', 'PYTHONDONTWRITEBYTECODE': '1'}
    qualification = (root / 'qualify_reference_stems.py').read_bytes()
    subprocess.run(['runuser', '-u', 'xr18-studio', '--', '/opt/xr18-studio/.venv/bin/python', '-'],
                   input=qualification, env=environment, check=True)


if __name__ == '__main__':
    main()
