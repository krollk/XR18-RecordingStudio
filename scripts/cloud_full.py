"""Run one existing full-song phase and export evidence, with no model-written code."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path('/tmp/xr18'); OUT=Path('/mnt/data/outputs'); JOB=ROOT/'job'
os.environ.update(HF_HOME=str(ROOT/'models'),HF_HUB_OFFLINE='1',OMP_NUM_THREADS='2',OPENBLAS_NUM_THREADS='2',PYTHONDONTWRITEBYTECODE='1')
def read(path): return json.loads(path.read_text())
def write(path,value): path.write_text(json.dumps(value,indent=2,allow_nan=False))
def main(phase):
    if phase not in ('separate','measure','align'): raise ValueError('Unknown full-song phase')
    assert read(OUT/'short-analysis.json')['acceptance_passed'] is True
    assert hashlib.sha256((JOB/'reference.webm').read_bytes()).hexdigest()=='4749555b1f7d052f70402b19eb72ed12af30f706c940893043542b4d69aec0ea'
    completed=subprocess.run([sys.executable,'-m','studio.audio_tools.song_audio_worker',phase,str(JOB)],cwd=ROOT,timeout=1060)
    if completed.returncode: raise ValueError('Full-song worker failed; see saved phase log')
    report={'phase':phase,'completed':True,'execution_location':'openai_cloud'}
    if phase=='align':
        music=read(JOB/'music-report.json'); lyrics=read(JOB/'lyric-report.json')
        song=read(JOB/'analysis-song.json'); manifest=read(JOB/'reference-manifest.json')
        expected=[r['line_number'] for s in song['arrangement']['sections'] for r in s['lyrics']]
        assert expected==list(range(1,70)) and [r['line_number'] for r in lyrics['lines']]==expected
        expected_chords=[(s['id'],i) for s in song['arrangement']['sections'] for i,c in enumerate(s['chords'])]
        assert len(expected_chords)==146 and [(c['section_id'],c['index']) for c in music['chords']]==expected_chords
        for value in (music,lyrics,manifest):
            value.pop('paid_api_calls',None); value.pop('device',None); value['execution_location']='openai_cloud'
        outputs={'analysis-song.json':song,'music-report.json':music,'lyric-report.json':lyrics,
            'reference-manifest.json':manifest,'analysis-input.json':read(JOB/'analysis-input.json')}
        outputs['analysis-input.json'].update(execution_location='openai_cloud')
        for name,value in outputs.items(): write(OUT/name,value)
        write(OUT/'full-validation.json',{'pipeline_completed':True,'source_audio_sha256':manifest['audio_sha256'],
            'decoded_duration_seconds':manifest['decoded_duration_seconds'],'lyric_rows':69,'chord_events':146,
            'all_timings_verified':False,'execution_location':'openai_cloud','saved_timestamps_used_for_inference':False,
            'corroborated_lyric_onsets':lyrics['corroborated_onsets'],
            'corroborated_chord_changes':sum(c['status']=='corroborated_change_estimate' for c in music['chords']),
            'scope':'All phases and coverage completed. Pi must independently validate bounds and evidence before import.'})
    write(OUT/('phase-'+phase+'.json'),report); print(json.dumps(report))

if __name__=='__main__':
    phase=sys.argv[1]
    try: main(phase)
    except Exception as error:
        write(OUT/('phase-'+phase+'.json'),{'phase':phase,'completed':False,'error':str(error)})
        raise
