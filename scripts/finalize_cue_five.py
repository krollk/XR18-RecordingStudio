"""Prepare/commit five line-onset corrections; keep words and all chords."""
import copy,fcntl,hashlib,json,math,os,sys,zipfile
from pathlib import Path
from urllib.request import Request,urlopen
sys.path.insert(0,'/home/xradmin/cue-integration-check')
from studio.song_cue import pair_decision,VERSION
from studio.song_playability import grid_from,bar_position,norm
ROOT=Path('/var/lib/xr18-studio/song-playability/20261112')
ONE=ROOT/'sanctuary-cue-v1';TWO=ROOT/'sanctuary-cue-v2'
JOB=Path('/var/lib/xr18-studio/song-cloud-jobs/75751bbd-52da-44b6-ae49-4ea06d176d40')
ID='e5477aa8ab574aa2b117909dccf166e0'
def read(p):return json.loads(p.read_text())
def digest(v):return hashlib.sha256(json.dumps(v,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def save(p,v):
    owner=p.stat() if p.exists() else p.parent.stat();tmp=p.with_suffix('.pending')
    tmp.write_text(json.dumps(v,indent=2,ensure_ascii=False));tmp.chmod(0o600);os.chown(tmp,owner.st_uid,owner.st_gid);tmp.replace(p)
def api(path,data):
    with urlopen(Request('http://127.0.0.1:8080/api/'+path,json.dumps(data).encode(),{'Content-Type':'application/json','X-Studio-Client':'1'}),timeout=25) as r:return json.load(r)
def export(song,result):
    target=Path('/home/xradmin/cue-five-result.zip')
    with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('saved-draft.json',json.dumps(song,indent=2,ensure_ascii=False));z.writestr('result.json',json.dumps(result,indent=2))
        z.writestr('research-log.json',json.dumps(api('openai/research-log',{'job_id':JOB.name}),ensure_ascii=False))
        for p in TWO.rglob('*.json'):z.write(p,'evidence/'+str(p.relative_to(TWO)))
    target.chmod(0o600);os.chown(target,1000,1000)
def main():
    with (ROOT/'controller.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        library=api('songs',{'action':'read'});original=next(s for s in library['songs'] if s['id']==ID)
        if sys.argv[1]=='prepare':
            assert digest(original)=='beb5cece6b7f7ecc6d5d6a1318ebedf8b544fb8036a365886bbd2a1d46b1da24','User changed the saved draft; no overwrite.'
            song=copy.deepcopy(original);rows={r['line_number']:r for s in song['arrangement']['sections'] for r in s['lyrics']};decisions=[]
            for n,name in [(31,'repeat2-31'),(35,'repeat3-35'),(39,'vowel-39'),(46,'repeat2-46'),(52,'line-52')]:
                if n==52:
                    a=read(ONE/'line-52-quality.json')['lines'][0];b=read(ONE/'line-52-check-quality.json')['lines'][0]
                    ia=read(ONE/'line-52/input.json');ib=read(ONE/'line-52-check/input.json')
                    bounds=lambda i:(i['offset_seconds'],i['offset_seconds']+i['duration_seconds'])
                else:
                    a=read(TWO/name/'quality.json')['lines'][0];b=read(TWO/(name+'-check')/'quality.json')['lines'][0]
                    ia=read(TWO/name/'input.json');ib=read(TWO/(name+'-check')/'input.json');bounds=lambda i:(i['start'],i['end'])
                d=pair_decision(rows[n],a,b,bounds(ia),bounds(ib),n!=52);assert d['accepted'];decisions.append(d)
            evidence=read(JOB/'music-playability-evidence.json');grid,_=grid_from(evidence['structure'],song['duration_seconds'],song['meter'])
            for d in decisions:
                row=rows[d['line_number']];pos=bar_position(grid,d['start_seconds'])
                row.update(start_seconds=d['start_seconds'],end_seconds=d['end_seconds'],start_bar=math.floor(pos)+1,start_beat=1+(pos%1)*4,cue_bar=None)
            # Remove only audio-added fragments contained in an aligned source
            # phrase at the same occurrence; retain every published lyric row.
            removed=[]
            for section in song['arrangement']['sections']:
                kept=[]
                for row in section['lyrics']:
                    duplicate=False
                    if row.get('timing_origin'):
                        part=norm(row['text'])
                        for other in rows.values():
                            whole=norm(other['text'])
                            if other.get('timing_origin') or not isinstance(other.get('end_seconds'),(int,float)):continue
                            if len(part)>=len(whole) or abs(row['start_seconds']-other['start_seconds'])>.3:continue
                            if row.get('end_seconds',float('inf'))>other['end_seconds']+.3:continue
                            if any(whole[i:i+len(part)]==part for i in range(len(whole)-len(part)+1)):duplicate=True;break
                    if duplicate:removed.append(row['line_number'])
                    else:kept.append(row)
                section['lyrics']=kept
            assert removed==[32,34,47]
            quality=song['audio_quality'];quality['lyrics']=[r for r in quality['lyrics'] if r['line_number'] not in removed]
            for row in quality['lyrics']:
                d=next((d for d in decisions if d['line_number']==row['line_number']),None)
                if d:row.update(status='audio_estimate',start_seconds=d['start_seconds'],end_seconds=d['end_seconds'],
                    scope=d['scope'],alignment_evidence=d,timing_provider='ElevenLabs Cue source-text hypotheses',word_timings_verified=False)
            note='Cue source-first integration: all 49 distinct lyric cue starts now have cloud estimates. Five remaining starts were corrected; three duplicated audio-added fragments were removed. Displayed source lyrics and all 119 chords are preserved. The last cue has no measured ending and holds to the song end. Word-level accuracy and chord labels remain uncalibrated estimates.'
            def notes(items):return [n for n in items if not any(s in n for s in ('37/52','47/52','Five retain','Fewer than 80%','Lyric line 31:','Lyric line 35:','Lyric line 39:','Lyric line 46:','Lyric line 52:'))]
            quality['issues']=notes(quality['issues'])+[note];song['verification_notes']=notes(song['verification_notes'])+[note]
            quality.update(status='estimated',all_timings_verified=False,calibrated=False,lyric_candidate_accepted=True)
            quality['cue_alignment_followup']={'decisions':decisions,'removed_duplicate_ids':removed,'displayed_source_text_unchanged':True}
            chords=lambda s:[x['chords'] for x in s['arrangement']['sections']]
            assert chords(song)==chords(original)
            assert sum(len(s['lyrics']) for s in song['arrangement']['sections'])==49
            assert all(r['status']=='audio_estimate' for r in quality['lyrics'])
            checked=api('songs',{'action':'import','document':{'version':1,'songs':[song]}});assert checked['songs'][0]==song
            result={'message':note,'decisions':decisions,'removed_duplicate_ids':removed,'cue_count':49,'chords':119,
                'candidate_sha256':digest(song),'baseline_sha256':digest(original),'saved':False,'version':VERSION}
            save(TWO/'candidate.json',song);save(TWO/'final-result.json',result);save(TWO/'library-before.json',library)
            export(song,result);print(json.dumps(result))
        elif sys.argv[1]=='commit':
            result=read(TWO/'final-result.json');song=read(TWO/'candidate.json')
            assert digest(song)==sys.argv[2]==result['candidate_sha256'] and digest(original)==result['baseline_sha256']
            before=copy.deepcopy(library['songs']);library['songs']=[song if s['id']==ID else s for s in library['songs']]
            saved=api('songs',{'action':'save','revision':library['revision'],'songs':library['songs']});assert saved['songs']==library['songs']
            assert all(a==b for a,b in zip(before,saved['songs']) if a['id']!=ID)
            result['saved']=True;save(TWO/'final-result.json',result)
            job=read(JOB/'job.json');job.update(song=song,quality=song['audio_quality'],status='ready',message=result['message'])
            job.setdefault('post_run_diagnostics',[]).append({'kind':'cue_five_followup',**result})
            for name,v in [('job.json',job),('draft.json',song),('quality-report.json',song['audio_quality']),('music-cue-five.json',result)]:save(JOB/name,v)
            manifest=song['audio_quality']['source_manifest'];cache=ROOT/manifest['audio_sha256'][:24]/'cue-verified-playable.json'
            save(cache,{'version':VERSION,'audio_sha256':manifest['audio_sha256'],'song':song,'repair':result})
            export(song,result);print(json.dumps({'saved':True,'distinct_lyric_cues':49,'chords_unchanged':True,'automatic_research_cache_saved':True}))
if __name__=='__main__':main()
