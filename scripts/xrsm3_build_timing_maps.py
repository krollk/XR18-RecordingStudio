"""Build conservative maps and reproducible, independent audio-onset diagnostics.

Onset agreement checks pulse plausibility, not named section/downbeat truth.
No model beat is snapped, interpolated or extrapolated by this script.
"""
import hashlib,json,subprocess,sys
from pathlib import Path
import numpy as np
from scipy import signal
from scipy.ndimage import median_filter

ROOT=Path('/home/xradmin/xrsm-3/timing-maps')
sys.path.insert(0,'/opt/xr18-studio/current')
from studio.song_reference_store import structure

def onset_features(audio):
    rate=12000;hop=120
    data=subprocess.check_output(['ffmpeg','-v','error','-i',str(audio),'-ar',str(rate),'-ac','1','-f','f32le','-'])
    pcm=np.frombuffer(data,dtype='<f4')
    f,t,z=signal.stft(pcm,fs=rate,nperseg=512,noverlap=512-hop,boundary=None)
    magnitude=np.log1p(100*np.abs(z[(f>=50)&(f<=5000)]))
    flux=np.maximum(np.diff(magnitude,axis=1,prepend=magnitude[:,:1]),0).mean(axis=0)
    baseline=median_filter(flux,size=101)
    strength=flux/(baseline+np.percentile(flux,25)+1e-8)
    peaks,_=signal.find_peaks(strength,distance=6,prominence=.35)
    peaks=peaks[strength[peaks]>=1.2]
    return t[peaks],strength[peaks],len(pcm)/rate

def diagnostics(times,onsets,period):
    times=np.asarray(times)
    if not len(times):return {'anchors':0,'supported_fraction':0}
    def residual(points):
        index=np.searchsorted(onsets,points)
        left=np.abs(points-onsets[np.maximum(0,index-1)])
        right=np.abs(points-onsets[np.minimum(len(onsets)-1,index)])
        return np.minimum(left,right)
    distances=residual(times)
    controls=[float(np.mean(residual(times+fraction*period)<=.06)) for fraction in (.25,.5,.75)]
    return {'anchors':len(times),'supported_fraction':float(np.mean(distances<=.06)),
        'median_nearest_onset_seconds':float(np.median(distances)),
        'p90_nearest_onset_seconds':float(np.percentile(distances,90)),
        'shifted_phase_support':controls,'weak_anchor_seconds':times[distances>.06].tolist()}

reports=[]
for song in json.loads((ROOT/'songs.json').read_text()):
    quality=song.get('audio_quality') or {};manifest=quality.get('source_manifest')
    if not manifest:continue
    key=manifest['audio_sha256'];folder=ROOT/key
    evidence=folder/'music-playability-evidence.json'
    raw=json.loads(evidence.read_text())['structure'] if evidence.exists() else json.loads((folder/'structure.json').read_text())
    beats=np.asarray(raw['beats']);positions=np.asarray(raw['beat_positions']);downbeats=np.asarray(raw['downbeats'])
    assert len(beats)==len(positions) and np.all(np.diff(beats)>0)
    assert set(positions)<=set((1,2,3,4))
    assert np.max(np.abs(beats[positions==1]-downbeats))<.001
    audio=Path('/mnt/xr18/recordings/.song-references')/key/'reference.webm'
    assert hashlib.sha256(audio.read_bytes()).hexdigest()==key
    onsets,strength,duration=onset_features(audio)
    assert len(onsets)>50
    np.savez(folder/'onset-evidence.npz',seconds=onsets,strength=strength)
    period=float(np.median(np.diff(beats)))
    bar_indices=np.cumsum(positions==1)-1
    sections=song['arrangement']['sections'];anchors=[];notes=[];section_reports=[];coverage=[]
    plans={};bar_offset=0
    for section in sections:
        plans[section['id']]=bar_offset;bar_offset+=section['bars']
    for i,section in enumerate(sections):
        start=plans[section['id']]
        end=min(start+section['bars'],plans[sections[i+1]['id']] if i+1<len(sections) else len(downbeats)-1)
        # Last detected downbeat alone does not establish a complete final bar.
        end=min(end,len(downbeats)-1)
        selected=(bar_indices>=start)&(bar_indices<end)&(beats<duration)
        timings=beats[selected];diag=diagnostics(timings,onsets,period)
        down_diag=diagnostics(beats[selected&(positions==1)],onsets,period)
        strong=diag['anchors']>0 and diag['supported_fraction']>=.65 and diag['supported_fraction']-max(diag['shifted_phase_support'])>=.1
        note=('Audio onset check supports many supplied pulses. ' if strong else 'Uncertain pulse alignment: onset evidence is weak or competing beat phases are plausible. ')
        note+='Section identity and bar-one phase remain unverified.'
        if end-start<section['bars']:note+=f' Only {max(0,end-start)} of {section["bars"]} saved bars have non-overlapping measured coverage; other bars have no click/navigation anchors.'
        if i+1<len(sections) and start+section['bars']<plans[sections[i+1]['id']]:
            note+=' A gap before the next section is left unmapped; saved bar counts disagree with the source section plan.'
        if start<len(downbeats) and abs(section.get('start_seconds',downbeats[start])-downbeats[start])>.1:
            note+=f' Revised bars place this boundary at {downbeats[start]:.2f}s; earlier section metadata says {section["start_seconds"]:.2f}s. The section label at the revised boundary needs review.'
        notes.append({'section_id':section['id'],'note':note})
        for t,b,p in zip(beats[selected],bar_indices[selected],positions[selected]):
            anchors.append({'seconds':float(t),'section_id':section['id'],'bar':int(b-start+1),'beat':int(p)})
        if end>start:coverage.append((float(downbeats[start]),float(downbeats[end])))
        section_reports.append({'section_id':section['id'],'name':section['name'],'source_bar_index':start,
            'covered_bars':max(0,end-start),'saved_bars':section['bars'],'pulse':diag,'downbeat':down_diag,'note':note})
    ranges=[];cursor=0.
    for start,end in coverage:
        if start>cursor:ranges.append({'start':cursor,'end':start,'reason':'No supported arrangement/beat coverage; audio only.'})
        cursor=max(cursor,end)
    measured_end=min(float(downbeats[-1]),duration)
    if cursor<measured_end:
        ranges.append({'start':cursor,'end':measured_end,'reason':'Saved arrangement and source section plan disagree; audio only.'})
        cursor=measured_end
    if cursor<duration:ranges.append({'start':cursor,'end':duration,'reason':'Unmeasured ending; audio only, no extrapolated clicks.'})
    review={'summary':'Mapped to your current saved bar counts and screened against audio onsets. Not a verified score: section labels and bar-one phase remain uncertain.',
        'sections':notes,'limitations':['The current saved bar counts determine section placement; earlier section-start metadata is not used to override your revised arrangement.',
            'Onset agreement checks pulse plausibility, not the identity of a verse/chorus or the musical downbeat. Dense percussion can support competing beat phases.',
            'No full-song human listening verification has been performed. Unmeasured endings play as audio only.'], 'unmapped_ranges':ranges}
    mapping={'audio_sha256':key,'structure_sha256':structure(song),'anchors':anchors,'review':review}
    (folder/'timing-map.json').write_text(json.dumps(mapping,indent=2))
    report={'title':song['title'],'audio_sha256':key,'decoded_duration_seconds':duration,'anchors':len(anchors),
        'method':'12 kHz mono, 512-sample STFT, 10 ms hop, positive log spectral flux; peaks >=1.2 normalized strength and .35 prominence, 60 ms separation. Support means nearest detected onset within 60 ms. Controls shift candidates by quarter/half/three-quarter beat. No human listening verification.',
        'tolerance_is_screening_not_calibrated_accuracy':True,'whole_candidate_diagnostics':diagnostics(beats,onsets,period),
        'sections':section_reports,'unmapped_ranges':ranges,'original_candidate_hash':hashlib.sha256(json.dumps(raw,sort_keys=True).encode()).hexdigest()}
    (folder/'validation.json').write_text(json.dumps(report,indent=2));reports.append(report)
    print(json.dumps({'title':song['title'],'anchors':len(anchors),'support':report['whole_candidate_diagnostics']['supported_fraction'],
        'controls':report['whole_candidate_diagnostics']['shifted_phase_support'],'unmapped_ranges':ranges}),flush=True)
(ROOT/'validation-summary.json').write_text(json.dumps(reports,indent=2))
