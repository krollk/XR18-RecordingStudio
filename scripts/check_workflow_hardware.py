"""Short silent hardware check of section editing, history and show navigation."""
import json
import os
import pwd
import sys
sys.dont_write_bytecode = True
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import quote
sys.path.insert(0, "/opt/xr18-studio/current")
from studio.config import Config
from studio.storage import Storage, track_filename
from studio.library import rf64_header
from studio.routing import read_routing

def call(command,payload=None,expected=200):
    request=Request('http://127.0.0.1:8080/api/'+command,data=json.dumps(payload).encode() if payload is not None else None,headers={'Content-Type':'application/json','X-Studio-Client':'1'})
    try:
        with urlopen(request,timeout=30) as response:
            assert response.status==expected
            return json.load(response)
    except HTTPError as error:
        value=json.load(error)
        if error.code!=expected:raise RuntimeError(value) from error
        return value

def main():
    state=call('status');assert state['state']=='idle' and not state['soundcheck']['return_available']
    config=Config.load('/etc/xr18-studio.toml');storage=Storage(config)
    original=call('takes/Drums%20Balance/take-0001')
    routing=read_routing(state['console']['ip'])
    session='Workflow verification '+datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
    attempt=storage.begin({'mode':'new','session':session,'sample_rate':48000,'channels':[{'input':i,'name':'Silent check '+str(i)} for i in range(1,19)]})
    directory=storage.generation(session,attempt['take'],attempt);frames=48000*10
    for c in attempt['channels']:
        with (directory/track_filename(c)).open('xb') as f:
            f.write(rf64_header(frames*3,48000));f.write(bytes(frames*3))
    storage.commit(attempt,frames)
    account=pwd.getpwnam('xr18-studio')
    folder=storage.root/session
    for path in [folder,*folder.rglob('*')]:os.chown(path,account.pw_uid,account.pw_gid)
    target={'session':session,'take':attempt['take']}
    report={'session':session,'status':'running'}
    show_undo=None
    try:
        take=call('load',target)
        annotations={**take['annotations'],'markers':[{'name':'A','seconds':1,'end_seconds':3},{'name':'B','seconds':5,'end_seconds':7}]}
        payload={**target,'generation':take['generation'],'annotations':annotations}
        first=call('annotations',payload)
        call('play',{**target,'mode':'multitrack','loop':{'enabled':True,'start':1,'end':3}})
        edited=call('annotations',{**payload,'annotations':{**first,'notes':'Saved while playing'}})
        assert call('annotations',payload,409)['code']=='edit_conflict'
        undone=call('annotations',{**payload,'revision':edited['revision'],'action':'undo'})
        redone=call('annotations',{**payload,'revision':undone['revision'],'action':'redo'})
        assert redone['notes']=='Saved while playing'
        samples=[]
        for start in (5,1,5):
            call('loop',{'enabled':True,'start':start,'end':start+2,'restart':True})
            time.sleep(.4);a=call('status');time.sleep(.25);b=call('status')
            assert b['state']=='playing' and b['engine']['seconds']!=a['engine']['seconds'] and b['engine']['xruns']==0
            assert start<=b['engine']['seconds']<start+2
            samples.append(b['engine']['seconds'])
        report['live_edit_conflict_undo_redo']='passed';report['loop_positions']=samples
        call('return-live',{})
        assert read_routing(state['console']['ip'])['values']==routing['values']
        report['return_live_exact_match']=True
        shows=call('shows',{})
        added=call('shows',{'action':'save','revision':shows['revision'],'shows':[*shows['shows'],{'name':session,'items':[{'name':'Section B','status':'checked','target':{**target,'generation':take['generation'],'start':5,'end':7}}]}]})
        show_undo=added['revision']
        opened=call('show-section',{'target':added['shows'][-1]['items'][0]['target']})
        assert opened['loop']['start']==5 and call('status')['state']=='idle'
        reverted=call('shows',{'action':'undo','revision':show_undo});show_undo=None
        assert reverted['shows']==shows['shows']
        report['checklist_open_and_undo']='passed; no automatic playback'
        assert not call('status')['backups']['enabled']
        report['backups']='disabled; separate storage not configured'
        report['diagnostics']=call('diagnostics',{})['checks'];assert all(c['ok'] for c in report['diagnostics'])
        after=call('takes/Drums%20Balance/take-0001')
        assert after['annotations']==original['annotations'] and after['generation']==original['generation']
        report['user_markers_unchanged']=len(after['annotations']['markers'])
        report['status']='passed'
    except BaseException as error:
        report.update(status='failed',error=str(error));raise
    finally:
        try:
            if call('status')['soundcheck']['return_available']:call('return-live',{})
            if show_undo:
                current=call('shows',{})
                if current['revision']==show_undo:call('shows',{'action':'undo','revision':show_undo})
            prepared=call('prepare-delete',{'session':session})
            report['trash']=call('delete',{'session':session,'token':prepared['token'],'confirmed':True})
            call('load',{'session':'Drums Balance','take':'take-0001'})
        finally:
            Path('/home/xradmin/workflow-hardware-check.json').write_text(json.dumps(report,indent=2))
            print(json.dumps(report,indent=2),flush=True)

if __name__=='__main__':main()
