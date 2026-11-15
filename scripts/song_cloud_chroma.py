"""Bounded local chroma/beat evidence worker; no network or model downloads.
Derived from the repository cloud chroma analyser. Triad estimates only.
"""
import hashlib,json,sys,wave
from pathlib import Path
import numpy as np
from scipy import signal,ndimage

VERSION='cloud-chroma-v3'

def analyse(audio,output,options):
    with wave.open(str(audio),'rb') as source:
        sr=source.getframerate()
        assert source.getnchannels()==1 and source.getsampwidth()==2
        y=np.frombuffer(source.readframes(source.getnframes()),dtype='<i2').astype(np.float32)/32768
    duration=len(y)/sr;nfft=8192;hop=2048
    chroma=[];bass=[];times=[];alternate=[]
    for offset in range(0,len(y),sr*20):
        part=y[max(0,offset-nfft):min(len(y),offset+sr*20+nfft)]
        f,t,z=signal.stft(part,sr,nperseg=nfft,noverlap=nfft-hop,boundary=None)
        t=t+max(0,offset-nfft)/sr
        keep=(t>=offset/sr)&(t<min(duration,offset/sr+20))
        mag=np.abs(z).astype(np.float32)
        harmonic=ndimage.median_filter(mag,size=(1,17))
        percussive=ndimage.median_filter(mag,size=(17,1))
        mag*=harmonic/(harmonic+percussive+1e-8)
        whiten=mag/(ndimage.maximum_filter1d(mag,size=31,axis=0)+1e-6)
        peaks=(mag>=np.roll(mag,1,axis=0))&(mag>np.roll(mag,-1,axis=0))
        valid=(f>=55)&(f<=2100)
        midi=69+12*np.log2(np.maximum(f,1)/440)
        note=np.rint(midi).astype(int);weight=np.exp(-((midi-note)/.32)**2)
        a=np.zeros((12,len(t)),dtype=np.float32);b=a.copy();c=a.copy()
        for pc in range(12):
            mask=valid&(note%12==pc)
            a[pc]=(whiten[mask]*peaks[mask]*weight[mask,None]).sum(axis=0)
            c[pc]=(np.sqrt(mag[mask])*peaks[mask]*weight[mask,None]).sum(axis=0)
            low=mask&(f<300)
            b[pc]=(np.sqrt(mag[low])*peaks[low]*weight[low,None]).sum(axis=0)
        chroma.append(a[:,keep]);alternate.append(c[:,keep]);bass.append(b[:,keep]);times.append(t[keep])
    t=np.concatenate(times);a=np.concatenate(chroma,axis=1);b=np.concatenate(bass,axis=1);c=np.concatenate(alternate,axis=1)
    # Beat positions come from the frozen synced reference map.
    grid=np.asarray(options.get('grid',[]),float)
    if len(grid)>2:
        bounds=np.unique(np.concatenate([np.linspace(x,z,5)[:-1] for x,z in zip(grid,grid[1:])]+[grid[-1:]]))
        bounds=bounds[(bounds>=0)&(bounds<=duration)]
        bounds=np.unique(np.r_[0,bounds,duration])
    else:bounds=np.r_[np.arange(0,duration,.5),duration]
    def pool(x,frame_times=t):
        rows=[]
        for begin,end in zip(bounds,bounds[1:]):
            take=(frame_times>=begin)&(frame_times<end)
            v=np.mean(x[:,take],axis=1) if take.any() else x[:,np.argmin(abs(frame_times-(begin+end)/2))]
            rows.append(v/(np.linalg.norm(v)+1e-8))
        return np.asarray(rows)
    a,b,c=pool(a),pool(b),pool(c)
    # Compare constant-Q harmonic features with the separately computed STFT
    # features; neither is treated as an independently calibrated model.
    import librosa
    # The STFT stream above already supplies harmonic masking. Keep the CQT
    # stream separate and avoid a second full-length HPSS transform.
    cq=librosa.feature.chroma_cqt(y=y,sr=sr,hop_length=2048,n_octaves=5)
    c=pool(cq,np.arange(cq.shape[1])*2048/sr)
    names=[];templates=[];roots=[]
    pitches=['C','C#','D','D#','E','F','F#','G','G#','A','A#','B']
    for root in range(12):
        for minor in (False,True):
            v=np.full(12,-.15);v[root]=1;v[(root+(3 if minor else 4))%12]=.8;v[(root+7)%12]=.8
            templates.append(v/np.linalg.norm(v));names.append(pitches[root]+(':min' if minor else ':maj'));roots.append(root)
    templates=np.array(templates)
    score=c@templates.T+.2*b[:,roots]
    secondary=a@templates.T+.2*b[:,roots]
    def decode(emission):
        value=emission[0].copy();back=[]
        for row in emission[1:]:
            transitions=value[:,None]-.22*(1-np.eye(24))
            prev=transitions.argmax(axis=0);back.append(prev)
            value=row+transitions[prev,np.arange(24)]
        chosen=[int(value.argmax())]
        for prev in reversed(back):chosen.append(int(prev[chosen[-1]]))
        return np.array(chosen[::-1])
    chosen=decode(score);other=decode(secondary)
    confidence=score[np.arange(len(chosen)),chosen]-np.partition(score,-2,axis=1)[:,-2]
    segments=[];first=0
    for stop in range(1,len(chosen)+1):
        if stop<len(chosen) and chosen[stop]==chosen[first]:continue
        agreement=float(np.mean(chosen[first:stop]==other[first:stop]))
        margin=float(np.median(confidence[first:stop]))
        length=float(bounds[stop]-bounds[first])
        root_agreement=float(np.mean(chosen[first:stop]//2==other[first:stop]//2))
        root_scores=score[first:stop].reshape(-1,12,2).max(axis=2)
        root=int(chosen[first]//2)
        root_margin=float(np.median(root_scores[:,root]-np.partition(root_scores,-2,axis=1)[:,-2]))
        full=bool(agreement>=.65 and margin>=.02 and length>=.3)
        fifth=bool(not full and root_agreement>=.75 and root_margin>=.025 and length>=.3)
        segments.append({'start_time':round(float(bounds[first]),4),'end_time':round(float(bounds[stop]),4),
            'chord':names[chosen[first]] if not fifth else pitches[root]+'5','supported':full or fifth,
            'quality_unresolved':fifth,
            'feature_agreement':agreement,'median_margin':margin})
        first=stop
    envelope=np.mean(np.abs(y[:len(y)//256*256].reshape(-1,256)),axis=1)
    novelty=np.maximum(0,np.diff(envelope,prepend=envelope[0]))
    onset_times=np.arange(len(novelty))*256/sr
    residuals=[]
    for beat in grid:
        near=np.flatnonzero(abs(onset_times-beat)<.18)
        if len(near) and novelty[near].max()>np.quantile(novelty,.65):
            residuals.append(float(onset_times[near[np.argmax(novelty[near])]]-beat))
    result={'beat_check':{'sampled_beats':len(residuals),'median_onset_offset_seconds':float(np.median(residuals)) if residuals else None,'note':'Percussive-onset consistency check only; does not establish downbeat or section identity.'},'version':VERSION,'audio_sha256':hashlib.sha256(Path(audio).read_bytes()).hexdigest(),
        'reference_sha256':options['reference_sha256'],'duration_seconds':duration,'chord_segments':segments,
        'provider':'OpenAI cloud harmonic analysis; CQT/STFT agreement','source_url':'https://librosa.org/doc/0.11.0/auto_examples/plot_chroma.html',
        'quality':{'independently_calibrated':False,'feature_agreement_fraction':float(np.mean(chosen==other)),
            'median_score_margin':float(np.median(confidence)),
            'limitations':['Major/minor triad estimates; inversions and extensions are not resolved.',
                'Changes use the supplied synced beat grid; score margins and feature agreement are not calibrated accuracy probabilities.']}}
    Path(output).write_text(json.dumps(result,allow_nan=False))
    print(json.dumps({'file':str(output),'duration':duration,'chord_events':len(segments),'quality':result['quality']}))

if __name__=='__main__':analyse(sys.argv[1],sys.argv[2],json.loads(Path(sys.argv[3]).read_text()))
