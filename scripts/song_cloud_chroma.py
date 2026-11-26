"""Bounded local chroma/beat evidence worker; no network or model downloads.
Derived from the repository cloud chroma analyser. Triad estimates only.
"""
import hashlib,json,sys,wave
from pathlib import Path
import numpy as np
from scipy import signal,ndimage

VERSION='cloud-chroma-v4'


def scipy_chroma(y, sr, hop):
    """Constant-Q pitch filters for a worker installation without librosa."""
    centres = np.arange(0,len(y),hop)
    chroma = np.zeros((12,len(centres)),dtype=np.float32)
    quality = 1/(2**(1/12)-1)
    for midi in range(36,96):
        hz = 440 * 2**((midi-69)/12)
        half = round(quality*sr/hz/2)
        offsets = np.arange(-half,half+1)
        window = np.hanning(len(offsets))
        kernel = (window*np.exp(2j*np.pi*hz*offsets/sr)/window.sum()).astype(np.complex64)
        for i in range(0,len(centres),192):
            ticks = centres[i:i+192]
            lo,hi=max(0,ticks[0]-half), min(len(y),ticks[-1]+half+1)
            response = signal.oaconvolve(y[lo:hi], kernel, mode='same')
            chroma[midi%12,i:i+len(ticks)] += abs(response[ticks-lo])
    return chroma


def tonal_estimate(stft, cqt, seconds):
    """Compare duration-weighted pitch distributions against the 24 major/minor profiles."""
    profiles = np.array([[6.35,2.23,3.48,2.33,4.38,4.09,2.52,5.19,2.39,3.66,2.29,2.88],
                         [6.33,2.68,3.52,5.38,2.60,3.53,2.54,4.75,3.98,2.69,3.34,3.17]])
    templates = np.array([np.roll(profile, root) for root in range(12) for profile in profiles])
    templates -= templates.mean(axis=1, keepdims=True)
    templates /= np.linalg.norm(templates, axis=1, keepdims=True)
    estimates = []
    for stream in (stft, cqt):
        usable = np.isfinite(stream).all(axis=1) & (stream.max(axis=1) > 0)
        if seconds[usable].sum() < 8:
            return {'status':'insufficient', 'reason':'Insufficient pitched audio'}
        pitches = np.average(stream[usable], axis=0, weights=seconds[usable])
        if np.count_nonzero(pitches >= .2 * pitches.max()) < 5:
            return {'status':'insufficient', 'reason':'Limited pitch-class coverage'}
        pitches -= pitches.mean()
        scores = templates @ pitches / max(np.linalg.norm(pitches), 1e-10)
        first, second = np.argsort(scores)[-2:][::-1]
        estimates.append((int(first), float(scores[first]), float(scores[first]-scores[second])))
    supported = estimates[0][0] == estimates[1][0] and all(score >= .65 and margin >= .06
                                                              for _, score, margin in estimates)
    names = ('C','C#','D','Eb','E','F','F#','G','Ab','A','Bb','B')
    def label(index):
        return names[index//2] + (' minor' if index % 2 else ' major')
    return {'status':'estimated' if supported else 'ambiguous', 'key':label(estimates[0][0]) if supported else None,
            'methods':{method:{'candidate':label(index),'correlation':score,'margin':margin}
                       for method,(index,score,margin) in zip(('stft','cqt'),estimates)}}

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
    # The STFT stream above already supplies harmonic masking. Keep the CQT
    # stream separate and avoid a second full-length HPSS transform.
    try:
        import librosa
    except ModuleNotFoundError as error:
        if error.name != 'librosa':
            raise
        cq = scipy_chroma(y,sr,2048)
        backend = 'scipy constant-Q filters'
    else:
        cq=librosa.feature.chroma_cqt(y=y,sr=sr,hop_length=2048,n_octaves=5)
        backend = 'librosa chroma_cqt'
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
    threshold = np.quantile(novelty,.65) if len(grid) else None
    for beat in grid:
        lo = np.searchsorted(onset_times,beat-.18,side='right')
        hi = np.searchsorted(onset_times,beat+.18)
        if hi>lo and novelty[lo:hi].max()>threshold:
            residuals.append(float(onset_times[lo+np.argmax(novelty[lo:hi])]-beat))
    result={'beat_check':{'sampled_beats':len(residuals),'median_onset_offset_seconds':float(np.median(residuals)) if residuals else None,'note':'Percussive-onset consistency check only; does not establish downbeat or section identity.'},'version':VERSION,'audio_sha256':hashlib.sha256(Path(audio).read_bytes()).hexdigest(),
        'reference_sha256':options['reference_sha256'],'duration_seconds':duration,'chord_segments':segments,
        'provider':'CQT and STFT harmonic analysis','source_url':'https://librosa.org/doc/0.11.0/auto_examples/plot_chroma.html',
        'quality':{'independently_calibrated':False,'feature_agreement_fraction':float(np.mean(chosen==other)),
            'median_score_margin':float(np.median(confidence)),
            'limitations':['Major/minor triad estimates; inversions and extensions are not resolved.',
                'Candidate changes use the supplied grid when available. Score margins and method agreement are uncalibrated.']}}
    result['quality']['tonality'] = tonal_estimate(a, c, np.diff(bounds))
    result['quality']['cqt_backend'] = backend
    Path(output).write_text(json.dumps(result,allow_nan=False))
    print(json.dumps({'file':str(output),'duration':duration,'chord_events':len(segments),'quality':result['quality']}))

if __name__=='__main__':analyse(sys.argv[1],sys.argv[2],json.loads(Path(sys.argv[3]).read_text()))
