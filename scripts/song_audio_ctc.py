"""Independent acoustic cross-check; never changes a song or acceptance rules."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.request import urlopen

from .song_audio_worker import decode, read, write, signature
from .verify_song_audio import spoken_text

MODEL='wav2vec2_fairseq_base_ls960_asr_ls960.pth'
URL='https://download.pytorch.org/torchaudio/models/'+MODEL
MODEL_SHA256='488fd4f16de84438ffc945334278c1b9fb9b7159a806c1080b16111a958c945d'


def download(cache):
    cache.mkdir(parents=True,exist_ok=True)
    target=cache/MODEL
    if not target.exists():
        temporary=target.with_suffix('.part')
        size=0
        with urlopen(URL,timeout=30) as response,temporary.open('wb') as output:
            while chunk:=response.read(1024*1024):
                size+=len(chunk)
                if size>500*1024*1024: raise ValueError('Acoustic model exceeded download bound')
                output.write(chunk)
        temporary.replace(target)
    digest=hashlib.sha256(target.read_bytes()).hexdigest()
    if digest!=MODEL_SHA256: raise ValueError('Downloaded acoustic model does not match the pinned fingerprint')
    record={'model':MODEL,'source_url':URL,'sha256':digest,'bytes':target.stat().st_size}
    prior=cache/'model-manifest.json'
    if prior.exists() and read(prior)['sha256']!=digest: raise ValueError('Acoustic model fingerprint changed')
    write(prior,record)
    print(json.dumps(record),flush=True)
    return record


def encode_lines(lines, labels):
    vocabulary={char:i for i,char in enumerate(labels)}
    encoded=[]
    ranges=[]
    for index,line in enumerate(lines):
        words=re.findall(r"[A-Z]+(?:'[A-Z]+)*",spoken_text(line).replace('’',"'").upper())
        if not words: raise ValueError('Empty text after acoustic normalization')
        chars='|'.join(words)
        if any(char not in vocabulary for char in chars): raise ValueError('Unsupported acoustic alphabet')
        start=len(encoded)
        encoded.extend(vocabulary[char] for char in chars)
        ranges.append((start,len(encoded),len(words[0])))
        if index+1<len(lines): encoded.append(vocabulary['|'])
    return encoded,ranges


def run(root,cache):
    import torch
    import torchaudio
    torch.set_num_threads(3)
    asset=download(cache)
    manifest=read(root/'reference-manifest.json')
    if hashlib.sha256((root/manifest['audio_filename']).read_bytes()).hexdigest()!=manifest['audio_sha256']:
        raise ValueError('Reference fingerprint changed')
    song=read(root/'analysis-song.json')
    rows=[r for s in song['arrangement']['sections'] for r in s['lyrics']]
    regions=read(root/'regions.json')
    spec={'audio_sha256':manifest['audio_sha256'],'model_sha256':asset['sha256'],
          'text':[r['text'] for r in rows],'regions':regions,'torchaudio':torchaudio.__version__,'workflow':1}
    folder=root/'ctc'/signature(spec)[:20]
    folder.mkdir(parents=True,exist_ok=True)
    bundle=torchaudio.pipelines.WAV2VEC2_ASR_BASE_960H
    labels=bundle.get_labels()
    model=None
    wave=decode(root/'stems/htdemucs/reference/vocals.wav')
    results=[{'line_number':r['line_number'],'start_seconds':None,'reason':'Not measured'} for r in rows]
    for index,region in enumerate(regions):
        output=folder/f'passage-{index}.json'
        if region['end']-region['start']>45:
            for row in results[region['first']:region['last']+1]: row['reason']='Passage exceeds bounded acoustic-model window'
            continue
        if not output.exists():
            print(json.dumps({'stage':'Independent phoneme alignment','passage':index+1,'passages':len(regions)}),flush=True)
            if model is None: model=bundle.get_model(dl_kwargs={'model_dir':str(cache),'progress':False})
            selected=rows[region['first']:region['last']+1]
            tokens,ranges=encode_lines([r['text'] for r in selected],labels)
            crop=wave[int(region['start']*16000):int(region['end']*16000)].copy()
            with torch.inference_mode():
                emission,_=model(torch.from_numpy(crop).unsqueeze(0))
                emission=emission.log_softmax(-1)
                aligned,scores=torchaudio.functional.forced_align(emission,torch.tensor([tokens],dtype=torch.int64),blank=0)
                spans=torchaudio.functional.merge_tokens(aligned[0],scores[0].exp(),blank=0)
            if len(spans)!=len(tokens) or [s.token for s in spans]!=tokens:
                raise ValueError('Phoneme alignment did not preserve every expected character')
            seconds_per_frame=len(crop)/16000/emission.shape[1]
            measured=[]
            for row,(first,last,first_word_length) in zip(selected,ranges):
                word=spans[first:first+first_word_length]
                measured.append({'line_number':row['line_number'],
                    'start_seconds':round(region['start']+spans[first].start*seconds_per_frame,3),
                    'end_seconds':round(region['start']+spans[last-1].end*seconds_per_frame,3),
                    'first_word_score':round(sum(s.score for s in word)/len(word),5),
                    'first_word_duration':round((word[-1].end-word[0].start)*seconds_per_frame,3)})
            write(output,measured)
        results[region['first']:region['last']+1]=read(output)
    write(root/'ctc-report.json',{'audio_sha256':manifest['audio_sha256'],'model':asset,'lines':results,
        'scope':'Additional independent acoustic evidence only; speech-trained model, no calibrated confidence',
        'saved_timestamps_used_for_inference':False})
    print(json.dumps({'stage':'Independent acoustic check complete','measured':sum(r['start_seconds'] is not None for r in results)}))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase',choices=('download','run'))
    parser.add_argument('cache',type=Path)
    parser.add_argument('--job',type=Path)
    args=parser.parse_args()
    if args.phase=='download': download(args.cache)
    else: run(args.job,args.cache)
