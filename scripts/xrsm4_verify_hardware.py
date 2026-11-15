"""Installed XRSM-4: muted XR18 USB loopback, live clock and restoration checks."""
import json,time,subprocess,sys,struct,hashlib,wave
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
import numpy as np
sys.path.insert(0,'/opt/xr18-studio/current')
from studio.routing import RoutingClient
from studio.stereo_return import TARGET,identity,write
from studio.mixer import osc_string
ROOT=Path('/home/xradmin/xrsm-4');run=None;capture=None

def api(path='songs',**data):
    return json.load(urlopen(Request('http://127.0.0.1:8080/api/'+path,json.dumps(data).encode() if data else None,{'Content-Type':'application/json','X-Studio-Client':'1'}),timeout=180))
def usb_write(c,values):
    for p,v in values.items():
        c.sock.sendto(osc_string(p)+osc_string(',i')+struct.pack('>i',v),c.peer);time.sleep(.02)
    assert all(c.read(values)[p]==[v] for p,v in values.items())
def maps():
    return {str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in Path('/mnt/xr18/recordings/.song-references').rglob('*.json')}
status=api('status');assert status['state']=='idle' and not status['armed'] and not status['active'] and status['engine_online']
assert not status['click_return_active'] and not status['stereo_return_active'] and not status['soundcheck']['return_available']
saved=api(action='read')['songs'];before_maps=maps()
value={'id':'xrsm4-unsaved-check','title':'XRSM-4 verification','artist':'','recording':'','bpm':180,'key':None,'meter':'4/4','pulse':'dotted','arrangement':{'sections':[
 {'id':'a','name':'Intro','spoken_label':'Intro','bars':2,'bpm':120,'meter':None,'lyrics':[]},
 {'id':'b','name':'Bridge','spoken_label':'Bridge','bars':2,'bpm':240,'meter':'3/4','lyrics':[]},
 {'id':'c','name':'End','spoken_label':'End','bars':2,'bpm':None,'meter':None,'lyrics':[]}], 'cues':[{'id':'cue','section_id':'b','bar':1,'text':'Check'}]}}
report={'release':status['appliance']['current'],'runs':[]};usb={f'/routing/usb/{n}/{field}':v for n in (17,18) for field,v in [('src',n-1),('pos',2)]}
with RoutingClient(status['console']['ip']) as client:
    identity(client,status['console']['device'])
    original={p:v[0] for p,v in client.read(TARGET).items()};original_usb={p:v[0] for p,v in client.read(usb).items()}
    (ROOT/'routing-before.json').write_text(json.dumps({'aux':original,'usb':original_usb},indent=2))
    try:
        quiet=dict(original);quiet.update({'/rtn/aux/mix/lr':0,'/rtn/aux/mix/on':0,'/rtn/aux/preamp/rtntrim':.5})
        for i in range(1,11):quiet[f'/rtn/aux/mix/{i:02d}/level']=0.;quiet[f'/rtn/aux/mix/{i:02d}/grpon']=0
        write(client,quiet);usb_write(client,usb)
        for name,bypass,nudge,preview in [('bypass',True,False,False),('nudge',True,True,False),('restored',False,False,False),('preview',True,False,True)]:
            ready=api(action='prepare',song=value,preview=preview,options={'bypass_section_bpm':bypass,'count_in':'1','voice':preview,'click':not preview,'click_volume':.5,'voice_volume':.5})
            if preview:assert ready['voice_available'],ready
            raw=ROOT/(name+'.raw');log=(ROOT/(name+'-capture.log')).open('w')
            capture=subprocess.Popen(['arecord','-D','hw:XR18','-t','raw','-f','S24_3LE','-r','48000','-c','18','-d','13',str(raw)],stderr=log)
            time.sleep(.5);session=api(action='start',token=ready['token']);run=session['run_id'];assert session['bypass_section_bpm']==bypass
            rows=[];sent=False;deadline=time.monotonic()+11
            while time.monotonic()<deadline:
                state=api('status');assert not state['engine'].get('error'),state['engine']
                p=state['engine'].get('song_position')
                if p:
                    rows.append(p)
                    if nudge and not sent and p['phase']=='song':api(action='nudge',run_id=run,delta=1);sent=True
                    if p['phase']=='completed':break
                time.sleep(.04)
            api(action='stop',run_id=run);run=None
            assert capture.wait(timeout=16)==0;capture=None;log.close()
            assert 'overrun' not in (ROOT/(name+'-capture.log')).read_text().lower()
            data=np.fromfile(raw,dtype=np.uint8).reshape(-1,18,3)[:,16:18,:].astype(np.int32)
            pcm=(data[:,:,0]|data[:,:,1]<<8|data[:,:,2]<<16);pcm=(pcm^(1<<23))-(1<<23)
            with wave.open(str(ROOT/(name+'.wav')),'wb') as out:
                out.setparams((2,3,48000,0,'NONE','not compressed'));out.writeframes(np.fromfile(raw,dtype=np.uint8).reshape(-1,18,3)[:,16:18,:].tobytes())
            raw.unlink();assert np.max(np.abs(pcm))>1000,'No physical loopback audio'
            if not preview:
                active=np.flatnonzero(np.max(np.abs(pcm),axis=1)>5000)
                onsets=active[np.r_[True,np.diff(active)>2000]]
                intervals=np.diff(onsets)/48000
                expected=[60/180,60/181] if nudge else ([60/180] if bypass else [60/120,60/240,60/180])
                assert len(onsets)>=22,(name,len(onsets))
                assert all(min(abs(x-y) for y in expected)<.002 for x in intervals),(name,intervals.tolist())
                assert {r['section_id'] for r in rows if r['phase']=='song'}=={'a','b','c'}
                assert any(r['meter']=='3/4' and r['beats']==3 for r in rows)
                assert any(r['cue']=='Check' for r in rows)
                for r in rows:
                    base=180 if bypass else {'a':120,'b':240,'c':180}[r['section_id']]
                    assert r['bpm']==base+r['offset']
                assert rows[0]['offset']==0
                if nudge:assert any(r['offset']==1 for r in rows)
            else:intervals=[]
            report['runs'].append({'name':name,'positions':rows,'click_intervals_seconds':list(intervals),'peak':int(np.max(np.abs(pcm))),'xruns':state['engine']['xruns']})
            print('PASS '+name,flush=True)
        for action in ('prepare','reference-start'):
            try:api(action=action,song=value,options={'bypass_section_bpm':True,'reference':True})
            except HTTPError as e:assert e.code==400 and 'bypass' in e.read().decode()
            else:raise AssertionError('Reference conflict accepted')
        report['reference_conflict_rejected']=True
    finally:
        if run:api(action='stop',run_id=run)
        if capture and capture.poll() is None:capture.terminate();capture.wait(timeout=10)
        write(client,original);usb_write(client,original_usb)
        report['routing_restored']=all(abs(client.read(TARGET)[p][0]-v)<.0015 for p,v in original.items())
        report['usb_restored']=all(client.read(usb)[p]==[v] for p,v in original_usb.items())
        report['saved_songs_unchanged']=api(action='read')['songs']==saved
        report['reference_files_unchanged']=maps()==before_maps
        final=api('status');report['final_state']=final['state'];report['final_error']=final['error']
        (ROOT/'hardware-report.json').write_text(json.dumps(report,indent=2))
assert all(report[k] for k in ('routing_restored','usb_restored','saved_songs_unchanged','reference_files_unchanged'))
assert report['final_state']=='idle' and not report['final_error']
print('PASS restoration and saved data',flush=True)
