import json,numpy as np
from pathlib import Path
from scipy.io import wavfile
from scipy.signal import correlate
root=Path('artifacts/xrsm-3/listener-verification');r=json.loads((root/'report.json').read_text());rate,source=wavfile.read(root/'reference.wav');cr,capture=wavfile.read(root/'count-in.wav');assert rate==cr==48000
source=source.astype(float).mean(axis=1);actual=capture[:,0].astype(float)/65536
n=7*rate;t=np.arange(n)/rate;expected=np.zeros(n);padding=r['count_in_padding'];take=min(n-padding,len(source));expected[padding:padding+take]=source[:take]*.325
plan=r['count_in_plan'];a=r['count_in_alignment'];c=plan['count_in'];origin=plan['anchors'][0]['seconds']
scale=158/a["bpm"]  # Synthetic fixture base BPM from test_songs.song().
def pulse(at,down):
 age=t-at;mask=(age>=0)&(age<.018);expected[mask]+=.2*.6*32768*np.sin(2*np.pi*(1760 if down else 880)*age[mask])*np.exp(-240*age[mask])
count=round((c['end']-c['start'])/c['interval']);assert count==16
for i in range(count):pulse(c['start']+i*c['interval'],i%c['beats']==0)
for beat in plan['anchors']:pulse(origin+(beat['seconds']-origin)*scale+a['offset_seconds'],beat['beat']==1)
for cue in plan['cues']:
 at=cue['seconds'] if cue.get('fixed') else origin+(cue['seconds']-origin)*scale+a['offset_seconds']
 sr,speech=wavfile.read(root/Path(cue['path']).name);assert sr==rate
 idx=round(at*rate);length=min(len(speech),n-idx)
 if idx>=0 and length>0:expected[idx:idx+length]+=speech[:length].astype(float)*.225
lag=int(np.argmax(correlate(actual,expected,mode='valid',method='fft')));window=actual[lag:lag+n]
corr=float(np.corrcoef(expected,window)[0,1]);assert corr>.99999,corr
result={'count_in_bars':4,'count_in_clicks':count,'first_section_seconds_on_padded_timeline':c['end'],'waveform_correlation':corr,'capture_offset_frames':lag,'offset_is_not_latency':True,'reference_clicks_and_first_section_announcement_match':True}
(root/'count-in-waveform-analysis.json').write_text(json.dumps(result,indent=2));print(json.dumps(result))

