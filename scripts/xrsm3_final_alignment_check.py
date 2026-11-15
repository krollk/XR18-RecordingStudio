"""Read-only current-grid checks and listening excerpts; never publishes a map."""
import hashlib,json,subprocess,wave
from pathlib import Path
import numpy as np
from scipy.signal import stft,find_peaks
import imageio_ffmpeg
ROOT=Path(__file__).resolve().parents[1]/'artifacts/xrsm-3'
OUT=ROOT/'alignment-final';OLD=ROOT/'alignment-review'
songs=json.loads((OUT/'songs-before.json').read_text())
def distance(q,t):
    q=np.asarray(q);t=np.asarray(t);i=np.searchsorted(t,q)
    left=t[np.clip(i-1,0,len(t)-1)];right=t[np.clip(i,0,len(t)-1)]
    return np.where(abs(left-q)<=abs(right-q),left-q,right-q)
reports=[]
for slug,title in [('whiskey','Whiskey In The Jar'),('sympathy','Sympathy for the Devil')]:
    status=json.loads((OUT/f'{slug}-status.json').read_text())
    song=next(s for s in songs if s['title']==title)
    audio=OLD/f'{slug}.webm';digest=hashlib.sha256(audio.read_bytes()).hexdigest()
    assert digest==status['audio_sha256']
    runs=[json.loads((OLD/f'{slug}-{suffix}.json').read_text()) for suffix in ('0','7.13')]
    assert all(r['audio_sha256']==digest for r in runs)
    sr=22050
    decoded=subprocess.check_output([imageio_ffmpeg.get_ffmpeg_exe(),'-v','error','-i',str(audio),'-ar',str(sr),'-ac','1','-f','f32le','-'])
    y=np.frombuffer(decoded,dtype='<f4').copy();duration=len(y)/sr
    # Fresh spectral-flux peaks are acoustic events, not asserted musical beats.
    _,times,z=stft(y,fs=sr,nperseg=1024,noverlap=768)
    magnitude=np.abs(z);flux=np.maximum(np.diff(magnitude,axis=1),0).sum(axis=0)
    times=times[1:];peaks,_=find_peaks(flux,distance=6,prominence=np.percentile(flux,65)*.2)
    events=times[peaks]
    alignment=status['saved_alignment'];origin=status['anchors'][0]['seconds']
    anchors=[{**a,'seconds':origin+(a['seconds']-origin)*status['base_bpm']/alignment['bpm']+alignment['offset_seconds']} for a in status['anchors']]
    report={'title':title,'audio_sha256':digest,'structure_sha256':status['structure_sha256'],
        'saved_alignment':alignment,'decoded_duration_seconds':duration,'sections':[],
        'anchors_outside_audio':[a for a in anchors if not 0<=a['seconds']<duration],
        'method':'60ms pulse comparison; bar-one support >=85% and >=25 percentage-point lead, pulse >=95%, in both tracker contexts. Screening only, not ground truth. Fresh spectral-flux peaks are not beat labels.'}
    for section in song['arrangement']['sections']:
        selected=[a for a in anchors if a['section_id']==section['id'] and 0<=a['seconds']<duration]
        if not selected:continue
        ts=np.array([a['seconds'] for a in selected]);pos=np.array([a['beat'] for a in selected]);scores=[]
        for run in runs:
            mask=ts>=run['input_offset_seconds']+(3 if run['input_offset_seconds'] else 0)
            if not mask.any():continue
            q=ts[mask];p=pos[mask];delta=distance(q,run['beats'])
            phase=[float(np.mean(abs(distance(q[p==n],run['downbeats']))<=.06)) if np.any(p==n) else 0 for n in range(1,5)]
            scores.append({'context_offset':run['input_offset_seconds'],'count':len(q),'pulse_agreement':float(np.mean(abs(delta)<=.06)),
                'median_signed_error_seconds':float(np.median(delta)),'bar_phase_support':phase})
        pulse=len(scores)==2 and all(s['pulse_agreement']>=.95 for s in scores)
        bar=pulse and all(s['bar_phase_support'][0]>=.85 and s['bar_phase_support'][0]-max(s['bar_phase_support'][1:])>=.25 for s in scores)
        report['sections'].append({'name':section['name'],'start':float(ts[0]),'last_anchor':float(ts[-1]),
            'outcome':'pulse_and_bar_phase_corroborated' if bar else 'pulse_only_bar_phase_uncertain' if pulse else 'pulse_or_context_uncertain',
            'fresh_transient_agreement_60ms':float(np.mean(abs(distance(ts,events))<=.06)),'tracker_scores':scores})
    # Auditable short reference+current-grid mixes; filenames identify source seconds.
    windows=[(0,14),(18,14),(51,14),(249,14),(271,13)] if slug=='whiskey' else [(88,14),(101,14),(112,14),(265,14)]
    report['listening_excerpts']=[]
    for start,length in windows:
        stop=min(duration,start+length);clip=y[round(start*sr):round(stop*sr)].astype(float)*.55
        for a in anchors:
            at=round((a['seconds']-start)*sr)
            if not 0<=at<len(clip):continue
            n=min(round(.025*sr),len(clip)-at);t=np.arange(n)/sr
            clip[at:at+n]+=.2*np.sin(2*np.pi*(1760 if a['beat']==1 else 880)*t)*np.exp(-160*t)
        name=f'{slug}-{start:03d}s-current-grid.wav'
        with wave.open(str(OUT/name),'wb') as w:
            w.setparams((1,2,sr,0,'NONE','not compressed'));w.writeframes((np.clip(clip,-1,1)*32767).astype('<i2').tobytes())
        report['listening_excerpts'].append({'file':name,'source_start_seconds':start,'source_end_seconds':stop,'mix':'reference 55%; current saved grid clicks 20%, high click on beat one; no speech'})
    reports.append(report)
    print(title,'duration',round(duration,3),'outside',len(report['anchors_outside_audio']))
    for s in report['sections']:print(s['name'],s['outcome'],[list(np.round(x['bar_phase_support'],2)) for x in s['tracker_scores']])
(OUT/'alignment-report.json').write_text(json.dumps(reports,indent=2))
