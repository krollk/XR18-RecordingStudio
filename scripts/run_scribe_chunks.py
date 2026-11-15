"""Bounded excerpt recovery for long-song alignment failures, entirely cloud inference."""
import asyncio
import fcntl
import json
import subprocess
import aiohttp
import song_replicate_trial as t
from run_replicate_short import stage
from replicate_connection import read_token

async def main():
    gate=json.loads((t.FOLDER/'scribe-acoustic-quality.json').read_text())
    if not gate['short_gate_passed']:raise ValueError('Short gate did not pass')
    duration=json.loads((t.FOLDER/'scribe-full-input.json').read_text())['duration_seconds']
    regions=[(float(start),min(start+70.,duration)) for start in range(0,361,60)]
    results=[]
    with (t.FOLDER/'controller.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        async with aiohttp.ClientSession(headers={'Authorization':'Bearer '+read_token()},
            timeout=aiohttp.ClientTimeout(total=90,connect=15),trust_env=False) as s:
            semaphore=asyncio.Semaphore(2)
            async def region(start,end):
                async with semaphore:
                    if start==0:
                        return {'start':0.,'end':70.,'primary':json.loads((t.FOLDER/'scribe-short-vocals.json').read_text())['output']['words'],
                            'acoustic':json.loads((t.FOLDER/'scribe-short-acoustic-align.json').read_text())['output']['wordstamps'],
                            'stage':'scribe-short-vocals','cached':True}
                    path=t.FOLDER/('lyric-chunk-'+str(int(start))+'.mp3')
                    if not path.exists():
                        subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y','-ss',str(start),
                            '-i',str(t.FOLDER/'scribe-full-vocals.mp3'),'-t',str(end-start),
                            '-c:a','libmp3lame','-b:a','192k',str(path)],check=True)
                    f=await t.upload(s,path)
                    name='scribe-chunk-'+str(int(start))
                    await t.predict(s,{'stage':name,'model':'scribe','hardware':'audio-minutes',
                        'audio_seconds':end-start,'deadline_seconds':180,
                        'input':{'audio':f['urls']['get'],'language_code':'en','timestamps_granularity':'word',
                            'tag_audio_events':False,'no_verbatim':False,'diarize':False,'temperature':0,'seed':42}})
                    result=json.loads((t.FOLDER/(name+'.json')).read_text())
                    if result['status']!='succeeded':raise ValueError('Excerpt transcription failed')
                    words=[w for w in (result['output'].get('words') or []) if w['type']=='word']
                    if not words:
                        return {'start':start,'end':end,'primary':[],'acoustic':[],
                                'align_status':'skipped_no_recognized_words','stage':name}
                    await t.predict(s,{'stage':name+'-align','model':'crosscheck','hardware':'cpu',
                        'deadline_seconds':180,'input':{'audio_file':f['urls']['get'],
                            'transcript':' '.join(w['text'] for w in words),'show_probabilities':True}})
                    align=json.loads((t.FOLDER/(name+'-align.json')).read_text())
                    return {'start':start,'end':end,'primary':words,
                        'acoustic':(align.get('output') or {}).get('wordstamps',[]),
                        'align_status':align['status'],'stage':name}
            results=await asyncio.gather(*(region(a,b) for a,b in regions))
            # A second recognizer supplies text-consensus evidence, never prompted with lyrics.
            f=await t.upload(s,t.FOLDER/'scribe-full-vocals.mp3')
            await stage(s,'transcribe','scribe-full-whisperx',{'audio_file':f['urls']['get'],
                'language':'en','align_output':True,'diarization':False,'temperature':0},180)
    primary=[];acoustic=[]
    for i,c in enumerate(results):
        low=0. if i==0 else c['start']+5
        high=duration+.1 if i==len(results)-1 else c['start']+65
        for destination,key in ((primary,'primary'),(acoustic,'acoustic')):
            for w in c[key]:
                if key=='primary' and w.get('type')!='word':continue
                w={**w,'start':w['start']+c['start'],'end':w['end']+c['start'],'evidence_region':c['stage']}
                if low<=(w['start']+w['end'])/2<high:destination.append(w)
    primary.sort(key=lambda w:w['start']);acoustic.sort(key=lambda w:w['start'])
    t.save(t.FOLDER/'scribe-full-chunked.json',{'status':'succeeded','derived':True,
        'method':'Seven overlapping audio excerpts; midpoint ownership; no timestamp interpolation',
        'output':{'duration_seconds':duration,'words':primary,'text':' '.join(w['text'] for w in primary)}})
    t.save(t.FOLDER/'scribe-full-chunked-align.json',{'status':'succeeded','derived':True,'output':{'wordstamps':acoustic}})
    t.save(t.FOLDER/'scribe-chunk-regions.json',{'regions':[{k:v for k,v in c.items() if k not in ('primary','acoustic')} for c in results]})
    job=json.loads(t.JOB.read_text());job.update(status='ready',message='Cloud excerpt recovery finished; final line checks pending. Chords preserved.')
    t.save(t.JOB,job)
    print('Full-song excerpt recovery outputs saved.')

if __name__=='__main__':asyncio.run(main())
