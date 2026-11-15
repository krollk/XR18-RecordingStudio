"""Run with renewed sudo; retain only audio/manifests, never credentials."""
import hashlib, json, shutil, sys, asyncio
from pathlib import Path
from urllib.request import Request, urlopen
sys.path.insert(0, '/opt/xr18-studio/current')
from studio.song_reference import retrieve

root = Path('/home/xradmin/xrsm-3/baselines')
root.mkdir(parents=True, exist_ok=True)
req = Request('http://127.0.0.1:8080/api/songs', b'{"action":"read"}',
              {'Content-Type':'application/json','X-Studio-Client':'1'})
library = json.load(urlopen(req))
candidates = {}
for directory in ('song-cloud-jobs','song-local-jobs','song-playability','song-agent-jobs'):
    for path in (Path('/var/lib/xr18-studio')/directory).rglob('reference.webm'):
        candidates.setdefault(hashlib.sha256(path.read_bytes()).hexdigest(), path)
for path in Path('/home/xradmin').glob('*/reference.webm'):
    candidates.setdefault(hashlib.sha256(path.read_bytes()).hexdigest(), path)
report = []
async def main():
    for song in library['songs']:
        manifest = (song.get('audio_quality') or {}).get('source_manifest')
        if not manifest:
            report.append({'title':song['title'],'status':'no_saved_reference_identity'})
            continue
        expected = manifest['audio_sha256']
        source = candidates.get(expected)
        target = root / expected
        target.mkdir(exist_ok=True)
        status = 'retained_exact_original'
        if source:
            dest = target/'reference.webm'
            if not dest.exists(): shutil.copyfile(source, dest)
        else:
            dest, fetched = await retrieve(manifest, target)
            status = 'redownloaded_exact' if fetched['audio_sha256']==expected else 'new_baseline_hash_mismatch'
            manifest = fetched
            if fetched['audio_sha256'] != expected:
                actual_target = root / fetched['audio_sha256']
                actual_target.mkdir(exist_ok=True)
                actual_dest = actual_target/'reference.webm'
                if actual_dest.exists():
                    assert hashlib.sha256(actual_dest.read_bytes()).hexdigest() == fetched['audio_sha256']
                else:
                    shutil.copyfile(dest, actual_dest)
                target, dest = actual_target, actual_dest
        actual = hashlib.sha256(dest.read_bytes()).hexdigest()
        assert actual == manifest['audio_sha256']
        (target/'reference-manifest.json').write_text(json.dumps(manifest,indent=2))
        report.append({'title':song['title'],'status':status,'expected_sha256':expected,
                       'actual_sha256':actual,'path':str(dest),'source':str(source) if source else None})
    (root.parent/'baseline-report.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))
asyncio.run(main())
