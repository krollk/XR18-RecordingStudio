import json
import statistics
import song_replicate_trial as t
from check_lyric_candidate import read,scribe
from qwen_lyric_quality import compare,valid

info=json.loads((t.FOLDER/'scribe-short-reconciled.json').read_text())
aligned=read('scribe-short-acoustic-align')['wordstamps']
primary=scribe('scribe-short-vocals')
shifted=scribe('scribe-short-shifted') if (t.FOLDER/'scribe-short-shifted.json').exists() else None
# Scribe supplies playback timestamps. The other model checks line onsets;
# zero-duration internal words in that verifier must not replace Scribe words.
report=compare(info,primary,aligned,primary,shifted)
probabilities=[w['probability'] for w in aligned if isinstance(w.get('probability'),(int,float))]
median=statistics.median(probabilities) if probabilities else None
report.update(median_model_probability=median,
    primary_prediction='scribe-short-vocals',alignment_prediction='scribe-short-acoustic-align',
    alignment_text_origin='Scribe unprompted audio transcription, not the previous lyrics',
    independent_invalid_word_count=sum(not valid(w,70) for w in aligned),
    verification_scope='Line onset consistency, not independently verified word durations',
    source_sha256=info['source_sha256'])
report['first_pass']=report['first_pass'] and median is not None and median>=.5
report['short_gate_passed']=report['short_gate_passed'] and report['first_pass']
report['limitations'].append('The separate timing model receives Scribe text; it does not independently recognize the lyrics.')
t.save(t.FOLDER/'scribe-acoustic-quality.json',report)
print(json.dumps(report,indent=2))
