"""Bounded real-XR18 playback probe. Never writes mixer levels or audio files."""
import json,sys,time,socket,subprocess
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
ROOT=Path('/home/xradmin/playback-underrun-20261113')
ROOT.mkdir(exist_ok=True)
def api(path,payload=None):
    try:
        with urlopen(Request('http://127.0.0.1:8080/api/'+path,None if payload is None else json.dumps(payload).encode(),{'Content-Type':'application/json','X-Studio-Client':'1'}),timeout=30) as r:return json.load(r)
    except HTTPError as e:raise RuntimeError(path+': '+e.read().decode()) from e
def engine():
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(4);s.connect('/run/xr18-studio/engine.sock');s.sendall(b'{"command":"status"}\n')
        v=json.loads(s.makefile('rb').readline())
        return {k:v.get(k) for k in ('mode','seconds','frames','error','xruns','playback_diagnostics')}
def snapshot(name):
    raw=subprocess.check_output(['/opt/xr18-studio/.venv/bin/python','-B','/home/xradmin/group-order-release/capture-console.py'],timeout=40)
    value=json.loads(raw);(ROOT/name).write_text(json.dumps(value,indent=2));return value
def stop():
    s=api('status')
    if s['state'] in ('playing','paused','songs'):api('stop',{})
    if api('status')['soundcheck']['return_available']:api('return-live',{})
def main():
    state=api('status');assert state['state'] in ('songs','idle') and not state['active']
    if not (ROOT/'initial-state.json').exists():
        (ROOT/'initial-state.json').write_text(json.dumps(state,indent=2))
        snapshot('initial-console.json')
    stop()
    before=snapshot('probe-before.json');runs=[]
    try:
        for number in range(3):
            run={'number':number+1};runs.append(run);at=time.monotonic()
            try:
                api('play',{'session':'Click recording verification','take':'take-0001','mode':'multitrack','live_inputs':list(range(1,17)), 'loop':{'enabled':True,'start':0,'end':15}})
                run['alsa']={n:(Path('/proc/asound/XR18/pcm0p/sub0')/n).read_text() for n in ('hw_params','sw_params','status')}
                run['samples']=[]
                for step in range(40):
                    e=engine();run['samples'].append({'elapsed':round(time.monotonic()-at,3),**e})
                    assert e['mode']=='playing' and not e['error'], e
                    time.sleep(.1)
                api('pause',{});run['pause']=engine();time.sleep(.7)
                run['paused_wait']=engine()
                assert run['paused_wait']['frames']==run['pause']['frames'],'Paused position moved'
                api('play',{});run['resume']=engine()
                for step in range(40):
                    e=engine();run['samples'].append({'elapsed':round(time.monotonic()-at,3),**e})
                    assert e['mode']=='playing' and not e['error'],e
                    time.sleep(.1)
                run['passed']=True
            except Exception as e:
                run['failure']=str(e);run['final_engine']=engine()
            finally:
                stop()
                print(json.dumps({k:v for k,v in run.items() if k not in ('samples','alsa')}),flush=True)
                (ROOT/'probe-results.json').write_text(json.dumps(runs,indent=2))
    finally:
        stop();after=snapshot('probe-after.json')
        assert before['values']==after['values'],'Mixer levels changed'
        assert before['routing']==after['routing'],'Live routing changed'
        print('Mixer routing and levels preserved',flush=True)
if __name__=='__main__':main()
