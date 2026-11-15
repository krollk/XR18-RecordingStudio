"""Exclusive, muted XR18 digital loopback of the isolated reference renderer."""
import json, subprocess, sys, time, struct, math
from pathlib import Path
from urllib.request import urlopen
import numpy as np
sys.path.insert(0,'/opt/xr18-studio/current')
from studio.routing import RoutingClient
from studio.stereo_return import identity, TARGET as AUX, write as aux_write
from studio.mixer import osc_string

ROOT=Path('/home/xradmin/xrsm-3'); ROOT.mkdir(exist_ok=True)
def run(args,**kw): return subprocess.run(args,check=True,**kw)
def usb_write(client,values):
    for p,v in values.items():
        client.sock.sendto(osc_string(p)+osc_string(',i')+struct.pack('>i',v),client.peer)
        time.sleep(.02)
    assert all(client.read(values)[p]==[v] for p,v in values.items())
status=json.load(urlopen('http://127.0.0.1:8080/api/status'))
assert status['state']=='idle' and not status['armed'] and not status['soundcheck']['active']
assert not status['click_return_active'] and not status['stereo_return_active']
host=status['console']['ip'];device=status['console']['device']
usb={f'/routing/usb/{n}/src':n-1 for n in (17,18)}
usb.update({f'/routing/usb/{n}/pos':2 for n in (17,18)})
reference=ROOT/'baselines/4749555b1f7d052f70402b19eb72ed12af30f706c940893043542b4d69aec0ea/reference.webm'
pcm=ROOT/'reference.f32'
run(['ffmpeg','-v','error','-nostdin','-y','-i',str(reference),'-ar','48000','-ac','1','-f','f32le',str(pcm)])
run(['g++','-O2','-std=c++17',str(ROOT/'prototype.cpp'),'-o',str(ROOT/'prototype')])
length=pcm.stat().st_size//4
constant=list(range(24000,60*48000,24000))
variable=[];x=24000
for i in range(140):
    variable.append(x);x+=round(48000*(.43+.12*(1+math.sin(i*.31))/2))
for name,beats in [('constant',constant),('variable',variable)]:
    (ROOT/(name+'.beats')).write_text('\n'.join(map(str,beats)))
report={'release':status['appliance']['current'],'tests':[]}
cases=[('constant','synthetic','navigate',48),('variable','synthetic','navigate',48),
       ('real','real','linear',length/48000)]
report_name='hardware-report.json'
if '--navigation-only' in sys.argv:
    cases=[('realnav','real','navigate',48)]
    (ROOT/'realnav.beats').write_bytes((ROOT/'real.beats').read_bytes())
    report_name='navigation-hardware-report.json'
with RoutingClient(host) as client:
    identity(client,device)
    original={p:v[0] for p,v in client.read(AUX).items()}
    original_usb={p:v[0] for p,v in client.read(usb).items()}
    snapshot={'device':device,'aux':original,'usb':original_usb}
    (ROOT/'routing-before.json').write_text(json.dumps(snapshot,indent=2))
    run(['systemctl','stop','xr18-web.service','xr18-engine.service'])
    capture=play=render=None
    try:
        target=dict(original)
        target.update({'/rtn/aux/config/rtnsrc':8,'/rtn/aux/preamp/rtnsw':1,
                       '/rtn/aux/preamp/rtntrim':.5,'/rtn/aux/mix/on':0})
        aux_write(client,target);usb_write(client,usb)
        for name,kind,mode,seconds in cases:
            directory=ROOT/name;directory.mkdir(exist_ok=True)
            beats_path=ROOT/(name+'.beats')
            frames=round(seconds*48000)
            print('START '+name,flush=True)
            with (directory/'capture.log').open('w') as err:
                capture=subprocess.Popen(['arecord','-D','hw:XR18','-t','raw','-f','S24_3LE','-r','48000','-c','18',
                     '-d',str(math.ceil(seconds)+3),str(directory/'capture.raw')],stderr=err)
                time.sleep(.5)
                with (directory/'play.log').open('w') as perr:
                    render=subprocess.Popen([str(ROOT/'prototype'),str(pcm),str(beats_path),kind,mode],stdout=subprocess.PIPE,cwd=directory)
                    play=subprocess.Popen(['aplay','-D','hw:XR18','-t','raw','-f','S24_3LE','-r','48000','-c','18'],stdin=render.stdout,stderr=perr)
                    render.stdout.close()
                    assert play.wait(timeout=seconds+20)==0
                    assert render.wait(timeout=5)==0
                assert capture.wait(timeout=10)==0
            logs=(directory/'play.log').read_text()+(directory/'capture.log').read_text()
            assert 'underrun' not in logs.lower() and 'overrun' not in logs.lower(),logs
            # Keep only the test return, not live microphone inputs.
            raw=np.memmap(directory/'capture.raw',dtype=np.uint8,mode='r').reshape(-1,18,3)
            pair=raw[:,16:18,:].astype(np.int32)
            samples=pair[:,:,0]|(pair[:,:,1]<<8)|(pair[:,:,2]<<16)
            samples=(samples^(1<<23))-(1<<23)
            np.save(directory/'return.npy',samples)
            del raw,pair
            (directory/'capture.raw').unlink()
            peaks=[]
            for ch in range(2):
                active=np.flatnonzero(np.abs(samples[:,ch])>20000)
                peaks.append(active[np.r_[True,np.diff(active)>480]] if len(active) else np.array([],dtype=int))
            item={'name':name,'output_frames':frames,'capture_frames':len(samples),'xruns_reported':False,
                  'click_count':len(peaks[1]),'max_abs':np.max(np.abs(samples),axis=0).tolist()}
            if kind=='synthetic':
                assert len(peaks[0])==len(peaks[1]) and len(peaks[0])>20
                item['maximum_channel_onset_difference_frames']=int(np.max(np.abs(peaks[0]-peaks[1])))
                assert item['maximum_channel_onset_difference_frames']==0
            report['tests'].append(item)
            (ROOT/report_name).write_text(json.dumps(report,indent=2))
            print('PASS '+name+' '+json.dumps(item),flush=True)
    finally:
        for p in (render,play,capture):
            if p and p.poll() is None:p.terminate();p.wait(timeout=5)
        try:
            aux_write(client,original);usb_write(client,original_usb)
            report['routing_restored']=all(abs(client.read(AUX)[p][0]-v)<.0015 for p,v in original.items())
            report['usb_restored']=all(client.read(usb)[p]==[v] for p,v in original_usb.items())
        finally:
            run(['systemctl','start','xr18-engine.service','xr18-web.service'])
            (ROOT/report_name).write_text(json.dumps(report,indent=2))
print('FINISHED',flush=True)
