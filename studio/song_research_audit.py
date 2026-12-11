"""Credential-free, bounded research evidence exports."""
import json
from pathlib import Path
import re
from datetime import datetime, timezone

SENSITIVE={'authorization','api_key','api-key','xi-api-key','xi_api_key','api_token','token','passphrase','password','cookie','access_token','refresh_token','client_secret'}

def redact(value):
    if isinstance(value,dict):
        return {k:'[REDACTED]' if k.casefold() in SENSITIVE else redact(v) for k,v in value.items()}
    if isinstance(value,list):return [redact(v) for v in value]
    if isinstance(value,str):
        value=re.sub(r'(?:sk-|r8_)[A-Za-z0-9_-]{12,}','[REDACTED]',value)
        return re.sub(r'(?i)Bearer\s+[^\s"\\]+','Bearer [REDACTED]',value)
    return value

def export_job(folder):
    folder=Path(folder)
    names=['job.json','review-input.json','draft.json','quality-report.json','discovery-result.json','discovery-trace.json',
           'discover-song.json','find-album-audio.json','selected-reference.json','audio-candidates.json','activity.json']
    if not (folder/'reference').is_symlink():
        names.append('reference/provider-lookup.json')
    names += [p.name for p in sorted(folder.glob('api-[0-9][0-9][0-9].json'))]
    names += [p.name for p in sorted(folder.glob('music-*.json'))]
    files={};total=0
    for name in dict.fromkeys(names):
        path=folder/name
        if not path.is_file() or path.is_symlink():continue
        total+=path.stat().st_size
        if total>8*1024*1024:raise ValueError('Research log exceeds the export limit.')
        files[name]=redact(json.loads(path.read_text(encoding='utf8')))
    return {'format':'xr18-research-log-v1','job_id':folder.name,
        'exported_at':datetime.now(timezone.utc).isoformat(),
        'notes':['API credentials, cookies and audio bytes are excluded.',
                 'Original provider requests/responses are retained where captured; missing historical events are not reconstructed as observations.'],
        'files':files}
