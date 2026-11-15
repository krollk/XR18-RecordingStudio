"""Exercise the production aligner on the Pi without saving songs or restarting."""
import asyncio,fcntl,importlib.util,json,os,pwd,sys,time
from pathlib import Path
sys.path.insert(0,'/home/xradmin/cue-integration-check')
import studio.song_cue as cue
sys.path.insert(0,'/home/xradmin')
spec=importlib.util.spec_from_file_location('transport','/opt/xr18-studio/cloud-analysis/playability_trial.py')
t=importlib.util.module_from_spec(spec);spec.loader.exec_module(t)
ROOT=t.ROOT/'sanctuary-cue-v2/production-check'
class Runner:
    def __init__(self):
        ROOT.mkdir(exist_ok=True);self.folder=ROOT;self.job={'id':'production-cue-check','results':[]};self.deadline=time.monotonic()+115;self.events=[]
    def remaining(self):return max(0,self.deadline-time.monotonic())
    def save(self,message):
        self.events.append({'seconds':115-self.remaining(),'message':message});t.save(ROOT/'activity.json',self.events)
        print(message,flush=True)
async def main(key):
    cue.runtime_token=lambda provider:key
    with (t.ROOT/'controller.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        budget=t.ledger();song=json.loads((t.ROOT/'sanctuary-cue-v2/candidate.json').read_text());manifest=song['audio_quality']['source_manifest']
        reference=Path('/var/lib/xr18-studio/song-cloud-jobs/0667a471-e1cb-4351-a977-44bed221ed90/reference/reference.webm')
        runner=Runner();start=time.monotonic();output=await cue.align_song(runner,reference,manifest,song,t,budget)
        t.save(ROOT/'output.json',output);t.save(ROOT/'usage.json',runner.job['results'])
        print(json.dumps({'elapsed_seconds':round(time.monotonic()-start,2),'accepted':sum(d['accepted'] for d in output['line_alignments']),
            'total':len(output['line_alignments']),'unresolved':[d['line_number'] for d in output['line_alignments'] if not d['accepted']],
            'remaining_guard_usd':budget['limit_usd']-t.committed(budget),'song_mutated':False}))
if __name__=='__main__':
    from elevenlabs_connection import read_token
    key=read_token();u=pwd.getpwnam('xr18-studio');os.setgroups([]);os.setgid(u.pw_gid);os.setuid(u.pw_uid);os.umask(0o077)
    asyncio.run(main(key))
