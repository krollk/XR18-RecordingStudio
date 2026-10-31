"""Ten-minute silent hardware exercise. Restores tested console levels and routing."""
import asyncio
import copy
import json
import os
import pwd
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen
sys.dont_write_bytecode=True
sys.path.insert(0,'/opt/xr18-studio/current')
from studio.config import Config
from studio.storage import Storage,track_filename
from studio.library import rf64_header
from studio.room import level_paths,master_path
from studio.room_transport import RoomTransport
from studio.room_math import same,wire
from studio.routing import read_routing

REPORT=Path('/home/xradmin/mixer-hardware-check.json')

def call(command,payload=None):
    req=Request('http://127.0.0.1:8080/api/'+command,data=None if payload is None else json.dumps(payload).encode(),headers={'Content-Type':'application/json','X-Studio-Client':'1'})
    with urlopen(req,timeout=25) as response:return json.load(response)

def room_request(r,**action):
    return {'destination':r['destination'],'identity':r['identity'],'epoch':r['epoch'],'revision':r['revision'],'owner':'hardware-mixer-check',**action}

async def console_levels(ip,expected,restore=None):
    c=RoomTransport(ip,expected)
    await c.open()
    try:
        paths=[p for d in ('main','1','2','3','4','5','6') for p in level_paths(d)+[master_path(d)]]
        if restore:
            for path,v in restore.items():c.queue(path,v[0])
            await c.flush()
        values=await c.read(paths)
        if restore:assert same([values[p][0] for p in paths],[restore[p][0] for p in paths])
        return values
    finally:c.close()

def main():
    initial=call('status')
    assert initial['state']=='idle' and not initial['soundcheck']['return_available'], 'Requires idle and Live routing'
    original_take=initial['loaded']
    original_routing=read_routing(initial['console']['ip'])
    original_levels=asyncio.run(console_levels(initial['console']['ip'],original_routing['device']))
    cfg=Config.load('/etc/xr18-studio.toml');storage=Storage(cfg)
    session='Mixer verification '+datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
    report={'session':session,'status':'running','started_at':datetime.now(timezone.utc).isoformat(),'silent_test':True,'samples':[]}
    REPORT.write_text(json.dumps(report,indent=2))
    saved_rooms={};test_presets={};target=None
    try:
        attempt=storage.begin({'mode':'new','session':session,'sample_rate':48000,'channels':[{'input':i,'name':'Silent check '+str(i)} for i in range(1,19)]})
        directory=storage.generation(session,attempt['take'],attempt)
        frames=48000*12
        for ch in attempt['channels']:
            with (directory/track_filename(ch)).open('xb') as f:f.write(rf64_header(frames*3,48000));f.write(bytes(frames*3))
        storage.commit(attempt,frames)
        account=pwd.getpwnam('xr18-studio')
        for path in [storage.root/session,*(storage.root/session).rglob('*')]:os.chown(path,account.pw_uid,account.pw_gid)
        target={'session':session,'take':attempt['take']}
        take=call('load',target)
        for dest in ('main','1'):
            r=call('room',{'destination':dest,'action':'get','refresh':True})
            assert r['ready'],r.get('error')
            saved_rooms[dest]=copy.deepcopy(r['value'])
            r=call('room',room_request(r,action='save-preset',name='Temporary hardware baseline'))
            test_presets[dest]=r['value']['presets'][-1]['id']
            active=next((i+1 for i,v in enumerate(r['value']['bases']) if -60<v<8),1)
            members=next((p for p in r['pairs'] if active in p),[active])
            groups=[{**g,'members':[i for i in g['members'] if i not in members]} for g in r['value']['groups']]
            groups=[g for g in groups if g['members']]+[{'id':'hardware-check','name':'Temporary hardware check','members':members,'icon':'drums'}]
            r=call('room',room_request(r,action='groups',groups=groups))
            for gain in (-4,-60,0,-4):
                r=call('room',room_request(r,action='level',kind='group',target='hardware-check',db=gain,commit=True))
                assert r['ready']
            report[dest+'_group_off_restore']='verified by console readback'
        call('play',{**target,'mode':'audition','loop':{'enabled':True,'start':1,'end':3}})
        assert call('status')['playback_mode']=='audition'
        start=time.monotonic();phase='audition';count=0
        while time.monotonic()-start<600:
            elapsed=time.monotonic()-start
            if elapsed>=300 and phase=='audition':
                call('stop',{})
                call('play',{**target,'mode':'multitrack','loop':{'enabled':True,'start':5,'end':7}})
                phase='multitrack'
            a=1 if count%2==0 else 5
            before=time.monotonic()
            call('loop',{'enabled':True,'start':a,'end':a+2,'restart':True})
            latency=time.monotonic()-before
            if phase=='audition':
                mix=copy.deepcopy(take['mix']);mix['channels'][0].update(gain_db=-12 if count%2 else -6,pan=-.5 if count%2 else .5)
                p={**target,'generation':take['generation'],'revision':take['mix_history']['revision'],'owner':'hardware-mixer-check','mix':mix}
                call('mix-update',p)
                result=call('mix',p);take.update(result)
            if count%4==0:
                # A read-only screen/destination change during playback.
                r=call('room',{'action':'get','destination':'1' if count%8 else 'main'})
                assert r['ready'] == (phase=='multitrack')
            time.sleep(.4)
            s=call('status')
            assert s['state']=='playing' and s['engine']['xruns']==0,s
            assert s['playback_mode']==phase and a<=s['engine']['seconds']<a+2
            assert not any(s['engine']['meters']), 'Silent fixture unexpectedly has signal'
            report['samples'].append({'elapsed':round(elapsed,2),'mode':phase,'seconds':s['engine']['seconds'],'xruns':s['engine']['xruns'],'loop_command_seconds':round(latency,4)})
            REPORT.write_text(json.dumps(report,indent=2))
            count+=1
            time.sleep(min(9.5,max(0,600-(time.monotonic()-start))))
        report['playback_seconds']=round(time.monotonic()-start,2)
        levels_during=asyncio.run(console_levels(initial['console']['ip'],original_routing['device']))
        call('return-live',{})
        assert read_routing(initial['console']['ip'])['values']==original_routing['values']
        levels_after=asyncio.run(console_levels(initial['console']['ip'],original_routing['device']))
        assert same([v[0] for v in levels_during.values()],[levels_after[p][0] for p in levels_during])
        report['return_live_preserves_room_mix']=True
        report['routing_restored']=True
        report['status']='passed'
    except BaseException as error:
        report.update(status='failed',error=repr(error));raise
    finally:
        try:
            s=call('status')
            if s['soundcheck']['return_available']:call('return-live',{})
            elif s['state'] in ('playing','paused'):call('stop',{})
            for dest,preset in test_presets.items():
                r=call('room',{'destination':dest,'refresh':True})
                p=call('room',room_request(r,action='preview',id=preset))
                r=call('room',room_request(r,action='apply',token=p['token']))
                r=call('room',room_request(r,action='delete-preset',id=preset))
                assert r['value']==saved_rooms[dest], 'Room document was not restored'
            asyncio.run(console_levels(initial['console']['ip'],original_routing['device'],original_levels))
            report['console_levels_restored']=True
            assert read_routing(initial['console']['ip'])['values']==original_routing['values']
            if target:
                prepared=call('prepare-delete',{'session':session})
                report['trash']=call('delete',{'session':session,'token':prepared['token'],'confirmed':True})
            if original_take:call('load',original_take)
        except BaseException as error:
            report.update(status='failed',cleanup_error=repr(error))
            # Last-resort restoration uses the pre-test wire values, not a preset.
            asyncio.run(console_levels(initial['console']['ip'],original_routing['device'],original_levels))
            raise
        finally:
            REPORT.write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2),flush=True)

if __name__=='__main__':main()
