import json,time
from urllib.request import Request,urlopen

def api(path,payload=None):
 with urlopen(Request('http://127.0.0.1:8080/api/'+path,None if payload is None else json.dumps(payload).encode(),{'Content-Type':'application/json','X-Studio-Client':'1'}),timeout=180) as r:return json.load(r)
s=api('status');print(json.dumps({k:s.get(k) for k in ['state','error']}),flush=True)
assert s['state']=='idle' and not s['armed'] and not s['active'],'User playback is active; do not interrupt'
song=next(s for s in api('songs',{'action':'read'})['songs'] if s['title']=='Whiskey In The Jar')
run=api('songs',{'action':'reference-start','song':song,'accept_unverified':True,'options':{'reference':True,'click':False,'voice':False,'reference_volume':0.01}})['run_id']
try:
 time.sleep(1)
 for action in ['pause','resume']:
  api('songs',{'action':'reference-'+action,'run_id':run});time.sleep(1)
  s=api('status');print(json.dumps({'action':action,'state':s['state'],'mode':s['engine']['mode'],'frame':s['engine'].get('reference_frame'),'error':s.get('error')}),flush=True)
  assert s['state']=='songs' and s['engine']['mode']==('paused' if action=='pause' else 'playing')
 api('songs',{'action':'reference-stop','run_id':run});assert api('status')['state']=='idle';print('Stop verified',flush=True)
finally:
 s=api('status')
 if s['state']=='songs' and s['songs']['run_id']==run:api('songs',{'action':'reference-stop','run_id':run})

