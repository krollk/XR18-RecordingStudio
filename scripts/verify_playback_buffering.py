"""Real mixer acceptance check; no level writes, recording or audio-file edits."""
import asyncio,json,math,sys,time
from pathlib import Path
sys.path[:0]=['/home/xradmin','/opt/xr18-studio/current']
from playback_probe import api,engine,snapshot,stop,ROOT
from studio.room_transport import RoomTransport
from studio.stereo_return import TARGET
from studio.storage import Storage
from studio.config import Config
async def main():
    s=api('status');assert s['state']=='idle' and not s['active']
    before=snapshot('hardware-before.json')
    client=RoomTransport('192.168.0.101','XR18-32-9B-0F');await client.open()
    aux_before=await client.read(TARGET)
    recorded_frames=Storage(Config.load('/etc/xr18-studio.toml')).manifest('Click recording verification','take-0001')['frames']
    results=[];report={'release':s['appliance']['current'],'runs':results,'recorded_frames':recorded_frames}
    async def observe(seconds,mode):
        peak=0.;last=None;deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            client.subscribe();await asyncio.sleep(.05)
            peak=max(peak,client.meters[-1]);last=engine()
            assert last['mode']==mode and not last['error'] and last['xruns']==0,last
        return {'aux_peak_db':20*math.log10(max(peak,1e-9)), 'engine':last}
    try:
        for n in range(6):
            item={'run':n+1,'inputs':'1–16 live' if n<3 else 'all 18 recorded'};results.append(item)
            api('play',{'session':'Click recording verification','take':'take-0001','mode':'multitrack',
                'live_inputs':list(range(1,17)) if n<3 else [],'loop':{'enabled':True,'start':0,'end':15}})
            assert api('status')['click_return_active']
            item['playing']=await observe(2,'playing')
            assert item['playing']['aux_peak_db']>-60,item
            item['pauses']=[]
            for duration in (.25,2.0 if n!=5 else 5.0):
                api('pause',{});await asyncio.sleep(.08);held=engine()['frames']
                pause=await observe(duration,'paused')
                assert pause['engine']['frames']==held,'Paused position advanced'
                assert api('room',{'action':'get','destination':'5'})['ready']
                api('play',{})
                resumed=await observe(2,'playing')
                assert resumed['aux_peak_db']>-60
                item['pauses'].append({'hold_seconds':duration,'held_frame':held,'resumed':resumed})
            if n in (2,5):
                api('seek',{'seconds':14.5})
                item['seek_and_loop']=await observe(3,'playing')
                assert item['seek_and_loop']['engine']['seconds']<14.5
            stop();item['passed']=True
            (ROOT/'hardware-results.json').write_text(json.dumps(report,indent=2))
            print(json.dumps({'run':n+1,'passed':True,'xruns':0}),flush=True)
        api('play',{'session':'Click recording verification','take':'take-0001','mode':'multitrack','live_inputs':[]})
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            await asyncio.sleep(.1);state=engine()
            assert not state['error'] and state['xruns']==0,state
            if state['mode']=='idle':break
        assert state['mode']=='idle' and state['frames']==recorded_frames,state
        report['natural_end']=state
        stop()
        report['passed']=True
    except Exception as exc:
        report['failure']=str(exc);report['failure_engine']=engine();raise
    finally:
        stop();after=snapshot('hardware-after.json');aux_after=await client.read(TARGET);client.close()
        report['mixer_levels_preserved']=before['values']==after['values']
        report['live_routing_preserved']=before['routing']==after['routing']
        report['aux_return_controls_preserved']=aux_before==aux_after
        (ROOT/'hardware-results.json').write_text(json.dumps(report,indent=2))
        assert all(report[k] for k in ('mixer_levels_preserved','live_routing_preserved','aux_return_controls_preserved'))
    print(json.dumps({k:v for k,v in report.items() if k!='runs'}),flush=True)
if __name__=='__main__':asyncio.run(main())
