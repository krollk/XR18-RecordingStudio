"""Silently prepare the two priority retained references after deployment."""
import json
from pathlib import Path
from urllib.request import Request,urlopen
ROOT=Path('/home/xradmin/xrsm-3/reference-live')
def api(path,payload=None):
    with urlopen(Request('http://127.0.0.1:8080/api/'+path,None if payload is None else json.dumps(payload).encode(),
        {'Content-Type':'application/json','X-Studio-Client':'1'}),timeout=600) as response:return json.load(response)
songs=api('songs',{'action':'read'})['songs'];report=[]
for song in songs:
    if song['title'] not in ('Whiskey In The Jar','Sympathy for the Devil'):continue
    status=api('status');assert status['state']=='idle' and not status['armed'] and not status['active']
    print('Preparing '+song['title'],flush=True)
    result=api('songs',{'action':'reference-prepare','song':song,'accept_unverified':True,
        'options':{'reference':True,'click':True,'voice':True}})
    assert result['prepared']
    report.append({'title':song['title'],'frames':result['frames'],'warnings':result['warnings']})
assert api('songs',{'action':'read'})['songs']==songs
assert api('status')['state']=='idle'
(ROOT/'prepared-references.json').write_text(json.dumps(report,indent=2));print(json.dumps(report),flush=True)
