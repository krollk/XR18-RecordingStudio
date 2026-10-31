"""Short silent Pi check: group audition, Main-only routing, exact Aux restoration."""
import copy
import hashlib
import json
import os
import pwd
import sys
import time
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import quote
from urllib.request import Request, urlopen
sys.dont_write_bytecode=True
sys.path.insert(0,'/opt/xr18-studio/current')
from studio.config import Config
from studio.storage import Storage,track_filename
from studio.library import rf64_header
from studio.routing import RoutingClient,LIMITS
from studio.stereo_return import TARGET
from studio.room import level_paths,master_path


def call(command,body=None):
    request=Request('http://127.0.0.1:8080/api/'+command,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json','X-Studio-Client':'1'})
    with urlopen(request,timeout=30) as r:return json.load(r)


def main():
    initial=call('status');assert initial['state']=='idle' and not initial['soundcheck']['return_available']
    cfg=Config.load('/etc/xr18-studio.toml');storage=Storage(cfg);ip=initial['console']['ip']
    paths=list(dict.fromkeys(list(LIMITS)+list(TARGET)+[p for d in ('main','1','2','3','4','5','6') for p in level_paths(d)+[master_path(d)]]))
    def console():
        with RoutingClient(ip) as c:return c.read(paths)
    def documents():
        return {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (cfg.routing_backup.parent/'room-control').glob('*.json')}
    before=console();room_before=documents()
    session='Stereo groups verification '+datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
    report={'session':session,'silent':True,'status':'running','samples':[]};target=None
    try:
        a=storage.begin({'mode':'new','session':session,'sample_rate':48000,'channels':[{'input':i,'name':f'Silent {i}'} for i in range(1,19)]})
        directory=storage.generation(session,a['take'],a);frames=48000*8
        for channel in a['channels']:
            with (directory/track_filename(channel)).open('xb') as f:f.write(rf64_header(frames*3,48000));f.write(bytes(frames*3))
        storage.commit(a,frames);account=pwd.getpwnam('xr18-studio')
        for p in [storage.root/session,*(storage.root/session).rglob('*')]:os.chown(p,account.pw_uid,account.pw_gid)
        target={'session':session,'take':a['take']};take=call('load',target)
        mix=copy.deepcopy(take['mix']);mix.update(groups=[{'id':'test','name':'Test group','members':[1,2],'icon':'drums'}],gains={'test':-6})
        mix['channels'][0]['gain_db']=-20;mix['channels'][1]['gain_db']=-10
        def save():
            result=call('mix',{**target,'generation':take['generation'],'revision':take['mix_history']['revision'],'owner':'stereo-groups-check','mix':mix});take.update(result)
        save();call('play',{**target,'mode':'audition','loop':{'enabled':True,'start':1,'end':3}})
        during=console()
        assert all(during[p]==before[p] for p in paths if p not in TARGET),'Live control changed'
        assert all(abs(during[p][0]-v)<.0015 for p,v in TARGET.items()),'Main return not verified'
        for gain in (-9,-60,0):
            mix['gains']['test']=gain
            mix['restore_gains']={'test':-9 if gain==-60 else gain}
            mix['channels'][0].update(gain_db=-60,off=(gain==-60))
            save()
            assert call('takes/'+quote(session,safe='')+'/'+a['take'])['mix']['channels'][0].get('off',False)==(gain==-60)
            call('loop',{'enabled':True,'start':4 if gain==-60 else 1,'end':6 if gain==-60 else 3,'restart':True})
            time.sleep(.5);s=call('status')
            assert s['state']=='playing' and s['engine']['xruns']==0 and not any(s['engine']['meters'])
            report['samples'].append({'mode':s['playback_mode'],'gain':gain,'xruns':s['engine']['xruns'],'seconds':s['engine']['seconds']})
        call('pause',{});call('play',{});call('return-live',{})
        assert console()==before and documents()==room_before
        report['live_inputs_and_room_documents_unchanged']=True
        report['return_live_restored_aux']=True
        call('render',target)
        for _ in range(120):
            s=call('status')
            if s['render']['state']=='complete':break
            assert s['render']['state']!='error',s['render']
            time.sleep(.25)
        assert s['render']['state']=='complete'
        call('play',{**target,'mode':'stereo'})
        for _ in range(80):
            time.sleep(.25);s=call('status')
            assert s['engine']['xruns']==0,s
            if s['state']=='idle':break
        assert s['state']=='idle' and not s['stereo_return_active']
        assert console()==before and documents()==room_before
        report.update(status='passed',rendered_completion_restored_aux=True,zero_reported_overruns=True)
    finally:
        s=call('status')
        if s.get('stereo_return_active'):call('return-live',{})
        elif s['state'] in ('playing','paused'):call('stop',{})
        assert console()==before,'Console needs restoration'
        if target:
            prepared=call('prepare-delete',{'session':session})
            report['trash']=call('delete',{'session':session,'token':prepared['token'],'confirmed':True})
        if initial['loaded']:call('load',initial['loaded'])
        report_path=Path(sys.argv[1]) if len(sys.argv)>1 else Path('/home/xradmin/stereo-groups-check.json')
        report_path.write_text(json.dumps(report,indent=2))
        print(json.dumps(report,indent=2),flush=True)


if __name__=='__main__':main()
