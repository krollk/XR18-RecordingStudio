"""Record the completed short trial without changing songs or recordings."""
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile
import urllib.parse
import urllib.request

import song_replicate_trial as trial


def main():
    report = json.loads((trial.FOLDER/'context-quality.json').read_text())
    if report['short_gate_passed']:
        raise ValueError('Successful short trial requires the conditional full-song workflow instead')
    audio_checks = []
    for stage, duration in [('specialist-short-vocals',40),('specialist-context-vocals',70)]:
        result = json.loads((trial.FOLDER/(stage+'.json')).read_text())
        url = result['output']['vocals']
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != 'https' or not (parsed.hostname == 'replicate.delivery' or parsed.hostname.endswith('.replicate.delivery')):
            raise ValueError('Unexpected provider asset host')
        target = trial.FOLDER/(stage+'.wav')
        if not target.exists():
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(url,timeout=60) as response, target.open('wb') as out:
                total=0
                while chunk := response.read(65536):
                    total += len(chunk)
                    if total > 30*1024*1024: raise ValueError('Oversized cloud stem')
                    out.write(chunk)
        value = json.loads(subprocess.check_output(['ffprobe','-v','error','-show_format','-of','json',str(target)],timeout=30))
        measured=float(value['format']['duration'])
        audio_checks.append({'stage':stage,'expected_seconds':duration,'decoded_seconds':measured,
                             'duration_preserved':abs(measured-duration)<.05})
    job = json.loads(trial.JOB.read_text())
    rows = [r for r in job['results'] if r.get('provider')=='replicate']
    summary = {'short_gate_passed':False,'full_song_run':False,'library_modified':False,
        'local_models_run':False,'manual_audio_upload_required':False,
        'inference_calls':len(rows),'all_calls_succeeded':all(r['status']=='succeeded' for r in rows),
        'replicate_usage_priced_usd':sum(r.get('usage_priced_usd',0) for r in rows),
        'prior_openai_usage_priced_usd':sum(r.get('usage_priced_usd',0) for r in job['results'] if r.get('provider')!='replicate'),
        'conservative_shared_guard_usd':sum(r.get('cost_guard_usd',0) for r in job['results']),
        'retained_setup_reserve_usd':job['budget']['compute_reserve_usd'],
        'budget_limit_usd':job['budget']['limit_usd'],'budget_id':job['budget']['id'],
        'remaining_under_guard_usd':job['budget']['limit_usd']-job['budget']['compute_reserve_usd']-sum(r.get('cost_guard_usd',0) for r in job['results']),
        'audio_checks':audio_checks,'quality':report,
        'calls':[{k:r.get(k) for k in ('stage','model','version','prediction_id','predict_time_seconds','usage_priced_usd')} for r in rows]}
    trial.save(trial.FOLDER/'trial-summary.json',summary)
    job.update(status='ready',message='Cloud short test failed lyric checks (3/8); chords passed (10/10). Full song withheld. Library unchanged.')
    job.setdefault('quality',{})['specialist_cloud_short_trial']=report
    trial.save(trial.JOB,job)
    export=Path('/home/xradmin/replicate-trial-evidence.tar.gz')
    with tarfile.open(export,'w:gz') as archive:
        for path in trial.FOLDER.glob('*.json'):
            archive.add(path,arcname=path.name)
    export.chmod(0o644)
    print(json.dumps({k:v for k,v in summary.items() if k not in ('calls','quality')},indent=2))
    print(json.dumps({'engine_sha256':hashlib.sha256(Path('/opt/xr18-studio/current/build/xr18-engine').read_bytes()).hexdigest()})
          if Path('/opt/xr18-studio/current/build/xr18-engine').exists() else '{"engine_path_check":"Use installed engine path"}')


if __name__=='__main__': main()
