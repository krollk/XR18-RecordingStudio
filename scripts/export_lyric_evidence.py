"""Export non-secret model evidence; do not include credentials or raw audio."""
import json
import os
from pathlib import Path
import tarfile
import song_replicate_trial as t

target=Path('/home/xradmin/lyric-evidence.tar.gz')
with tarfile.open(target,'w:gz') as tar:
    for pattern in ('scribe-*.json','qwen-*.json','context-input.json','specialist-context-whisperx.json'):
        for p in sorted(t.FOLDER.glob(pattern)): tar.add(p,arcname=p.name)
os.chmod(target,0o600);os.chown(target,1000,1000)
job=json.loads(t.JOB.read_text())
print(json.dumps({'status':job['status'],'last_results':[{
    k:r.get(k) for k in ('stage','status','prediction_id','usage_priced_usd','cost_guard_usd')
    } for r in job['results'][-4:]],
    'remaining_guard_usd':5-job['budget']['compute_reserve_usd']-sum(r.get('cost_guard_usd',0) for r in job['results'])}))
