"""Forty-second cloud acoustic gate using the versioned comparison helpers."""
import gc
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path('/tmp/xr18'); OUT=Path('/mnt/data/outputs'); WORK=ROOT/'short'
os.environ.update(HF_HOME=str(ROOT/'models'),HF_HUB_OFFLINE='1',OMP_NUM_THREADS='2',OPENBLAS_NUM_THREADS='2')
sys.path.insert(0,str(ROOT))
from studio.audio_tools.song_audio_worker import MODEL_REVISIONS,decode,read,write
from studio.audio_tools.verify_song_audio import transcription_anchors,compare_onsets,spoken_text
from studio.audio_tools.song_audio_music import chord_intervals

def main():
    import numpy as np
    import soundfile as sf
    WORK.mkdir(exist_ok=True); OUT.mkdir(exist_ok=True)
    source=ROOT/'job/reference.webm'
    sha=hashlib.sha256(source.read_bytes()).hexdigest()
    assert sha=='4749555b1f7d052f70402b19eb72ed12af30f706c940893043542b4d69aec0ea'
    context=WORK/'reference.wav'
    subprocess.run(['ffmpeg','-v','error','-y','-ss','26','-i',str(source),'-t','48','-ar','44100','-ac','2',
        '-c:a','pcm_f32le',str(context)],check=True,timeout=60)
    assert sf.info(context).frames==48*44100
    if not (WORK/'stems-ready.json').exists():
        subprocess.run([sys.executable,'-m','demucs.separate','-n','htdemucs','-d','cpu','-j','1','--segment','4',
            '--shifts','1','--float32','--clip-mode','none','-o',str(WORK/'separated'),str(context)],check=True,timeout=600)
        stems={}
        for name in ('vocals','bass','other','drums'):
            file=WORK/'separated/htdemucs/reference'/f'{name}.wav'
            assert sf.info(file).frames==48*44100
            samples,rate=sf.read(file,start=4*44100,frames=40*44100,dtype='float32',always_2d=True)
            assert rate==44100 and len(samples)==40*44100
            target=WORK/f'{name}.wav'; sf.write(target,samples,rate,subtype='FLOAT')
            stems[name]=hashlib.sha256(target.read_bytes()).hexdigest()
        write(WORK/'stems-ready.json',{'frames':40*44100,'rate':44100,'offset':30,'hashes':stems})
    waves={'vocals':decode(WORK/'vocals.wav'),'mix':decode(context)[4*16000:44*16000]}
    assert all(len(w)==640000 for w in waves.values())
    import stable_whisper
    import torch
    torch.set_num_threads(2)
    def model(name):
        path=ROOT/'models/hub'/('models--Systran--faster-whisper-'+name)/'snapshots'/MODEL_REVISIONS[name]
        return stable_whisper.load_faster_whisper(str(path),device='cpu',compute_type='int8',cpu_threads=2)
    medium=model('medium.en')
    if not (WORK/'transcription.json').exists():
        result=medium.transcribe(waves['vocals'],language='en',regroup=False,condition_on_previous_text=False,vad=False,verbose=None)
        result.offset_time(30); write(WORK/'transcription.json',result.to_dict())
    rows=[r for s in read(ROOT/'job/song.json')['arrangement']['sections'] for r in s['lyrics']]
    anchors=transcription_anchors([r['text'] for r in rows],read(WORK/'transcription.json'),allow_missing=True)
    selected=[i for i,a in enumerate(anchors) if a['first_word_start'] is not None and a['matched_fraction']>=.8
              and 30<=a['first_word_start']<69 and a['end']<=70]
    if not selected: raise ValueError('No sufficiently transcribed complete source row in excerpt')
    chosen=[rows[i] for i in selected]; text='\n'.join(spoken_text(r['text']) for r in chosen)
    passes={}
    for name,view in (('medium_vocals','vocals'),('medium_mix','mix')):
        result=medium.align(waves[view],text,language='en',original_split=True,vad=False,nonspeech_skip=None,verbose=None)
        result.offset_time(30); passes[name]=result.to_dict(); write(WORK/(name+'.json'),passes[name])
    del medium; gc.collect()
    small=model('small.en')
    result=small.align(waves['vocals'],text,language='en',original_split=True,vad=False,nonspeech_skip=None,verbose=None)
    result.offset_time(30); passes['small_vocals']=result.to_dict(); write(WORK/'small_vocals.json',passes['small_vocals'])
    del small; gc.collect()
    lyric=compare_onsets(chosen,passes,[anchors[i] for i in selected],378.1466875)
    import librosa
    from scipy.ndimage import median_filter
    song=read(ROOT/'job/song.json')
    candidates=sorted({c['chord'] for s in song['arrangement']['sections'] for c in s['chords'] if chord_intervals(c['chord'])})
    # Different voicings with the same root are not independent root changes.
    pitches={chord_intervals(c)[0]:chord_intervals(c)[1] for c in candidates}
    roots=sorted(pitches); transitions={}
    for name in ('bass','other'):
        wave=decode(WORK/f'{name}.wav',22050)
        chroma=librosa.feature.chroma_cqt(y=wave,sr=22050,hop_length=512,n_octaves=5,fmin=librosa.note_to_hz('C2'))
        chroma=chroma/np.maximum(np.linalg.norm(chroma,axis=0),1e-8)
        scores=np.stack([chroma[root] if name=='bass' else np.mean(chroma[pitches[root]],axis=0) for root in roots])
        state=median_filter(np.argmax(scores,axis=0),size=9)
        changes=[]
        for k in np.flatnonzero(np.diff(state))+1:
            a,b=int(state[k-1]),int(state[k])
            if k<10 or k+10>=len(state): continue
            if np.mean(state[k-8:k]==a)<.75 or np.mean(state[k:k+8]==b)<.75: continue
            contrast=float(np.mean(scores[b,k+2:k+10]-scores[a,k+2:k+10])-np.mean(scores[b,k-10:k-2]-scores[a,k-10:k-2]))
            if contrast>.1: changes.append({'from_root':roots[a],'to_root':roots[b],'seconds':round(30+k*512/22050,3),'contrast':contrast})
        transitions[name]=changes
        np.savez_compressed(WORK/(name+'-chroma.npz'),chroma=chroma,scores=scores,state=state)
    agreed=[]
    for bass in transitions['bass']:
        matches=[other for other in transitions['other'] if (bass['from_root'],bass['to_root'])==(other['from_root'],other['to_root'])
                 and abs(bass['seconds']-other['seconds'])<=.2]
        if matches: agreed.append({'bass':bass,'other':min(matches,key=lambda o:abs(o['seconds']-bass['seconds']))})
    report={'source_audio_sha256':sha,'clip_offset_seconds':30,'clip_duration_seconds':40,'execution_location':'openai_cloud',
        'selected_global_lyric_line_numbers':[r['line_number'] for r in chosen],'lyrics':lyric,'chord_transitions':transitions,
        'corroborated_chord_changes':agreed,'sample_alignment':read(WORK/'stems-ready.json'),'saved_timestamps_used_for_inference':False,
        'acceptance_passed':lyric['corroborated_onsets']>=1 and len(agreed)>=1,
        'unresolved':'Heuristic line-onset/root-change agreement only; voicings, endings and remaining song unverified.'}
    write(OUT/'short-analysis.json',report)
    print(json.dumps({'acceptance_passed':report['acceptance_passed'],'lyric_onsets':lyric['corroborated_onsets'],
                      'selected_rows':len(chosen),'chord_root_changes':len(agreed)}))

if __name__=='__main__':
    try: main()
    except Exception as error:
        OUT.mkdir(exist_ok=True); write(OUT/'short-analysis.json',{'acceptance_passed':False,'error':str(error)})
        raise
