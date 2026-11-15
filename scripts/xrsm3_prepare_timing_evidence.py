"""Export only timing evidence and current songs; never provider credentials."""
import json, hashlib
from pathlib import Path
from urllib.request import Request,urlopen

root=Path('/home/xradmin/xrsm-3/timing-maps');root.mkdir(exist_ok=True)
request=Request('http://127.0.0.1:8080/api/songs',b'{"action":"read"}',{'Content-Type':'application/json','X-Studio-Client':'1'})
songs=json.load(urlopen(request))['songs'];(root/'songs.json').write_text(json.dumps(songs))
jobs={'Motorcycle Emptiness':'7e0046e2-ed76-4000-aa7c-87c25fe879e7','Sympathy for the Devil':'0f36ef5b-a9ae-460f-b211-478206d90803',
 'Whiskey In The Jar':'f4bba732-dc68-4d8f-8aee-cceef401340c','Hypersonic Missiles':'a069882a-c912-4065-aef7-f7dea2e3f04a'}
for song in songs:
 if song['title'] not in jobs:continue
 key=song['audio_quality']['source_manifest']['audio_sha256'];folder=root/key;folder.mkdir(exist_ok=True)
 source=Path('/mnt/xr18/recordings/.song-references')/key/'reference.webm'
 assert hashlib.sha256(source.read_bytes()).hexdigest()==key
 job=Path('/var/lib/xr18-studio/song-cloud-jobs')/jobs[song['title']]
 for name in ('music-playability-evidence.json','music-cloud-measurements.json','reference/reference-manifest.json'):
  path=job/name
  if path.exists():(folder/path.name).write_bytes(path.read_bytes())
 print(song['title'],key)
 for path in folder.glob('*.json'):
  value=json.loads(path.read_text())
  print(path.name, list(value) if isinstance(value,dict) else type(value).__name__)
