"""Map existing lyric rows to cloud measurements, preserving uncertainty."""
import copy
import difflib
import hashlib
import json
import statistics
import sys
from pathlib import Path
import song_replicate_trial as t
from qwen_lyric_quality import normalize, mapped, valid, reconcile
from check_lyric_candidate import read,scribe

SOURCE=Path('/var/lib/xr18-studio/song-local-jobs/96c74017-4aa2-4c80-bcd4-168a830a2143/song.json')

def main():
    song=json.loads(SOURCE.read_text())
    source=song['source_map']
    original=[r for s in source['sections'] for r in s['lyrics']]
    expected=[];owners=[]
    for i,row in enumerate(original):
        words=row['text'].split();expected+=words;owners += [i]*len(words)
    primary_name=sys.argv[1] if len(sys.argv)>1 else 'scribe-full-transcribe'
    acoustic_name=sys.argv[2] if len(sys.argv)>2 else 'scribe-full-acoustic-align'
    report_name=sys.argv[3] if len(sys.argv)>3 else 'scribe-full-quality'
    primary=scribe(primary_name)
    acoustic=read(acoustic_name)['wordstamps']
    independent=[w for seg in read('scribe-full-whisperx')['segments'] for w in seg['words']]
    info={'transcript':' '.join(expected),'word_line_ids':owners}
    fixed=reconcile(info,primary,independent,'Scribe and WhisperX')
    expected=fixed['transcript'].split();owners=fixed['word_line_ids']
    p,a,w=(mapped(expected,words) for words in (primary,acoustic,independent))
    rows=[];duration=read('scribe-full-transcribe')['duration_seconds']
    previous=-1
    for i,old in enumerate(original):
        positions=[j for j,identity in enumerate(owners) if identity==i]
        first=positions[0];x,y,z=p.get(first,{}),a.get(first,{}),w.get(first,{})
        covered=all(j in p and valid(p[j],duration) for j in positions)
        onset=x.get('start') if valid(x,duration) else None
        delta=abs(onset-y['start']) if onset is not None and valid(y,duration) else None
        other=abs(onset-z['start']) if onset is not None and valid(z,duration) else None
        probability=y.get('probability')
        corroborated=covered and onset is not None and onset>previous and delta is not None and delta<=.5
        if onset is not None:previous=onset
        rows.append({'line_index':i,'line_number':old.get('line_number'),
            'source_text':old['text'],'candidate_text':' '.join(expected[j] for j in positions),
            'start_seconds':onset,'source_start_seconds':old.get('start_seconds'),
            'acoustic_start_seconds':y.get('start'),'acoustic_delta_seconds':delta,
            'whisperx_start_seconds':z.get('start'),'whisperx_delta_seconds':other,
            'candidate_word_coverage':sum(j in p and valid(p[j],duration) for j in positions)/len(positions),
            'acoustic_onset_probability':probability,
            'status':'corroborated_line_onset' if corroborated else 'needs_review'})
    deltas=[r['acoustic_delta_seconds'] for r in rows if r['status']=='corroborated_line_onset']
    report={'scope':'Line onset consistency; word endings not independently verified',
        'calibrated_accuracy':False,'all_timings_verified':False,'duration_seconds':duration,
        'source_sha256':json.loads((t.FOLDER/'scribe-full-input.json').read_text())['source_sha256'],
        'row_count':len(rows),'corroborated':len(deltas),'needs_review':len(rows)-len(deltas),
        'median_difference_seconds':statistics.median(deltas) if deltas else None,
        'maximum_difference_seconds':max(deltas) if deltas else None,
        'candidate_invalid_word_count':sum(not valid(v,duration) for v in primary),
        'independent_invalid_word_count':sum(not valid(v,duration) for v in acoustic),
        'text_corrections':fixed['text_corrections'],'rows':rows}
    report.update(primary_prediction=primary_name,acoustic_prediction=acoustic_name)
    t.save(t.FOLDER/(report_name+'.json'),report)
    print(json.dumps({k:v for k,v in report.items() if k not in ('rows','text_corrections')},indent=2))
    print(json.dumps({'needs_review':[{k:r[k] for k in ('line_index','start_seconds','acoustic_delta_seconds','whisperx_delta_seconds','candidate_word_coverage')} for r in rows if r['status']=='needs_review']},indent=2))

if __name__=='__main__':main()
