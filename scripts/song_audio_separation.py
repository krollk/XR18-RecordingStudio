"""Bounded, checkpointed source separation; no lyric or score timestamps."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

RATE = 44100
CORE_SECONDS = 30
CONTEXT_SECONDS = 4
STEMS = ('vocals', 'bass', 'other', 'drums')


def windows(frames, rate=RATE, core=CORE_SECONDS, context=CONTEXT_SECONDS):
    if frames <= 0 or rate <= 0 or core <= 0 or context < 0:
        raise ValueError('Invalid separation window dimensions')
    return [{'start':start, 'end':min(frames,start+core*rate),
             'left':max(0,start-context*rate), 'right':min(frames,start+(core+context)*rate)}
            for start in range(0,frames,core*rate)]


def fingerprint(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while chunk := stream.read(1024*1024): digest.update(chunk)
    return digest.hexdigest()


def complete(folder, key):
    try:
        saved = json.loads((folder/'complete.json').read_text())
        return saved['key'] == key and all(fingerprint(folder/(name+'.wav')) == saved['files'][name] for name in STEMS)
    except (OSError,ValueError,KeyError):
        return False


def separate_chunks(root, audio, key, progress, write):
    import soundfile as sf
    folder = root/'separation-chunks'/key[:20]
    folder.mkdir(parents=True,exist_ok=True)
    pcm = folder/'input.wav'
    if not pcm.exists():
        partial = folder/'input.partial.wav'
        subprocess.run(['ffmpeg','-v','error','-y','-i',str(audio),'-ar',str(RATE),'-ac','2',
                        '-c:a','pcm_f32le',str(partial)],check=True,timeout=90)
        partial.replace(pcm)
    info = sf.info(pcm)
    if info.samplerate != RATE or info.channels != 2: raise ValueError('Invalid separation PCM format')
    plan = windows(info.frames,rate=RATE,core=CORE_SECONDS,context=CONTEXT_SECONDS)
    write(folder/'plan.json',{'frames':info.frames,'rate':RATE,'windows':plan,
          'core_seconds':CORE_SECONDS,'context_seconds':CONTEXT_SECONDS,'key':key})
    for index,window in enumerate(plan):
        part = folder/f'chunk-{index:03d}'
        part.mkdir(exist_ok=True)
        chunk_key = key+':'+json.dumps(window,sort_keys=True)
        if complete(part,chunk_key): continue
        progress(root,'Separating checkpointed audio',chunk=index+1,chunks=len(plan),
                 completed_chunks=index)
        with sf.SoundFile(pcm) as stream:
            stream.seek(window['left'])
            crop = stream.read(window['right']-window['left'],dtype='float32',always_2d=True)
        sf.write(part/'reference.wav',crop,RATE,subtype='FLOAT')
        del crop
        # Float output avoids changing relative stem levels separately in every
        # chunk. Four seconds of context are discarded at internal boundaries.
        subprocess.run([sys.executable,'-m','demucs.separate','-n','htdemucs','-d','cpu',
                        '-j','1','--segment','4','--shifts','1','--float32','--clip-mode','none',
                        '-o',str(part/'model-output'),str(part/'reference.wav')],
                       check=True,timeout=2400,env={**os.environ,'HF_HUB_OFFLINE':'1'})
        hashes = {}
        for name in STEMS:
            source = part/'model-output/htdemucs/reference'/(name+'.wav')
            metadata = sf.info(source)
            if metadata.samplerate != RATE or metadata.channels != 2 or metadata.frames != window['right']-window['left']:
                raise ValueError('Separation changed the audio frame alignment')
            with sf.SoundFile(source) as stream:
                stream.seek(window['start']-window['left'])
                core = stream.read(window['end']-window['start'],dtype='float32',always_2d=True)
            sf.write(part/(name+'.partial.wav'),core,RATE,subtype='FLOAT')
            del core
            (part/(name+'.partial.wav')).replace(part/(name+'.wav'))
            hashes[name] = fingerprint(part/(name+'.wav'))
        write(part/'complete.json',{'key':chunk_key,'files':hashes})
    progress(root,'Assembling checkpointed stems',completed_chunks=len(plan),chunks=len(plan))
    destination = root/'stems/htdemucs/reference'
    destination.mkdir(parents=True,exist_ok=True)
    for name in STEMS:
        partial = destination/(name+'.partial.wav')
        with sf.SoundFile(partial,'w',samplerate=RATE,channels=2,subtype='FLOAT') as output:
            for index,window in enumerate(plan):
                part = folder/f'chunk-{index:03d}'
                with sf.SoundFile(part/(name+'.wav')) as stream:
                    if len(stream) != window['end']-window['start']: raise ValueError('Invalid cached core length')
                    for block in stream.blocks(blocksize=RATE,dtype='float32',always_2d=True): output.write(block)
        if sf.info(partial).frames != info.frames: raise ValueError('Assembled stem duration differs')
        partial.replace(destination/(name+'.wav'))
    write(root/'separation-report.json',{'method':'checkpointed_htdemucs','core_seconds':CORE_SECONDS,
          'context_seconds':CONTEXT_SECONDS,'frames':info.frames,'rate':RATE,'chunks':len(plan),
          'all_core_frames_preserved':True,'boundary_effects_not_independently_calibrated':True})
