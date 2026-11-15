"""Deterministic hosted setup. Dependencies and weights stay outside /mnt/data."""
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import site
import subprocess
import sys
import tarfile
import venv
import zipfile

ROOT=Path('/tmp/xr18'); OUTPUT=Path('/mnt/data/outputs')
def main():
    audio,packed,assets=map(Path,sys.argv[1:4])
    ROOT.mkdir(exist_ok=True); OUTPUT.mkdir(exist_ok=True)
    with zipfile.ZipFile(packed) as archive:
        for item in archive.infolist():
            if not (ROOT/item.filename).resolve().is_relative_to(ROOT): raise ValueError('Invalid toolkit path')
        archive.extractall(ROOT)
    shutil.copyfile(audio,ROOT/'job/reference.webm')
    assert hashlib.sha256(audio.read_bytes()).hexdigest()=='4749555b1f7d052f70402b19eb72ed12af30f706c940893043542b4d69aec0ea'
    manifest=json.loads(assets.read_text()); tar=ROOT/'models.tar'
    if not (ROOT/'model-cache-ready').exists():
        with tar.open('wb') as target:
            for part in manifest['parts']:
                digest=hashlib.sha256(); count=0
                with Path(part['cloud_path']).open('rb') as source:
                    while block:=source.read(1024*1024): target.write(block); digest.update(block); count+=len(block)
                assert digest.hexdigest()==part['sha256'] and count==part['bytes']
        cache=ROOT/'models/hub'; cache.mkdir(parents=True,exist_ok=True)
        with tarfile.open(tar) as archive:
            for item in archive.getmembers():
                if not item.isfile() or not (cache/item.name).resolve().is_relative_to(cache): raise ValueError('Invalid model archive')
            archive.extractall(cache,filter='data')
        for item in manifest['files']:
            path=cache/item['path']; digest=hashlib.sha256()
            with path.open('rb') as source:
                while block:=source.read(1024*1024): digest.update(block)
            assert digest.hexdigest()==item['sha256'] and path.stat().st_size==item['bytes']
        (ROOT/'model-cache-ready').write_text('all transferred model hashes verified')
    env=ROOT/'venv'; python=env/'bin/python'
    if not python.exists():
        venv.EnvBuilder(with_pip=True,system_site_packages=True).create(env)
        target=next((env/'lib').glob('python*/site-packages'))
        (target/'cloud-base.pth').write_text('\n'.join(site.getsitepackages()))
    constraints=ROOT/'constraints.txt'
    constraints.write_text('\n'.join(n+'=='+importlib.metadata.version(n) for n in ('torch','torchaudio')))
    with (ROOT/'install.log').open('a') as log:
        subprocess.run([str(python),'-m','pip','install','--upgrade','setuptools','wheel'],stdout=log,stderr=log,check=True,timeout=180)
        subprocess.run([str(python),'-m','pip','install','-c',str(constraints),'demucs==4.1.0','stable-ts==2.19.1',
            'faster-whisper==1.2.1','yt-dlp==2026.10.26'],stdout=log,stderr=log,check=True,timeout=300)
    environment={**os.environ,'HF_HOME':str(ROOT/'models'),'HF_HUB_OFFLINE':'1','OMP_NUM_THREADS':'2','OPENBLAS_NUM_THREADS':'2','PYTHONDONTWRITEBYTECODE':'1'}
    check="import demucs,stable_whisper,faster_whisper,torch,librosa,json; from demucs.pretrained import get_model; m=get_model('htdemucs'); print(json.dumps({'imports_ok':True,'demucs_loaded':True,'torch':torch.__version__}))"
    measured=json.loads(subprocess.check_output([str(python),'-c',check],env=environment,timeout=120))
    report={'ready':True,'execution_location':'openai_cloud','executable':str(python),'root':str(ROOT),
        'models':manifest['pins'],'model_files_verified':True,'checks':measured}
    (OUTPUT/'environment.json').write_text(json.dumps(report,indent=2)); print(json.dumps(report))

if __name__=='__main__':
    try: main()
    except Exception as error:
        OUTPUT.mkdir(exist_ok=True)
        (OUTPUT/'environment.json').write_text(json.dumps({'ready':False,'error':str(error)}))
        print(json.dumps({'ready':False,'error':str(error)})); raise
