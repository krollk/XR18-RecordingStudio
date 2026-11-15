import array
import copy
import wave
from pathlib import Path
import pytest
from studio.reference_mix import cue_events,mix_options
from studio.storage import StudioError
from studio.service import Studio
from test_song_reference_store import fixture


def arrangement():
    song={'meter':'4/4','pulse':'dotted','arrangement':{'sections':[
        {'id':'a','name':'Verse','bars':2},{'id':'b','name':'Chorus','bars':2}], 'cues':[]}}
    anchors=[{'section_id':sid,'bar':bar,'beat':beat,'seconds':offset+(bar-1)*2+(beat-1)*.5}
             for sid,offset in [('a',0),('b',4)] for bar in (1,2) for beat in (1,2,3,4)]
    return song,{'anchors':anchors}


def test_cues_use_recording_bars_and_custom_override():
    song,mapping=arrangement();original=copy.deepcopy(song)
    clips={'Chorus':{'path':'chorus.wav','seconds':1},'Break':{'path':'break.wav','seconds':1}}
    events,warnings=cue_events(song,mapping,clips)
    assert events==[{'seconds':2,'text':'Chorus','path':'chorus.wav'}]
    assert 'first section' in warnings[0] and song==original
    song['arrangement']['cues']=[{'section_id':'a','bar':2,'text':'Break'}]
    assert cue_events(song,mapping,clips)[0][0]['text']=='Break'


def test_incomplete_or_overlong_cues_are_not_guessed():
    song,mapping=arrangement();clips={'Chorus':{'path':'x','seconds':2.1}}
    assert not cue_events(song,mapping,clips)[0]
    clips['Chorus']['seconds']=1;mapping['anchors'].pop(5)
    events,warnings=cue_events(song,mapping,clips)
    assert not events and 'not mapped' in warnings[-1]


@pytest.mark.parametrize('options',[{'reference_volume':float('nan')},{'voice_volume':2},{'route':'both'},
    {'reference':False,'click':False,'voice':False},{'click':1}])
def test_rejects_invalid_or_silent_mix(options):
    with pytest.raises(StudioError):mix_options(options)


def write_wav(path,rate,channels,samples):
    with wave.open(str(path),'wb') as output:
        output.setparams((channels,2,rate,0,'NONE','not compressed'))
        output.writeframes(array.array('h',samples).tobytes())


def test_render_levels_routing_and_cue_sample_alignment(config,fake_engine,monkeypatch,tmp_path):
    studio=Studio(config,fake_engine);song,mapping,_=fixture(studio);store=studio.songs.reference.store
    sid=song['arrangement']['sections'][0]['id']
    song['arrangement']['cues']=[{'id':'cue','section_id':sid,'bar':1,'text':'Check'}]
    mapping['anchors']=[{'seconds':.1+(beat-1)*.1,'section_id':sid,'bar':1,'beat':beat} for beat in range(1,5)]
    mapping['anchors'].append({'seconds':.5,'section_id':sid,'bar':2,'beat':1})
    store.import_map(song,mapping)
    rate=8000;clip=tmp_path/'cue.wav';write_wav(clip,rate,1,[10000]*400)
    def decode(command,**kwargs):write_wav(Path(command[-1]),rate,2,[10000,10000]*8000)
    monkeypatch.setattr('studio.song_reference_store.subprocess.run',decode)
    options={'reference':True,'click':False,'voice':True,'reference_volume':.4,'voice_volume':.5,'route':'left'}
    path,frames,result=store.render(song,rate,True,False,options,{'Check':{'path':str(clip),'seconds':.05}})
    with wave.open(str(path)) as wav:samples=array.array('h',wav.readframes(frames))
    assert frames==8000 and all(v==0 for v in samples[1::2])
    assert abs(samples[0]-2000)<=1
    assert abs(samples[800*2]-3500)<=1 and abs(samples[1200*2]-2000)<=1
    assert result['anchors']==mapping['anchors']
    options.update(reference=False,voice=False,click=True,click_volume=.5,route='right')
    click_path,_,_=store.render(song,rate,False,True,options,{})
    assert click_path!=path
    with wave.open(str(click_path)) as wav:click=array.array('h',wav.readframes(frames))
    assert all(v==0 for v in click[::2]) and max(abs(v) for v in click[1::2])>0
    assert not any(click[:1600])
