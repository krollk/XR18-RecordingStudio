"""Read-only final verification; output only non-secret evidence."""
import asyncio,hashlib,importlib.util,json,os,pwd,subprocess,sys
from pathlib import Path
from urllib.request import Request,urlopen
sys.path.insert(0,'/opt/xr18-studio/current')
from studio.provider_credentials import ProviderStore,check_key
ROOT=Path('/var/lib/xr18-studio/song-playability/20261112')
JOB='ab4703b1-a90e-42bf-88c6-1309025d1734'
ID='e5477aa8ab574aa2b117909dccf166e0'
def read(p):return json.loads(p.read_text())
def api(path,payload):
    with urlopen(Request('http://127.0.0.1:8080/api/'+path,json.dumps(payload).encode(),{'Content-Type':'application/json','X-Studio-Client':'1'}),timeout=15) as r:return json.load(r)
def digest(data):return hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':')).encode()).hexdigest()
async def main(master):
    store=ProviderStore('/var/lib/xr18-studio',master=master)
    allowance=(await check_key('elevenlabs',store.load('elevenlabs')['key']))['allowance']
    lib=api('songs',{'action':'read'})
    song=next(s for s in lib['songs'] if s['id']==ID)
    before=read(ROOT/'sanctuary-cue-v2/library-before.json')
    old=next(s for s in before['songs'] if s['id']==ID)
    chords=lambda s:[section['chords'] for section in s['arrangement']['sections']]
    assert chords(song)==chords(old)
    assert [s for s in lib['songs'] if s['id']!=ID]==[s for s in before['songs'] if s['id']!=ID]
    job=read(Path('/var/lib/xr18-studio/song-cloud-jobs')/JOB/'job.json')
    assert job['status']=='ready' and chords(job['song'])==chords(song)
    assert job['song']['arrangement']==song['arrangement']
    fresh=read(ROOT/'sanctuary-cue-v2/production-check/output.json')['line_alignments']
    budget=read(ROOT/'budget.json')
    spec=importlib.util.spec_from_file_location('transport','/opt/xr18-studio/cloud-analysis/playability_trial.py')
    transport=importlib.util.module_from_spec(spec);spec.loader.exec_module(transport)
    recent=[r for r in budget['results'] if r['stage'].startswith('sanctuary-cue-v2/')]
    result={'release':Path('/opt/xr18-studio/current').resolve().name,'live_research_job':JOB,'live_research_status':job['status'],
        'live_research_results':job['results'],'live_research_budget':job['budget'],
        'saved_cues':sum(len(s['lyrics']) for s in song['arrangement']['sections']),
        'chord_events':sum(len(c) for c in chords(song)),'chords_unchanged':True,'other_songs_unchanged':True,
        'live_draft_matches_saved_arrangement':True,'saved_song_sha256':digest(song),
        'fresh_cloud_check':{'accepted':sum(r['accepted'] for r in fresh),'total':len(fresh),
            'unresolved':[{'line_number':r['line_number'],'reasons':r['reasons']} for r in fresh if not r['accepted']]},
        'new_usage_estimate_usd':sum(r.get('usage_estimate_usd',0) or 0 for r in recent),
        'new_conservative_reservations_usd':sum(r.get('cost_guard_usd',0) for r in recent),
        'shared_budget_remaining_usd':budget['limit_usd']-transport.committed(budget),
        'elevenlabs_allowance':allowance,'provider_inventory':[store.status(p) for p in ('replicate','elevenlabs')],
        'cash_cost_is_invoice_verified':False,'all_timings_independently_verified':False}
    print(json.dumps(result,indent=2))
if __name__=='__main__':
    master=subprocess.check_output(['systemd-creds','decrypt','--name=provider-vault-key','/var/lib/xr18-studio/private/provider-vault-key.cred','-'],stderr=subprocess.PIPE)
    user=pwd.getpwnam('xr18-studio');os.setgroups([]);os.setgid(user.pw_gid);os.setuid(user.pw_uid)
    asyncio.run(main(master))
