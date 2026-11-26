"""Evaluate the production harmony worker on local GuitarSet 1.1.0 microphone and annotation archives."""
import argparse
import contextlib
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
from zipfile import ZipFile

from scripts.benchmark_song_detection import compare
from scripts.song_cloud_chroma import analyse


def members(archive,suffix):
    names={}
    for info in archive.infolist():
        path=Path(info.filename)
        if '__MACOSX' in path.parts or path.name.startswith('.') or not path.name.endswith(suffix):
            continue
        key=path.name[:-len(suffix)]
        if key in names or info.file_size > 32*1024*1024:
            raise ValueError('Unexpected or duplicate GuitarSet archive member')
        names[key]=info
    return names


def evaluate(audio_zip, annotation_zip, ffmpeg, tracks=()):
    records=[]
    with ZipFile(audio_zip) as sounds, ZipFile(annotation_zip) as labels, tempfile.TemporaryDirectory() as folder:
        audio=members(sounds,'_mic.wav')
        jams=members(labels,'.jams')
        selected=sorted(tracks or [key for key in audio if key.endswith('_comp')])
        if not selected or len(set(selected))!=len(selected):
            raise ValueError('Select distinct GuitarSet comping recordings')
        for key in selected:
            if not key.endswith('_comp') or key not in audio or key not in jams:
                raise ValueError('Missing matching comping recording and annotation: '+key)
            clip=sounds.read(audio[key])
            reference_sha=hashlib.sha256(clip).hexdigest()
            annotation=labels.read(jams[key])
            chord_sets=[a for a in json.loads(annotation)['annotations'] if a['namespace']=='chord']
            if len(chord_sets)!=2:
                raise ValueError('Expected lead-sheet and inferred performance annotations')
            truth=[{'label':e['value'],'start':e['time'],'end':e['time']+e['duration']} for e in chord_sets[1]['data']]
            wav=Path(folder)/'mono.wav'
            subprocess.run([ffmpeg,'-nostdin','-v','error','-y','-i','pipe:0','-ac','1','-ar','22050',
                            '-c:a','pcm_s16le',str(wav)],input=clip,check=True,timeout=60)
            out=Path(folder)/'result.json'
            with contextlib.redirect_stdout(io.StringIO()):
                analyse(wav,out,{'reference_sha256':reference_sha,'grid':[]})
            result=json.loads(out.read_bytes())
            observations=[{'label':r['chord'] if r['supported'] else 'X','start':r['start_time'],'end':r['end_time']}
                          for r in result['chord_segments']]
            score=compare({'audio_sha256':reference_sha,'harmony':truth},
                          {'audio_sha256':result['reference_sha256'],'harmony':observations})
            records.append({'track':key,'reference_sha256':reference_sha,'annotation_sha256':hashlib.sha256(annotation).hexdigest(),
                            'backend':result['quality']['cqt_backend'],'harmony':score['harmony']})
    totals={k:sum(row['harmony'][k] for row in records) for k in records[0]['harmony']}
    return {'dataset':'GuitarSet 1.1.0','annotation':'inferred performance chords','tracks':records,'totals':totals}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('audio',type=Path)
    parser.add_argument('annotations',type=Path)
    parser.add_argument('--ffmpeg',default='ffmpeg')
    parser.add_argument('--track',action='append',default=[])
    args=parser.parse_args()
    print(json.dumps(evaluate(args.audio,args.annotations,args.ffmpeg,args.track),indent=2))
