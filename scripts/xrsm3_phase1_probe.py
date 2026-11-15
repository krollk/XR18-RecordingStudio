"""Read-only Pi reference/decode audit; does not open PCM or change mixer state."""
import hashlib
import json
from pathlib import Path
import subprocess
from urllib.request import Request, urlopen

def api(name, payload=None):
    request = Request('http://127.0.0.1:8080/api/' + name,
                      None if payload is None else json.dumps(payload).encode(),
                      {'Content-Type': 'application/json', 'X-Studio-Client': '1'})
    with urlopen(request, timeout=10) as response:
        return json.load(response)

before = api('status')
assert before['state'] == 'idle' and not before['armed'], 'Pi must be idle and disarmed'
report = {'release': before['appliance']['current'], 'state_before': before['state'],
          'sample_rate': before['sample_rate'], 'references': [], 'songs': []}
for folder in (Path('/home/xradmin/reference-url-preflight'),
               Path('/home/xradmin/song-audio-worker/jobs/sympathy-20261112')):
    audio = folder / 'reference.webm'
    manifest = json.loads((folder / 'reference-manifest.json').read_text())
    digest = hashlib.sha256(audio.read_bytes()).hexdigest()
    result = subprocess.run(['ffmpeg', '-hide_banner', '-nostdin', '-benchmark',
                             '-i', str(audio), '-ar', '48000', '-ac', '2', '-f', 'null', '-'],
                            capture_output=True, text=True, timeout=30)
    report['references'].append({'path': str(audio), 'sha256': digest,
        'manifest_hash_matches': digest == manifest.get('audio_sha256'),
        'manifest': manifest, 'decode_exit': result.returncode,
        'decode_log': result.stderr})
for song in api('songs', {'action': 'read'})['songs']:
    source = song.get('source_map') or {}
    quality = source.get('audio_quality') or song.get('audio_quality') or {}
    report['songs'].append({'id': song['id'], 'title': song['title'],
        'source_keys': list(source), 'quality_keys': list(quality),
        'source_manifest': quality.get('source_manifest'),
        'grid': quality.get('grid'), 'source_clock': quality.get('source_clock'),
        'all_timings_verified': quality.get('all_timings_verified'),
        'calibrated': quality.get('calibrated'),
        'section_count': len((song.get('arrangement') or {}).get('sections', []))})
after = api('status')
report.update(state_after=after['state'], armed_after=after['armed'],
              release_unchanged=report['release'] == after['appliance']['current'])
print(json.dumps(report, indent=2))
