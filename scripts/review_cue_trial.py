"""Summarize cached Cue evidence without submitting any paid/model requests."""
import json,os,pwd,statistics,zipfile
from pathlib import Path
from song_forced_quality import assess
ROOT=Path('/var/lib/xr18-studio/song-playability/20261112/sanctuary-cue-v1')
JOB=Path('/var/lib/xr18-studio/song-cloud-jobs/75751bbd-52da-44b6-ae49-4ea06d176d40')
def read(p):return json.loads(p.read_text())
def save(p,v):p.write_text(json.dumps(v,indent=2,ensure_ascii=False))
def main():
    job=read(JOB/'job.json');prior={r['line_number']:r for r in job['quality']['lyrics']}
    qualities={}
    for folder in ROOT.iterdir():
        if not folder.is_dir() or not (folder/'response.json').exists():continue
        info=read(folder/'input.json')
        q=assess(info['source_rows'],read(folder/'response.json'),info['offset_seconds'],info['duration_seconds'],prior)
        save(ROOT/(folder.name+'-quality.json'),q);qualities[folder.name]=q
    result=[]
    for number in [1,9,17,18,27,31,33,35,39,40,46,49,50,51,52]:
        mode={1:'opening',33:'bridge',40:'outro'}.get(number,'line-'+str(number))
        pair=[next(r for r in qualities[m]['lines'] if r['line_number']==number) for m in (mode,mode+'-check')]
        onset=abs(pair[0]['start_seconds']-pair[1]['start_seconds'])
        ending=abs(pair[0]['end_seconds']-pair[1]['end_seconds'])
        reasons=list(dict.fromkeys(s for r in pair for s in r['rejection_reasons']))
        if onset>.15:reasons.append('Changing crop context moved onset by more than 0.15 seconds.')
        if ending>.3:reasons.append('Changing crop context moved ending by more than 0.30 seconds.')
        for m,r in zip((mode,mode+'-check'),pair):
            info=read(ROOT/m/'input.json')
            if r['start_seconds']-info['offset_seconds']<.15:reasons.append('Onset is pinned to the crop edge.')
            if info['offset_seconds']+info['duration_seconds']-r['end_seconds']<.08:reasons.append('Ending is pinned to the crop edge.')
        result.append({'line_number':number,'mode':mode,'accepted':not reasons,'reasons':reasons,
            'start_seconds':pair[0]['start_seconds'],'end_seconds':pair[0]['end_seconds'],
            'onset_difference_seconds':round(onset,4),'ending_difference_seconds':round(ending,4),
            'mean_losses':[round(statistics.mean(r['word_losses']),3) for r in pair]})
    save(ROOT/'decisions.json',result)
    target=Path('/home/xradmin/sanctuary-cue-evidence.zip')
    with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:
        for p in ROOT.rglob('*.json'):z.write(p,str(p.relative_to(ROOT)))
    target.chmod(0o600);os.chown(target,1000,1000)
    print(json.dumps(result,indent=2))
if __name__=='__main__':main()
