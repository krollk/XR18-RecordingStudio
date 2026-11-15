"""Read-only production inventory; recover actual song assets into an isolated tree."""
import json,sys,tempfile
from pathlib import Path
sys.path.insert(0,'/opt/xr18-studio/current')
from studio.config import Config
from studio.storage import Storage,StudioError
from studio.backups import Backups
from studio.song_reference_store import ReferenceStore
from studio import reference_alignment as alignment,reference_verification as verification

root=Path(tempfile.mkdtemp(prefix='recovery-',dir='/home/xradmin/xrsm-3/final-acceptance'))
storage=Storage(Config(drive=Path('/mnt/xr18'),require_mount=False,reserve_bytes=0))
backup=Backups(storage,Path('/var/lib/xr18-studio'))
files,_=backup.inventory()
files={n:p for n,p in files.items() if n in ('.songs.json','..songs.history.json') or n.startswith('.song-references/')}
before={n:backup.hash_file(p) for n,p in files.items()}
manifest={}
for n,p in files.items():
    manifest[n],_=backup.copy_file(p,root/'snapshot'/n)
(root/'manifest.json').write_text(json.dumps(manifest,indent=2))
for n,p in files.items():
    info,_=backup.copy_file(root/'snapshot'/n,root/'restored'/'recordings'/n)
    assert info==manifest[n]
restored=Storage(Config(drive=root/'restored',require_mount=False,reserve_bytes=0))
store=ReferenceStore(restored,root/'empty-cache')
original=ReferenceStore(storage,Path('/var/lib/xr18-studio'))
songs=json.loads((restored.root/'.songs.json').read_text())['songs']
report={'method':'actual backup inventory and verified copy, manual isolated reference restore; not configured external backup','root':str(root),'files':len(files),'songs':[]}
for song in songs:
    if not song.get('audio_quality',{}).get('source_manifest',{}).get('audio_sha256'):continue
    state=store.status(song)
    if state['asset']!='retained':continue
    folder,asset=store.asset(song)
    assert backup.hash_file(folder/'reference.webm')==asset['audio_sha256']
    store.retain(song)
    a=alignment.load(store,song,state)[0];v=verification.status(store,song,state)
    assert a==alignment.load(original,song,original.status(song))[0]
    assert v==verification.status(original,song,original.status(song))
    audio=folder/'reference.webm';held=folder/'reference.held';audio.rename(held)
    try:
        assert store.status(song)['asset']=='missing'
        try:store.retain(song)
        except StudioError as e:assert e.status==404
        else:raise AssertionError('Missing source silently replaced')
    finally:held.rename(audio)
    assert store.status(song)['asset']=='retained'
    report['songs'].append({'title':song['title'],'alignment':a,'checked':len(v['sections']),'total':len(song['arrangement']['sections']),'unchecked':[s['name'] for s in song['arrangement']['sections'] if s['id'] not in v['sections']],'recovered':True})
assert before=={n:backup.hash_file(p) for n,p in files.items()}
report.update(passed=True,production_files_unchanged=True)
(root.parent/'recovery-report.json').write_text(json.dumps(report,indent=2))
print(json.dumps(report),flush=True)

