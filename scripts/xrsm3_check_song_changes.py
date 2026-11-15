import json
from pathlib import Path
from urllib.request import Request,urlopen
req=Request('http://127.0.0.1:8080/api/songs',b'{"action":"read"}',{'Content-Type':'application/json','X-Studio-Client':'1'})
current=json.load(urlopen(req))['songs']
old=json.loads(Path('/home/xradmin/xrsm-3/timing-maps/songs.json').read_text())
Path('/home/xradmin/xrsm-3/alignment-review/current-songs.json').write_text(json.dumps(current,indent=2))
def diff(a,b,path=''):
    if type(a)!=type(b):print(path,'TYPE',type(a).__name__,type(b).__name__)
    elif isinstance(a,dict):
        for k in a.keys()|b.keys():
            if k not in a or k not in b: print(path+'/'+k,'KEY CHANGE')
            else:diff(a[k],b[k],path+'/'+k)
    elif isinstance(a,list):
        if len(a)!=len(b):print(path,'LENGTH',len(a),len(b))
        for i,(x,y) in enumerate(zip(a,b)):diff(x,y,path+'/'+str(i))
    elif a!=b:print(path,repr(a),'=>',repr(b))
diff(old,current)
