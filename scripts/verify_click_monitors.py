"""Bounded hardware check using the user's existing click verification take."""
import asyncio,json,math,sys,socket,time
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
sys.path.insert(0,'/opt/xr18-studio/current')
from studio.room_transport import RoomTransport
from studio.room_math import from_wire
from studio.stereo_return import TARGET
HERE=Path('/home/xradmin/click-monitor-release')
def engine_state():
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(5);sock.connect('/run/xr18-studio/engine.sock');sock.sendall(b'{"command":"status"}\n')
        data=json.loads(sock.makefile('rb').readline())
        return {k:data.get(k) for k in ('mode','seconds','error','xruns','song_run_id')}
def api(path,payload=None):
    try:
        with urlopen(Request('http://127.0.0.1:8080/api/'+path,None if payload is None else json.dumps(payload).encode(),{'Content-Type':'application/json','X-Studio-Client':'1'}),timeout=30) as r:return json.load(r)
    except HTTPError as exc:
        raise RuntimeError(f'{path}: {exc.code}: {exc.read().decode()}') from exc
async def main():
    s=api('status');assert s['state'] in ('songs','idle') and not s['active']
    c=RoomTransport('192.168.0.101','XR18-32-9B-0F');await c.open()
    paths=list(TARGET)+['/lr/mix/fader']+[f'/bus/{n}/mix/fader' for n in range(1,7)]
    before=await c.read(paths);report={'release':s['appliance']['current']}
    async def peak(seconds):
        c.meters=[0.]*17;p=0.
        for _ in range(round(seconds/.05)):
            c.subscribe();await asyncio.sleep(.05);p=max(p,c.meters[-1])
        return 20*math.log10(max(p,1e-9))
    if s['state']=='songs':
        assert s['songs']['click_enabled'] is True
        report['live_click_enabled']=True
        report['live_aux_peak_db']=await peak(2)
        api('songs',{'action':'stop','run_id':s['songs']['run_id']})
        stopped=await c.read(paths)
        assert stopped['/rtn/aux/mix/05/level']==before['/rtn/aux/mix/05/level']
        report['aux5_level_survived_live_stop']=True
    try:
        api('play',{'session':'Click recording verification','take':'take-0001','mode':'multitrack','live_inputs':list(range(1,17)), 'loop':{'enabled':True,'start':0,'end':15}})
        status=api('status');assert status['state']=='playing' and status['click_return_active']
        assert status['engine'].get('song_run_id','')==''
        report['recorded_click_active']=True
        report['recorded_aux_peak_db']=await peak(2)
        assert report['recorded_aux_peak_db']>-60
        report['engine_before_room']=engine_state()
        assert api('room',{'action':'get','destination':'5'})['ready']
        report['engine_before_pause']=engine_state()
        api('pause',{});assert api('room',{'action':'get','destination':'5'})['ready']
        api('play',{});assert api('status')['state']=='playing'
        report['resumed_aux_peak_db']=await peak(2)
        assert report['resumed_aux_peak_db']>-60
        report['room_controls_during_playback_and_pause']=True
        report['engine_after_resume']=engine_state()
        if '--extended' in sys.argv:
            report['extended_aux_peak_db']=await peak(20)
            report['extended_engine']=engine_state()
            assert report['extended_engine']['mode']=='playing' and report['extended_engine']['xruns']==0,report['extended_engine']
    except Exception as exc:
        report['failure']=str(exc)
        report['failure_engine']=engine_state()
        raise
    finally:
        state=api('status')
        if state['state'] in ('playing','paused'):api('stop',{})
        if api('status')['soundcheck']['return_available']:api('return-live',{})
        if s.get('loaded'):api('load',s['loaded'])
        after=await c.read(paths)
        owned={'/rtn/aux/preamp/rtnsw','/rtn/aux/config/rtnsrc','/rtn/aux/mix/on'}
        changed=[p for p in paths if p not in owned and abs(after[p][0]-before[p][0])>.0015]
        report['unexpected_mix_changes']=changed;assert not changed,changed
        report['aux5_send_db']=from_wire(after['/rtn/aux/mix/05/level'][0])
        report['returned_live']=not api('status')['soundcheck']['return_available']
        c.close();(HERE/('hardware-extended.json' if '--extended' in sys.argv else 'hardware-verification-retry.json')).write_text(json.dumps(report,indent=2))
    print(json.dumps(report))
if __name__=='__main__':asyncio.run(main())
