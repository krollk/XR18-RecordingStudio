"""Read-only, non-secret release baseline for the targeted installer."""
import hashlib,json
from pathlib import Path
names=['ai_settings.py','music_provider.py','provider_credentials.py','song_forced_quality.py','song_cue.py','song_playability.py','song_research_audit.py']
active=Path('/opt/xr18-studio/current').resolve()
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None
print(json.dumps({'release':active.name,'backend':{n:sha(active/'studio'/n) for n in names},
    'cloud_playability':sha(Path('/opt/xr18-studio/cloud-analysis/cloud_playability.py')),'engine':sha(active/'xr18-engine')}))
