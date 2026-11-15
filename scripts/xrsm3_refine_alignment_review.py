"""Refine map caveats from independent evidence; never alter musical anchors."""
import copy,json
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1]/'artifacts/xrsm-3/alignment-review'
OLD=ROOT.parent/'timing-maps'
names={'Whiskey In The Jar':'whiskey','Sympathy for the Devil':'sympathy','Motorcycle Emptiness':'motorcycle','Hypersonic Missiles':'hypersonic'}
def nearest(query,target):
    a=np.asarray(target);q=np.asarray(query);i=np.searchsorted(a,q)
    return np.minimum(abs(q-a[np.clip(i-1,0,len(a)-1)]),abs(q-a[np.clip(i,0,len(a)-1)]))
reports=[]
for song in json.loads((OLD/'songs.json').read_text()):
    if song['title'] not in names:continue
    name=names[song['title']];key=song['audio_quality']['source_manifest']['audio_sha256']
    original=json.loads((OLD/key/'timing-map.json').read_text());updated=copy.deepcopy(original)
    runs=[json.loads((ROOT/f'{name}-{offset}.json').read_text()) for offset in ('0','7.13')]
    notes=[];rows=[]
    for section in song['arrangement']['sections']:
        anchors=[a for a in original['anchors'] if a['section_id']==section['id']]
        ts=np.array([a['seconds'] for a in anchors]);pos=np.array([a['beat'] for a in anchors])
        scores=[]
        for run in runs:
            # The cropped run cannot verify the omitted intro or its immediate edge.
            mask=ts>=run['input_offset_seconds']+(3 if run['input_offset_seconds'] else 0)
            if not np.any(mask):continue
            q=ts[mask];p=pos[mask]
            phase=[float(np.mean(nearest(q[p==n],run['downbeats'])<=.06)) if np.any(p==n) else 0 for n in (1,2,3,4)]
            scores.append({'offset':run['input_offset_seconds'],'compared':len(q),
                'pulse_agreement':float(np.mean(nearest(q,run['beats'])<=.06)),
                'downbeat_phase_support':phase})
        pulse=bool(scores) and all(s['pulse_agreement']>=.95 for s in scores)
        bar=pulse and all(s['downbeat_phase_support'][0]>=.85 and s['downbeat_phase_support'][0]-max(s['downbeat_phase_support'][1:])>=.25 for s in scores)
        if bar:
            note='Beat pulses and bar-one phase are corroborated by the independent full-mix tracker and its shifted-context check (60 ms comparison window). This is model agreement, not a listening-certified score.'
            outcome='pulse_and_bar_phase_corroborated'
        elif pulse:
            note='Beat pulse phase is corroborated independently. Bar-one remains uncertain: the downbeat model also supports another beat within the bar.'
            outcome='pulse_corroborated_bar_phase_uncertain'
        else:
            note='Local beat/bar phase remains uncertain because the independent tracker does not consistently agree with the current anchors.'
            outcome='local_phase_uncertain'
        if name=='sympathy' and any(92.9<=t<=116.3 for t in ts):
            note+=' Between about 92.9 and 116.3 seconds the full-mix model favours a half-beat alternative, while the separated-drum classical tracker favours the existing phase. Both phases contain transients; no unsupported half-beat correction was applied.'
        if len(ts) and abs(section.get('start_seconds',ts[0])-ts[0])>.1:
            note+=f' Your revised count places this section at {ts[0]:.2f}s, versus {section["start_seconds"]:.2f}s in earlier metadata. Your count is retained; musical-form identity at this boundary is not independently verified.'
        else:note+=' Your section name and bar count are retained; named musical-form identity is not independently verified.'
        covered=len(anchors)//4
        if covered<section['bars']:note+=f' Only {covered} of {section["bars"]} bars have complete supplied anchors; the remaining ending is audio-only.'
        notes.append({'section_id':section['id'],'note':note})
        rows.append({'id':section['id'],'name':section['name'],'outcome':outcome,'scores':scores})
    updated['review']['summary']='Independent beat/downbeat cross-check completed against the exact audio. Corroborated grid regions and remaining local phase disputes are listed below. Your saved arrangement is unchanged.'
    updated['review']['sections']=notes
    updated['review']['limitations']=[
        'Agreement between the original structure model and Beat This! final0 supports timing but is not ground-truth proof; the shifted-context run is a repeatability check, not a third independent model.',
        'No global half-beat shift, bar renumbering, or section edit was applied. All existing beat anchors are preserved where evidence is conflicting.',
        'Section labels follow your revised arrangement. Earlier lyric/section timestamps cannot independently verify those revised musical-form boundaries.',
        'Unmeasured endings remain audio-only. The independent model offers tail candidates, but their continuity/bar phase has not been sufficiently established to publish extra clicks.',
        'No full-song human listening verification is claimed. The map remains unverified and requires acknowledgement before playback.']
    assert updated['anchors']==original['anchors'] and updated['structure_sha256']==original['structure_sha256']
    (ROOT/f'{name}-reviewed-map.json').write_text(json.dumps(updated,indent=2))
    report={'title':song['title'],'audio_sha256':key,'anchor_times_and_positions_unchanged':True,'sections':rows}
    reports.append(report)
    print(json.dumps({'title':song['title'],'corroborated_pulse_and_bar':sum(r['outcome']=='pulse_and_bar_phase_corroborated' for r in rows),
        'pulse_only':sum(r['outcome']=='pulse_corroborated_bar_phase_uncertain' for r in rows),
        'local_phase_uncertain':[r['name'] for r in rows if r['outcome']=='local_phase_uncertain']}))
(ROOT/'refined-review-report.json').write_text(json.dumps(reports,indent=2))
