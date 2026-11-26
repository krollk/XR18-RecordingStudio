"""Pack a checked overlay on the build host, or stage the resulting zipapp on the Pi."""
import argparse
import ast
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, is_zipfile

BASELINE = 'studio-20261125-xrsm-80-gap-repair'
RELEASE = 'studio-20261126-xrsm-40-research-optimisation'
BASELINE_INDEX = 'd88026cef2cdd8820d1261ff930afe0bac2a8ca3aa8b40efc1532dee13b0e65e'
STUDIO_MODULES = ('song_chart_recovery','song_evidence_review','song_playability','song_reference_store',
                  'song_research_quality')
WORKERS = {'cloud_playability':'song_cloud_playability','playability_trial':'song_playability_trial',
           'native_audio':'song_native_audio','native_research':'song_native_research',
           **{s:s for s in ('song_lyric_repair','song_chord_fallback','song_cloud_chroma','song_form_recovery')}}
UI = 'studio/static/ui/'
MODULES = {f'studio/{s}.py':f'studio/{s}.py' for s in STUDIO_MODULES} | {
    f'studio/cloud-analysis/{target}.py':f'scripts/{source}.py' for target,source in WORKERS.items()}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_payload(bundle):
    manifest = json.loads(bundle.read('manifest.json'))
    required = set(MODULES) | {UI+'index.html',UI+'showtime-build.json'}
    if not required <= manifest.keys() or any(not re.fullmatch(
            r'studio/static/ui/assets/[A-Za-z0-9_-]+\.(?:css|js|woff2)',name) for name in set(manifest)-required):
        raise ValueError('Unexpected release contents')
    payload={}
    for name,expected in manifest.items():
        data=bundle.read('payload/'+name)
        if sha(data)!=expected:
            raise ValueError('Release checksum mismatch for '+name)
        if name in MODULES:
            ast.parse(data,filename=name)
        payload[name]=data
    return manifest,payload


def pack(output):
    root=Path(__file__).resolve().parents[1]
    paths=dict(MODULES)
    for name in ('index.html','showtime-build.json'):
        paths[UI+name]=UI+name
    for path in (root/UI/'assets').iterdir():
        if path.is_file():
            name=path.relative_to(root).as_posix()
            paths[name]=name
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output,'w',compression=ZIP_DEFLATED) as bundle:
        bundle.write(__file__,'__main__.py')
        manifest={}
        for target,source in sorted(paths.items()):
            data=(root/source).read_bytes()
            if target in MODULES:
                data=data.replace(b'\r\n',b'\n')
            manifest[target]=sha(data)
            bundle.writestr('payload/'+target,data)
        bundle.writestr('manifest.json',json.dumps(manifest,sort_keys=True))
    with ZipFile(output) as bundle:
        read_payload(bundle)
    print(f'{len(paths)} checked overlay files; SHA-256 {sha(output.read_bytes())}')


def stage(archive):
    if os.name!='posix' or os.geteuid()!=0:
        raise SystemExit('Stage using the Pi administrator account.')
    sys.dont_write_bytecode=True
    with ZipFile(archive) as bundle:
        manifest,payload=read_payload(bundle)
    verifier=Path('/usr/local/libexec/xr18-appliance.py')
    if verifier.is_symlink() or verifier.stat().st_uid!=0 or verifier.stat().st_mode & 0o022:
        raise ValueError('Invalid appliance verifier ownership')
    spec=importlib.util.spec_from_file_location('appliance',verifier)
    helper=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    baseline=helper.verify_release(BASELINE)
    destination=helper.RELEASES/RELEASE
    if (helper.RELEASES.parent/'current').resolve() not in (baseline,destination):
        raise ValueError('The active release differs from the checked baseline')
    before=json.loads((baseline/'release.json').read_bytes())['files']
    if before.get(UI+'index.html')!=BASELINE_INDEX or not MODULES.keys() <= before.keys():
        raise ValueError('Baseline lacks the expected combined UI or research modules')
    expected=before | manifest
    if not destination.exists():
        with tempfile.TemporaryDirectory(dir=helper.RELEASES.parent) as work:
            candidate=Path(work)/RELEASE
            shutil.copytree(baseline,candidate,symlinks=True)
            for name,data in payload.items():
                target=candidate/name
                if target.is_symlink() or not target.resolve().is_relative_to(candidate):
                    raise ValueError('Unsafe release path')
                target.write_bytes(data)
            actual={p.relative_to(candidate).as_posix():sha(p.read_bytes()) for p in candidate.rglob('*')
                    if p.is_file() and p!=candidate/'release.json'}
            if actual!=expected:
                raise ValueError('The candidate differs outside the intended overlay')
            (candidate/'release.json').write_text(json.dumps({'label':'Song research optimisation','files':expected}))
            candidate.rename(destination)
    checked=helper.verify_release(RELEASE)
    if json.loads((checked/'release.json').read_bytes())['files']!=expected:
        raise ValueError('An existing release has different content')
    print(f'Staged {RELEASE}. Use the guarded Studio updater. Rollback target {BASELINE}.')


if __name__=='__main__':
    if is_zipfile(sys.argv[0]):
        stage(sys.argv[0])
    else:
        parser=argparse.ArgumentParser()
        parser.add_argument('output',type=Path)
        pack(parser.parse_args().output)
