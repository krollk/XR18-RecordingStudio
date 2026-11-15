import json
from pathlib import Path
import numpy as np
from xrsm3_compare_independent import distances
root=Path(__file__).resolve().parents[1]/'artifacts/xrsm-3'
old=json.loads((root/'timing-maps/4749555b1f7d052f70402b19eb72ed12af30f706c940893043542b4d69aec0ea/music-playability-evidence.json').read_text())['structure']
new=json.loads((root/'alignment-review/sympathy-0.json').read_text())
repeat=json.loads((root/'alignment-review/sympathy-7.13.json').read_text())
for t,p in zip(old['beats'],old['beat_positions']):
 if 90<t<119 and (p==1 or 92<t<95 or 114<t<117):
  n=t+distances([t],new['beats'])[0]
  print(round(t,3),p,round(n,3),round(n-t,3),round(distances([n],repeat['beats'])[0],3))
print('New downbeats',[t for t in new['downbeats'] if 90<t<119])
