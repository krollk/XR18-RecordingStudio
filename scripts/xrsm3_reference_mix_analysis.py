"""Compare physical USB return with the exact integrated reference+click render."""
import json, sys, os
from pathlib import Path
import numpy as np
from scipy.io import wavfile
from scipy.signal import correlate

root=Path(os.environ['XRSM3_MIX_EVIDENCE']) if 'XRSM3_MIX_EVIDENCE' in os.environ else Path('/home/xradmin/xrsm-3/reference-mix')/('hardware'+(sys.argv[1] if len(sys.argv)>1 else ''))
report=json.loads((root/'report.json').read_text())
rate,source=wavfile.read(root/'rendered.wav' if 'XRSM3_MIX_EVIDENCE' in os.environ else report['rendered'])
captured_rate,captured=wavfile.read(root/'return.wav')
assert rate==captured_rate==48000
source=source.astype(np.float64);captured=captured.astype(np.float64)
start=2*rate;size=rate//2
match=correlate(captured[:,0],source[start:start+size,0],mode='valid',method='fft')
offset=int(np.argmax(match))-start
results=[]
for second in (2,3,10,20,30,40,46):
    a=second*rate;b=a+size
    for channel in (0,1):
        expected=source[a:b,channel];actual=captured[offset+a:offset+b,channel]
        correlation=float(np.corrcoef(expected,actual)[0,1])
        assert correlation>.99999,(second,channel,correlation)
        results.append({'source_seconds':second,'channel':channel+17,'correlation':correlation})
channel_difference=float(np.max(np.abs(captured[:,0]-captured[:,1])))
stereo_correlation=float(np.corrcoef(captured[:,0],captured[:,1])[0,1])
assert stereo_correlation>.99999
lag_scores={lag:float(np.dot(captured[2:-2,0],captured[2+lag:len(captured)-2+lag,1])) for lag in range(-2,3)}
assert max(lag_scores,key=lag_scores.get)==0
result={'capture_offset_frames':offset,'offset_is_capture_lead_in_not_measured_latency':True,
        'windows':results,'maximum_stereo_difference_24bit_units':channel_difference/256,
        'stereo_correlation':stereo_correlation,'best_stereo_lag_frames':0,
        'reference_and_click_verified_as_one_render':True}
_,navigation=wavfile.read(root/'navigation.wav')
navigation=navigation[:,0].astype(np.float64)
navigation_checks=[]
for event in report['events']:
    start=round(event['seconds']*rate)+2400;size=4800
    expected=source[start:start+size,0]
    centered=expected-expected.mean()
    numerator=correlate(navigation,centered,mode='valid',method='fft')
    sums=np.r_[0.,np.cumsum(navigation)]
    squares=np.r_[0.,np.cumsum(navigation*navigation)]
    energy=squares[size:]-squares[:-size]-(sums[size:]-sums[:-size])**2/size
    denominator=np.sqrt(np.maximum(energy,0)*np.dot(centered,centered))
    matches=np.divide(numerator,denominator,out=np.zeros_like(numerator),where=denominator>0)
    found=int(np.argmax(matches))
    coefficient=float(np.corrcoef(expected,navigation[found:found+size])[0,1])
    assert coefficient>.99999,(event,coefficient)
    navigation_checks.append({'source_seconds':event['seconds'],'captured_frame':found,'correlation':coefficient})
assert all(a['captured_frame']<b['captured_frame'] for a,b in zip(navigation_checks,navigation_checks[1:]))
result['physical_seek_segments']=navigation_checks
(root/'physical-analysis.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result))
