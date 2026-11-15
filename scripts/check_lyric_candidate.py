"""Read-only validation of cloud lyric evidence on the Pi."""
import json
import sys
import song_replicate_trial as trial
from qwen_lyric_quality import compare, reconcile

def read(name):
    value=json.loads((trial.FOLDER/(name+'.json')).read_text())
    if value['status']!='succeeded': raise ValueError('Missing successful cloud result')
    return value['output']

def scribe(name):
    return [{'word':w['text'],'start':w['start'],'end':w['end']}
            for w in read(name)['words'] if w['type']=='word']

def main():
    independent_name=sys.argv[1] if len(sys.argv)>1 else 'specialist-context-whisperx'
    primary=scribe('scribe-short-vocals')
    independent=[w for s in read(independent_name)['segments'] for w in s['words']]
    info=json.loads((trial.FOLDER/'context-input.json').read_text())
    fixed=reconcile(info,primary,independent,'Scribe and WhisperX')
    shifted=scribe('scribe-short-shifted') if (trial.FOLDER/'scribe-short-shifted.json').exists() else None
    report=compare(fixed,primary,independent,primary,shifted)
    report.update(independent_prediction=independent_name,
                  primary_prediction='scribe-short-vocals', source_sha256=info['source_sha256'])
    trial.save(trial.FOLDER/'scribe-short-reconciled.json',fixed)
    trial.save(trial.FOLDER/'scribe-short-quality.json',report)
    print(json.dumps(report,indent=2))

if __name__=='__main__':main()
