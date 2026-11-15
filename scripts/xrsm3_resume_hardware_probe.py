import json,socket,time,subprocess,wave
from pathlib import Path
from urllib.request import urlopen
root=Path('/home/xradmin/xrsm-3/resume-fix');s=json.load(urlopen('http://127.0.0.1:8080/api/status'));assert s['state']=='idle' and not s['armed']
p=root/'silence.wav'
with wave.open(str(p),'wb') as w:
 w.setparams((2,2,48000,0,'NONE','not compressed'))
 for _ in range(300):w.writeframes(bytes(48000*4))
def call(command,**kw):
 with socket.socket(socket.AF_UNIX) as c:
  c.connect(str(root/'test.sock'));c.sendall((json.dumps({'command':command,**kw})+'\n').encode());r=json.loads(c.makefile().readline());assert r['ok'],r;return r
proc=None;events=[]
subprocess.run(['systemctl','stop','xr18-web','xr18-engine'],check=True)
try:
 proc=subprocess.Popen([str(root/'source/build/xr18-engine'),'--socket',str(root/'test.sock'),'--device','hw:XR18'])
 for _ in range(100):
  if (root/'test.sock').exists():break
  time.sleep(.05)
 call('play',rate=48000,tracks=[{'path':str(p),'outputs':[17,18]}],frames=300*48000,reference=True)
 for target in [3.,143.,2.,275.]*3:
  time.sleep(.3)
  for cmd,args in [('pause',{}),('seek',{'seconds':target}),('resume',{})]:
   call(cmd,**args)
   for _ in range(70):
    time.sleep(.05);s=call('status')
    if s['error'] or not s['reference_pending']:break
   events.append({'command':cmd,'target':target,**{k:s[k] for k in ['mode','error','reference_frame','reference_pending']}})
   assert not s['error'] and not s['reference_pending'],events[-1]
 print('PASS',len(events))
finally:
 if proc:proc.terminate();proc.wait(timeout=10)
 (root/'diagnostic-report.json').write_text(json.dumps(events,indent=2));print(json.dumps(events[-3:]))
 subprocess.run(['systemctl','start','xr18-engine','xr18-web'],check=True)
