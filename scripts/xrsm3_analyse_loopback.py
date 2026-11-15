"""Measure reference/click transport against the captured XR18 return."""
import json, sys
from pathlib import Path
import numpy as np
from scipy.signal import correlate
root=Path('/home/xradmin/xrsm-3'); results=[]
for name in ('constant','variable','real','realnav'):
    directory=root/name
    if '--partial' in sys.argv and not (directory/'return.npy').exists(): continue
    capture=np.load(directory/'return.npy',mmap_mode='r')
    beats=np.loadtxt(root/(name+'.beats'),dtype=np.int64)
    frames=48*48000 if name!='real' else (root/'reference.f32').stat().st_size//4
    events=[json.loads(line) for line in (directory/'events.jsonl').read_text().splitlines()]
    events=[dict(output_frame=0,source_frame=0,paused=False)]+events+[dict(output_frame=frames)]
    expected=[]; pauses=[]
    for start,end in zip(events,events[1:]):
        count=end['output_frame']-start['output_frame']
        if start['paused']:
            pauses.append([start['output_frame'],end['output_frame']]);continue
        selected=beats[(beats>=start['source_frame'])&(beats<start['source_frame']+count)]
        expected.extend((selected-start['source_frame']+start['output_frame']).tolist())
    expected=np.array(expected,dtype=np.int64)
    active=np.flatnonzero(np.abs(capture[:,1])>20000)
    observed=active[np.r_[True,np.diff(active)>480]]
    assert len(observed)==len(expected),(name,len(observed),len(expected))
    latency=observed-expected
    result={'name':name,'matched_clicks':len(expected),'offset_frames_min':int(latency.min()),
            'offset_frames_max':int(latency.max()),'offset_span_frames':int(np.ptp(latency)),
            'first_to_last_offset_change_frames':int(latency[-1]-latency[0]),'pause_checks':[]}
    # Threshold onset is one/few samples after the mathematical click boundary.
    offset=int(np.median(latency))
    for a,b in pauses:
        interior=capture[a+offset+512:b+offset-512]
        peak=int(np.max(np.abs(interior)))
        result['pause_checks'].append({'output_start':a,'output_end':b,'interior_max_abs':peak})
        assert peak<100
    assert np.ptp(latency)<=2,result
    if name in ('real','realnav'):
        audio=np.memmap(root/'reference.f32',dtype='<f4',mode='r')
        comparisons=[]
        for second in ((5,90,180,270,350,375) if name=='real' else (5,12,16,26,30,42)):
            at=second*48000;width=4096;radius=128
            event=next(s for s,e in zip(events,events[1:]) if s['output_frame']<=at<e['output_frame'])
            source=event['source_frame']+at-event['output_frame']
            template=np.asarray(audio[source:source+width],dtype=np.float64)
            near=at+offset-radius
            segment=np.asarray(capture[near:at+offset+width+radius,0],dtype=np.float64)
            correlation=correlate(segment,template,mode='valid',method='fft')
            best=int(np.argmax(correlation));candidate=segment[best:best+width]
            coefficient=float(np.dot(candidate,template)/(np.linalg.norm(candidate)*np.linalg.norm(template)))
            comparisons.append({'output_second':second,'source_frame':source,'reference_offset_frames':near+best-at,
                                'relative_to_click_threshold_frames':best-radius,'correlation':coefficient})
            assert coefficient>.99,comparisons[-1]
        result['audio_windows']=comparisons
    results.append(result)
(root/'synchronisation-analysis.json').write_text(json.dumps(results,indent=2))
print(json.dumps(results,indent=2))
