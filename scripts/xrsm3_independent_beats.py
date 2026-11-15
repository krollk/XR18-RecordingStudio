"""Independent local beat/downbeat inference; no saved arrangement input."""
import hashlib,json,os,subprocess,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/'artifacts/xrsm-3/alignment-review'
sys.path.insert(0,str(ROOT/'deps'))
os.environ['TORCH_HOME']=str(ROOT/'model-cache')
import numpy as np
import torch
torch.set_num_threads(3)
from beat_this.inference import Audio2Beats

expected={'whiskey':'b79593449a42da518749e0531192dd5bf9f7bbd7eec51153aca5858914b5eeab',
          'sympathy':'4749555b1f7d052f70402b19eb72ed12af30f706c940893043542b4d69aec0ea',
          'motorcycle':'0f724b2eea66b085bb9d3e458582c9d9ebb5124090a55d3a6230e5b592fbad7a',
          'hypersonic':'d87cf9ff030225be37a84ad1613aac5cc1a01ec15c70660787fcb422e3dff34f'}
checkpoint=ROOT/'model-cache/hub/checkpoints/beat_this-final0.ckpt'
assert hashlib.sha256(checkpoint.read_bytes()).hexdigest()=='8c328b45f59d8dd3dff219253ff6a8d6482be57d0133a29140e2febbf8eb8331'
tracker=Audio2Beats(checkpoint_path=str(checkpoint),device='cpu',dbn=False)
for name,key in expected.items():
    audio=ROOT/(name+'.webm');assert hashlib.sha256(audio.read_bytes()).hexdigest()==key
    raw=subprocess.check_output(['ffmpeg','-v','error','-i',str(audio),'-ar','22050','-ac','1','-f','f32le','-'])
    y=np.frombuffer(raw,dtype='<f4').copy()
    for offset in (0.,7.13):
        if (ROOT/f'{name}-{offset:g}.json').exists():continue
        start=time.monotonic();cut=round(offset*22050);actual_offset=cut/22050
        b,d=tracker(y[cut:],22050)
        result={'audio_sha256':key,'model':'beat-this 1.1.0 final0','dbn':False,'input_offset_seconds':actual_offset,
            'beats':(np.asarray(b)+actual_offset).tolist(),'downbeats':(np.asarray(d)+actual_offset).tolist(),
            'elapsed_seconds':time.monotonic()-start,'duration_seconds':len(y)/22050}
        (ROOT/f'{name}-{offset:g}.json').write_text(json.dumps(result,indent=2))
        print(json.dumps({'song':name,'offset':offset,'beats':len(b),'downbeats':len(d),'elapsed':result['elapsed_seconds']}),flush=True)
