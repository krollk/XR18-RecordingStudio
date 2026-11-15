import json
from urllib.request import Request,urlopen
def api(path,payload=None):
    with urlopen(Request('http://127.0.0.1:8080/api/'+path,None if payload is None else json.dumps(payload).encode(),{'Content-Type':'application/json','X-Studio-Client':'1'}),timeout=30) as r:return json.load(r)
print(json.dumps({'release':api('status')['appliance']['current']}))
for song in api('songs',{'action':'read'})['songs']:
    if not (song.get('audio_quality') or {}).get('source_manifest',{}).get('audio_sha256'):continue
    status=api('songs',{'action':'reference-status','song':song})
    print(json.dumps({'title':song['title'],'timing':status['timing'],'message':status['message'],'fields':list(status)}))
