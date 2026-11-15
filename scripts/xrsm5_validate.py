"""Run candidate timing research on the saved Whisky sections without saving songs."""
import asyncio, importlib.util, json, os, pwd, subprocess, sys
sys.dont_write_bytecode = True
from pathlib import Path
from urllib.request import Request, urlopen
if sys.prefix != '/opt/xr18-studio/.venv':
    os.execv('/opt/xr18-studio/.venv/bin/python', ['/opt/xr18-studio/.venv/bin/python', __file__])
sys.path.insert(0,'/opt/xr18-studio/current')
from studio.provider_credentials import ProviderStore
from studio import provider_credentials, reference_alignment
ROOT=Path('/var/lib/xr18-studio/xrsm5-validation')
spec=importlib.util.spec_from_file_location('studio.timing_repair',Path(__file__).with_name('timing_repair.py'))
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
def api(p):
    with urlopen(Request('http://127.0.0.1:8080/api/songs',json.dumps(p).encode(),{'Content-Type':'application/json','X-Studio-Client':'1'})) as r:return json.load(r)
async def main(master):
    store=ProviderStore('/var/lib/xr18-studio',master=master)
    provider_credentials.runtime_token=lambda provider:store.load(provider)['key']
    baseline=api({'action':'read'});song=next(s for s in baseline['songs'] if 'whisk' in s['title'].lower())
    status=api({'action':'reference-status','song':song})
    mapping=reference_alignment.adjusted(status,status['saved_alignment'],song['bpm'])
    source=next(Path('/media').rglob(status['audio_sha256']+'/reference.webm'),None)
    if source is None:
        source=next(Path('/mnt').rglob(status['audio_sha256']+'/reference.webm'))
    from studio.song_reference_store import digest
    assert digest(source)==status['audio_sha256']
    report={'revision':baseline['revision'],'audio_sha256':status['audio_sha256'],'sections':[]}
    for section in song['arrangement']['sections']:
        if section['name'] not in ('Verse 3','Chorus 2'):continue
        path=ROOT/section['id'];path.mkdir(exist_ok=True)
        anchors=[a for a in mapping['anchors'] if a['section_id']==section['id']]
        start=max(0,anchors[0]['seconds']-3);end=min(song['audio_quality']['source_manifest']['decoded_duration_seconds'],anchors[-1]['seconds']+16)
        rows=[{'text':line['text'],'line_number':i+1} for i,line in enumerate(section['lyrics'])]
        decisions=await module.research(source,rows,[(start,end),(max(0,start-.7),end+.7)],path)
        result={'name':section['name'],'decisions':decisions,'rows':module.proposals(song,mapping,section['id'],decisions)}
        report['sections'].append(result)
        (ROOT/'validation.json').write_text(json.dumps(report,indent=2))
        print(json.dumps({'section':section['name'],'lyrics':[{'line':r['index']+1,'status':r['status'],'seconds':r['start_seconds'],'reasons':r['reasons']} for r in result['rows'] if r['kind']=='lyrics']}),flush=True)
    assert api({'action':'read'})==baseline
    report['saved_library_unchanged']=True
    (ROOT/'validation.json').write_text(json.dumps(report,indent=2))
    print('Saved library unchanged. Validation report: '+str(ROOT/'validation.json'),flush=True)
if __name__=='__main__':
    master=subprocess.check_output(['systemd-creds','decrypt','--name=provider-vault-key','/var/lib/xr18-studio/private/provider-vault-key.cred','-'],stderr=subprocess.PIPE)
    user=pwd.getpwnam('xr18-studio');ROOT.mkdir(exist_ok=True);os.chown(ROOT,user.pw_uid,user.pw_gid)
    os.setgroups([]);os.setgid(user.pw_gid);os.setuid(user.pw_uid)
    asyncio.run(main(master))
