"""Compare independent pulse and bar-phase evidence without editing maps."""
import json
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1]/'artifacts/xrsm-3/alignment-review'
OLD=ROOT.parent/'timing-maps'
names={'Whiskey In The Jar':'whiskey','Sympathy for the Devil':'sympathy','Motorcycle Emptiness':'motorcycle','Hypersonic Missiles':'hypersonic'}
def distances(query,target):
    target=np.asarray(target);query=np.asarray(query);i=np.searchsorted(target,query)
    l=np.clip(i-1,0,len(target)-1);r=np.clip(i,0,len(target)-1)
    j=np.where(abs(target[l]-query)<=abs(target[r]-query),l,r)
    return target[j]-query
reports=[]
for song in json.loads((OLD/'songs.json').read_text()):
    if song['title'] not in names:continue
    name=names[song['title']];key=song['audio_quality']['source_manifest']['audio_sha256'];folder=OLD/key
    path=folder/'music-playability-evidence.json'
    original=json.loads(path.read_text())['structure'] if path.exists() else json.loads((folder/'structure.json').read_text())
    runs=[json.loads((ROOT/f'{name}-{offset}.json').read_text()) for offset in ('0','7.13')]
    b=np.array(original['beats']);p=np.array(original['beat_positions']);midpoints=(b[1:]+b[:-1])/2
    report={'title':song['title'],'audio_sha256':key,'sections':[],'run_comparison':[]}
    for run in runs:
        mask=b>=run['input_offset_seconds']+3
        delta=distances(b,run['beats']);down_delta=distances(b,run['downbeats'])
        report['run_comparison'].append({'offset':run['input_offset_seconds'],'existing_beat_agreement_60ms':float(np.mean(abs(delta[mask])<=.06)),
            'midbeat_agreement_60ms':float(np.mean(abs(distances(midpoints[midpoints>=run['input_offset_seconds']+3],run['beats']))<=.06)),
            'median_signed_difference_seconds':float(np.median(delta[mask])),
            'downbeat_support_by_existing_beat_number':[float(np.mean(abs(down_delta[mask&(p==n)])<=.06)) for n in (1,2,3,4)]})
    repeat=distances(runs[0]['beats'],runs[1]['beats']);rb=np.asarray(runs[0]['beats'])
    report['repeat_beat_agreement_40ms']=float(np.mean(abs(repeat[rb>=10.13])<=.04))
    index=0
    for section in song['arrangement']['sections']:
        start=index;end=min(index+section['bars']*4,len(b));index+=section['bars']*4
        ts=b[start:end];pos=p[start:end]
        if not len(ts):continue
        agree=[float(np.mean(abs(distances(ts,r['beats']))<=.06)) for r in runs]
        phase=[[float(np.mean(abs(distances(ts[pos==n],r['downbeats']))<=.06)) if np.any(pos==n) else 0. for n in (1,2,3,4)] for r in runs]
        report['sections'].append({'id':section['id'],'name':section['name'],'start':float(ts[0]),'end':float(ts[-1]),'pulse_agreement':agree,'downbeat_phase_support':phase})
    report['tail']=[{'seconds':float(t),'repeat_delta':float(d)} for t,d in zip(rb,repeat) if t>=b[-1]-.06]
    (ROOT/f'{name}-comparison.json').write_text(json.dumps(report,indent=2));reports.append(report)
    print(json.dumps({k:v for k,v in report.items() if k not in ('sections','tail')}))
(ROOT/'comparison-summary.json').write_text(json.dumps(reports,indent=2))
