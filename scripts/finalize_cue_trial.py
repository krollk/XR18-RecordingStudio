"""Prepare then revision-check a lyric-only correction and retain its full audit."""
import asyncio,copy,fcntl,hashlib,json,math,os,sys,zipfile
from datetime import datetime,timezone
from pathlib import Path
from urllib.request import Request,urlopen
sys.path.insert(0,'/opt/xr18-studio/current')
from studio.song_playability import grid_from,bar_position
from song_cue_alignment_trial import account,free_only
import aiohttp
ROOT=Path('/var/lib/xr18-studio/song-playability/20261112')
TRIAL=ROOT/'sanctuary-cue-v1'
JOB=Path('/var/lib/xr18-studio/song-cloud-jobs/75751bbd-52da-44b6-ae49-4ea06d176d40')
SONG='e5477aa8ab574aa2b117909dccf166e0'
BASELINE='1d9b80e321ac960533eda9da54f9f5ff2f1a9bbf11af489b70dba5594cccf17e'
def read(p):return json.loads(p.read_text())
def digest(v):return hashlib.sha256(json.dumps(v,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def save(p,v):
    owner=p.stat() if p.exists() else p.parent.stat()
    tmp=p.with_suffix('.pending');tmp.write_text(json.dumps(v,indent=2,ensure_ascii=False))
    tmp.chmod(0o600);os.chown(tmp,owner.st_uid,owner.st_gid);tmp.replace(p)
def api(path,payload):
    with urlopen(Request('http://127.0.0.1:8080/api/'+path,json.dumps(payload).encode(),
        {'Content-Type':'application/json','X-Studio-Client':'1'}),timeout=20) as response:return json.load(response)
def chord_data(song):return [s['chords'] for s in song['arrangement']['sections']]
def clean_notes(notes):
    return [n for n in notes if '37/52' not in n and not n.startswith('Fewer than 80%')]
async def reconcile():
    sys.path.insert(0,'/home/xradmin')
    from elevenlabs_connection import read_token
    async with aiohttp.ClientSession(headers={'xi-api-key':read_token()},
        timeout=aiohttp.ClientTimeout(total=15),trust_env=False) as session:
        state=await account(session);free_only(state,0);return state
def export(report,song):
    target=Path('/home/xradmin/sanctuary-cue-final.zip')
    with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('result.json',json.dumps(report,indent=2))
        z.writestr('saved-draft.json',json.dumps(song,indent=2,ensure_ascii=False))
        z.writestr('research-log.json',json.dumps(api('openai/research-log',{'job_id':JOB.name}),indent=2,ensure_ascii=False))
        for p in TRIAL.rglob('*.json'):z.write(p,'trial/'+str(p.relative_to(TRIAL)))
    os.chown(target,1000,1000);target.chmod(0o600)
def main():
    with (ROOT/'controller.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        library=api('songs',{'action':'read'});original=next(s for s in library['songs'] if s['id']==SONG)
        if sys.argv[1]=='prepare':
            assert digest(original['arrangement'])==BASELINE,'Saved arrangement changed; no overwrite.'
            decisions=read(TRIAL/'decisions.json');accepted={r['line_number']:r for r in decisions if r['accepted']}
            assert len(accepted)==10
            evidence=read(JOB/'music-playability-evidence.json')
            grid,_=grid_from(evidence['structure'],original['duration_seconds'],original['meter'])
            song=copy.deepcopy(original)
            for section in song['arrangement']['sections']:
                for row in section['lyrics']:
                    d=accepted.get(row['line_number'])
                    if not d:continue
                    pos=bar_position(grid,d['start_seconds']);assert pos is not None
                    row.update(start_seconds=d['start_seconds'],end_seconds=d['end_seconds'],
                        start_bar=math.floor(pos)+1,start_beat=1+(pos%1)*4,cue_bar=None)
            quality=song['audio_quality'];decisions_by={r['line_number']:r for r in decisions}
            for row in quality['lyrics']:
                d=decisions_by.get(row['line_number'])
                if not d:continue
                row['cue_alignment']=d
                if d['accepted']:
                    row.update(status='audio_estimate',start_seconds=d['start_seconds'],end_seconds=d['end_seconds'],
                        timing_provider='ElevenLabs Cue forced alignment',source_delta_seconds=round(d['start_seconds']-row['source_start_seconds'],3))
            accepted_total=sum(r['status']=='audio_estimate' for r in quality['lyrics']);assert accepted_total==47
            message='Cue follow-up: 10 of 15 unresolved lyric cues gained stable cloud phrase estimates; 47/52 now have audio estimates. Five retain source timings. Repeated phrases, a crop-edge vocalisation and an unstable fade ending remain for review. This is not independently measured accuracy. All 119 chord events are unchanged.'
            details=['Lyric line '+str(d['line_number'])+': '+' '.join(dict.fromkeys(d['reasons'])) for d in decisions if not d['accepted']]
            song['verification_notes']=clean_notes(song.get('verification_notes',[]))+[message]+details
            quality['issues']=clean_notes(quality.get('issues',[]))+[message]+details
            quality.update(status='needs_review',all_timings_verified=False,calibrated=False)
            quality.setdefault('methods',[]).append('Source-first ElevenLabs Cue forced alignment; paired window stability checks')
            assert chord_data(song)==chord_data(original)
            # Only accepted lyric rows and explicit review metadata may differ.
            stripped=copy.deepcopy(song)
            stripped['audio_quality']=original['audio_quality'];stripped['verification_notes']=original['verification_notes']
            for a,b in zip(stripped['arrangement']['sections'],original['arrangement']['sections']):a['lyrics']=b['lyrics']
            assert stripped==original
            checked=api('songs',{'action':'import','document':{'version':1,'songs':[song]}})
            assert checked['songs'][0]==song
            state=asyncio.run(reconcile());before=read(TRIAL/'account-preflight.json')
            budget=read(ROOT/'budget.json');usage=[r for r in budget['results'] if r['stage'].startswith('sanctuary-cue-v1/')]
            report={'recorded_at':datetime.now(timezone.utc).isoformat(),'kind':'post_run_cue_alignment',
                'message':message,'new_accepted_cues':10,'total_audio_estimates':47,'total_saved_cues':52,
                'unresolved_ids':[d['line_number'] for d in decisions if not d['accepted']],
                'decisions':decisions,'chord_events_preserved':119,'chords_sha256':digest(chord_data(song)),
                'maximum_accepted_onset_repeatability_seconds':max(d['onset_difference_seconds'] for d in accepted.values()),
                'calibrated_accuracy':False,'all_timings_verified':False,'full_song_response_seconds':next(r['wall_seconds'] for r in usage if r['stage'].endswith('/full')),
                'alignment_requests':len(usage),'successful_alignment_responses':sum(r['status']=='succeeded' for r in usage),
                'incremental_charge_usd':0.0,'included_credits_used':state['character_count']-before['character_count'],
                'account_after':state,'remaining_safe_budget_usd':budget['limit_usd']-budget['prior_guard_usd']-sum(r['cost_guard_usd'] for r in budget['results']),
                'cost_note':'Free allowance and zero overage confirmed. Credit counters update late; the aggregate is observed, per-request zero deltas are not zero consumption.',
                'local_models':False,'manual_uploads':False,'production_default_changed':False,'service_restart':False,
                'failure_causes':[
                    'Initial client read returned only the first HTTP chunk; full streamed response reading is now regression-tested.',
                    'Full-song alignment drifted over repeated phrases and produced positive but collapsed one-millisecond word slots.',
                    'An allowance check returned HTTP 429 before the next model submission; allowance checks are now cached for 30 seconds.',
                    'Source repetition/vocalisation mismatches remain possible. Stable timestamps alone do not establish which words were sung.'],
                'library_count':len(library['songs']),'candidate_sha256':digest(song),'baseline_song_sha256':digest(original)}
            quality['cue_alignment']={k:v for k,v in report.items() if k not in ('candidate_sha256','baseline_song_sha256','decisions','account_after')}
            report['candidate_sha256']=digest(song)
            save(TRIAL/'library-before-cue.json',library);save(TRIAL/'candidate.json',song);save(TRIAL/'result.json',report)
            export(report,song);print(json.dumps({k:v for k,v in report.items() if k not in ('decisions','account_after')},indent=2))
        elif sys.argv[1]=='commit':
            report=read(TRIAL/'result.json');song=read(TRIAL/'candidate.json')
            assert digest(song)==sys.argv[2]==report['candidate_sha256']
            assert digest(original)==report['baseline_song_sha256'],'User edited song; no overwrite.'
            before=copy.deepcopy(library['songs'])
            library['songs']=[song if s['id']==SONG else s for s in library['songs']]
            saved=api('songs',{'action':'save','revision':library['revision'],'songs':library['songs']})
            assert saved['songs']==library['songs']
            assert all(a==b for a,b in zip(before,saved['songs']) if a['id']!=SONG)
            assert chord_data(original)==chord_data(song)
            report['saved']=True;report['saved_revision']=saved['revision'];save(TRIAL/'result.json',report)
            job=read(JOB/'job.json');job['song']=song;job['quality']=song['audio_quality']
            job['post_run_diagnostics']=[r for r in job.get('post_run_diagnostics',[]) if r.get('kind')!='post_run_cue_alignment']+[report]
            job['message']=report['message'];job['status']='incomplete'
            save(JOB/'music-cue-alignment.json',{'report':report,'activity':read(TRIAL/'activity.json'),
                'usage':[r for r in read(ROOT/'budget.json')['results'] if r['stage'].startswith('sanctuary-cue-v1/')],
                'responses':{p.parent.name:read(p) for p in TRIAL.glob('*/response.json')}})
            for p,value in [('job.json',job),('draft.json',song),('quality-report.json',song['audio_quality'])]:save(JOB/p,value)
            audit=api('openai/research-log',{'job_id':JOB.name});assert 'music-cue-alignment.json' in audit['files']
            export(report,song);print(json.dumps({'saved':True,'new_cues':10,'remaining':5,'chords_unchanged':True,'research_log_verified':True}))
        else:raise ValueError('Expected prepare or commit.')
if __name__=='__main__':main()
