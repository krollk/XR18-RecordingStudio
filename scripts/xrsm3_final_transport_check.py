"""Exercise retained songs on installed engine, silently, without saving edits."""
import hashlib,json,time,sys
from pathlib import Path
from urllib.request import Request,urlopen
ROOT=Path('/home/xradmin/xrsm-3/final-acceptance')
def api(path='songs',**payload):
    return json.load(urlopen(Request('http://127.0.0.1:8080/api/'+path,
        json.dumps(payload).encode() if payload else None,
        {'Content-Type':'application/json','X-Studio-Client':'1'}),timeout=180))
def position():
    for _ in range(100):
        p=api(action='reference-position')['position']
        if p and not p['pending']:return p
        time.sleep(.05)
    raise AssertionError('Position unavailable')
def hashes():
    return {str(p):hashlib.sha256(p.read_bytes()).hexdigest()
        for p in Path('/mnt/xr18/recordings/.song-references').glob('*/map-*.json')}
report={'checks':[]};run=None
before=api('status');assert before['state']=='idle' and not before['armed'] and not before['active']
songs=api(action='read')['songs'];original=hashes()
try:
    for title in (sys.argv[1:] or ['Whiskey In The Jar','Sympathy for the Devil']):
        song=next(s for s in songs if s['title']==title)
        saved=api(action='reference-status',song=song)['saved_alignment']
        run=api(action='reference-start',song=song,accept_unverified=True,
            options={'reference':True,'click':True,'voice':True,'count_in':'4','reference_volume':1e-12,'click_volume':0,'voice_volume':0})['run_id']
        time.sleep(.7)
        initial=position();assert initial['count_in']['bars']==4
        api(action='reference-pause',run_id=run);held=position();time.sleep(.3);assert position()['seconds']==held['seconds']
        api(action='reference-resume',run_id=run)
        for _ in range(200):
            current=position()
            if not current['count_in']:break
            time.sleep(.05)
        assert current['anchor']['section_id']==song['arrangement']['sections'][0]['id'] and current['anchor']['bar']==1
        report.setdefault('count_in_checks',[]).append({'song':title,'initial':initial,'first_section':current})
        status=api(action='reference-status',song=song);anchors=status['anchors']
        assert status['alignment']==saved
        for index in (8,len(anchors)//2,4,len(anchors)-12):
            api(action='reference-pause',run_id=run);p=position();time.sleep(.3)
            assert p['paused'] and position()['seconds']==p['seconds']
            target=anchors[index];api(action='reference-seek',run_id=run,**target);p=position()
            assert p['paused'] and abs(p['seconds']-target['seconds'])<=1/48000
            assert all(p['anchor'][k]==target[k] for k in ('section_id','bar','beat'))
            api(action='reference-resume',run_id=run);time.sleep(.7);q=position()
            assert not q['paused'] and q['seconds']>p['seconds']
            state=api('status');assert state['state']=='songs' and not state['engine'].get('error')
            report['checks'].append({'song':title,'target':target,'resumed_seconds':q['seconds'],'xruns':state['engine']['xruns']})
        for levels in ({'reference_volume':1e-12,'click_volume':0,'voice_volume':0},{'reference_volume':0,'click_volume':1e-12,'voice_volume':1e-12}):
            previous=position()
            api(action='reference-mix',run_id=run,options=levels)
            time.sleep(.2)
            assert position()['seconds']>previous['seconds']
            assert api(action='reference-status',song=song)['live_options'].items() >= levels.items()
        report.setdefault('live_mix',[]).append({'song':title,'passed':True,'audible':False})
        for enabled in (False,True):
            api(action='reference-mix',run_id=run,options={'reference':enabled})
            assert api(action='reference-status',song=song)['alignment']==saved
        api(action='reference-align',run_id=run,delta_seconds=.01)
        api(action='reference-revert-alignment',run_id=run)
        assert api(action='reference-status',song=song)['alignment']==saved
        api(action='reference-stop',run_id=run);run=None
        assert api(action='reference-status',song=song)['saved_alignment']==saved
    report['passed']=True
except Exception as e:
    report['error']=repr(e)
    raise
finally:
    if run:
        state=api('status')
        if state['state']=='songs' and state.get('songs',{} ) and state['songs'].get('run_id')==run:api(action='reference-stop',run_id=run)
    report['songs_unchanged']=api(action='read')['songs']==songs
    report['maps_and_alignment_files_unchanged']=hashes()==original
    state=api('status');report['final']={k:state[k] for k in ('state','error','click_return_active','stereo_return_active')}
    (ROOT/'real-song-transport-report.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report),flush=True)





