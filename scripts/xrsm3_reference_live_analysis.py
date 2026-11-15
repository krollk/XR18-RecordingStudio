"""Independent comparison of silent XR18 loopback with source, cues and adjusted pulses."""
import json
from pathlib import Path
import numpy as np
from scipy.io import wavfile
from scipy.signal import correlate
root=Path(__file__).resolve().parents[1]/'artifacts/xrsm-3/reference-live'
report=json.loads((root/'report.json').read_text());rate,source=wavfile.read(root/'reference.wav')
captured_rate,raw=wavfile.read(root/'return.wav');assert captured_rate==rate==48000
source=source.astype(float).mean(axis=1);captured=raw[:,0].astype(float)/65536
start=int(11*rate);size=rate//2
offset=int(np.argmax(correlate(captured,source[start:start+size],mode='valid',method='fft')))-start
def window(second):
    a=int(second*rate);return a,captured[offset+a:offset+a+size]
gains=[]
for second,expected in ((11,.2),(15,.4)):
    a,actual=window(second);baseline=source[a:a+size]
    gain=float(np.dot(actual,baseline)/np.dot(baseline,baseline));correlation=float(np.corrcoef(actual,baseline)[0,1])
    assert abs(gain-expected)<.002 and correlation>.9999,(second,gain,correlation)
    gains.append({'seconds':second,'measured_gain':gain,'expected_gain':expected,'correlation':correlation})
_,silence=window(8);assert np.max(abs(silence))<1
def pulses(a,n,scale=1,offset_seconds=0):
    t=np.arange(a,a+n)/rate;result=np.zeros(n);origin=report['plan']['anchors'][0]['seconds']
    for anchor in report['plan']['anchors']:
        at=origin+(anchor['seconds']-origin)*scale+offset_seconds;age=t-at;mask=(age>=0)&(age<.018)
        result[mask]+=.2*.6*32768*np.sin(2*np.pi*(1760 if anchor['beat']==1 else 880)*age[mask])*np.exp(-240*age[mask])
    return result
checks=[]
for second,scale,shift in ((19,1,0),(24,1/1.1,.125),(27,1/1.1,.125)):
    a,actual=window(second);expected=pulses(a,len(actual),scale,shift)
    correlation=float(np.corrcoef(actual,expected)[0,1]);assert correlation>.9999,(second,correlation)
    checks.append({'seconds':second,'scale':scale,'offset':shift,'correlation':correlation})
cue=report['plan']['cues'][0];speech_rate,speech=wavfile.read(root/Path(cue['path']).name);assert speech_rate==rate
a=round(cue['seconds']*rate)+2400;n=min(size,len(speech)-2400);assert n>1000
actual=captured[offset+a:offset+a+n];expected=source[a:a+n]*.325+pulses(a,n)+speech[2400:2400+n]*.225
speech_correlation=float(np.corrcoef(actual,expected)[0,1]);assert speech_correlation>.9999,speech_correlation
result={'capture_offset_frames':offset,'capture_offset_is_not_device_latency':True,'live_reference_gain_checks':gains,
    'all_tracks_muted_peak_16bit_units':float(np.max(abs(silence))), 'click_alignment_checks':checks,
    'initial_reference_click_speech_mix_correlation':speech_correlation,
    'live_levels_and_alignment_verified':True}
(root/'physical-analysis.json').write_text(json.dumps(result,indent=2));print(json.dumps(result))
