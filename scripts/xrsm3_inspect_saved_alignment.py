import json
from urllib.request import Request,urlopen
from pathlib import Path
def api(p):
 with urlopen(Request('http://127.0.0.1:8080/api/songs',json.dumps(p).encode(),{'Content-Type':'application/json','X-Studio-Client':'1'})) as r:return json.load(r)
songs=api({'action':'read'})['songs']
s=next(s for s in songs if s['title']=='Whiskey In The Jar');r=api({'action':'reference-status','song':s})
print(json.dumps({'current':{k:r.get(k) for k in ['structure_sha256','timing','alignment','saved_alignment','alignment_dirty','position']},'bpm':s['bpm'],'sections':[(x['name'],x['bars']) for x in s['arrangement']['sections']]}))
for p in ['/home/xradmin/xrsm-3/reference-persistent/songs-before.json','/home/xradmin/xrsm-3/reference-live/songs-before.json']:
 old=next(s for s in json.loads(Path(p).read_text()) if s['title']=='Whiskey In The Jar');r=api({'action':'reference-status','song':old});print(json.dumps({'snapshot':p,**{k:r.get(k) for k in ['structure_sha256','timing','alignment','saved_alignment','alignment_dirty']}}))
