import hashlib,json,sys,subprocess
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1]/'artifacts/xrsm-3/alignment-review'
import librosa
from scipy import signal
expected={'drums':'9fd276c5921df428bad8d35b02923fa060db92b06bba56e8b129109f07f088b4','bass':'7f632f1ff8164d87057afd6c9f8e8af21be5fd243a273d1d5d26808f6c133832'}
key='4749555b1f7d052f70402b19eb72ed12af30f706c940893043542b4d69aec0ea'
original=json.loads((ROOT.parent/'timing-maps'/key/'music-playability-evidence.json').read_text())['structure']['beats']
fresh=json.loads((ROOT/'sympathy-0.json').read_text())['beats']
def nearest(q,t):return np.min(abs(np.asarray(q)[:,None]-np.asarray(t)[None,:]),axis=1)
old=np.array([t for t in original if 93<t<115.5]);new=np.array([t for t in fresh if 93<t<115.5])
result={}
for stem,digest in expected.items():
    path=ROOT/f'sympathy-90-{stem}.wav';assert hashlib.sha256(path.read_bytes()).hexdigest()==digest
    raw=subprocess.check_output(['ffmpeg','-v','error','-i',str(path),'-ar','22050','-ac','1','-f','f32le','-'])
    y=np.frombuffer(raw,dtype='<f4').copy()
    envelope=librosa.onset.onset_strength(y=y,sr=22050,hop_length=256)
    tempo,beats=librosa.beat.beat_track(onset_envelope=envelope,sr=22050,hop_length=256,trim=False,units='time')
    t=np.arange(len(envelope))*256/22050+90
    peaks,_=signal.find_peaks(envelope,distance=8,prominence=np.percentile(envelope,65)*.2)
    rms=np.sqrt(np.convolve(y*y,np.ones(441)/441,mode='same'))
    scores={}
    for label,grid in [('old',old),('independent',new)]:
        scores[label]={'classical_beat_agreement_60ms':float(np.mean(nearest(grid,beats+90)<=.06)),
            'onset_agreement_60ms':float(np.mean(nearest(grid,t[peaks])<=.06)),
            'mean_onset_strength':float(np.mean(np.interp(grid,t,envelope)))}
    result[stem]={'tempo':np.asarray(tempo).tolist(),'beats':(beats+90).tolist(),'scores':scores,'stem_sha256':digest}
print(json.dumps(result));(ROOT/'sympathy-stem-check.json').write_text(json.dumps(result,indent=2))
