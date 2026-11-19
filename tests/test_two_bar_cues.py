"""Legacy announcement options must never restore automatic spoken counts."""
import asyncio
import struct
import wave
from unittest.mock import Mock
import pytest
from studio.engine import Engine
from studio.service import Studio
from studio.storage import StudioError
from test_songs import song, plan_for, clock_program

@pytest.mark.parametrize('style', [None, 'one-bar', 'combined', 'two-bar'])
@pytest.mark.parametrize('count', ['off', '1', '2', '4'])
async def test_one_bar_schedule_and_legacy_options(config, fake_engine, clock_program, style, count):
    options = {} if style is None else {'announcement_style': style}
    plan = await plan_for(config, fake_engine, count_in=count, **options)
    assert plan['announcement_style'] == 'one-bar'
    rows = clock_program(plan, advances=160)
    bars = {p['song_bar']: p for p in rows if p['beat']==1 and p['phase']=='song'}
    assert bars[7]['phrase'] == ''
    assert bars[8]['phrase'] == 'Verse one'
    assert bars[24]['phrase'] == 'Bridge' and bars[24]['meter'] == '4/4'
    assert bars[26]['phrase'] == 'Outro' and bars[26]['meter'] == '3/4'
    opening = [p for p in rows if p['phase']=='count-in' and p['beat']==1]
    assert len(opening) == plan['count_in']
    if opening:
        assert opening[-1]['phrase'] == 'Intro'
        assert all(p['phrase']=='' for p in opening[:-1])
    assert all(p['phrase']=='' for p in rows if p['phase']=='completed')

async def test_preparation_only_requests_labels_and_custom_text(config, fake_engine):
    studio = Studio(config, fake_engine)
    value = song()
    value['arrangement']['cues'] = [{'id':'cue','section_id':'intro','bar':1,'text':'1 2 3 4'}]
    studio.songs.speech.prepare = Mock(return_value=({}, []))
    ready = await studio.songs.prepare({'song':value, 'options':{'announcement_style':'two-bar'}})
    phrases = studio.songs.speech.prepare.call_args.args[0]
    assert set(phrases) == {'Intro','Verse one','Bridge','Outro','1 2 3 4'}
    assert studio.songs.prepared[ready['token']]['timeline']['announcement_style']=='one-bar'
    studio.songs.speech.prepare.reset_mock()
    await studio.songs.prepare({'song':value,'options':{'voice':False}})
    studio.songs.speech.prepare.assert_not_called()
    with pytest.raises(StudioError, match='announcement style'):
        await studio.songs.prepare({'song':value,'options':{'announcement_style':'invalid'}})

@pytest.mark.parametrize('style', ['one-bar','combined','two-bar'])
async def test_preview_is_one_bar(config, fake_engine, style):
    studio=Studio(config,fake_engine)
    result=await studio.songs.prepare({'song':song(),'preview':True,'options':{'voice':False,'count_in':'4','announcement_style':style}})
    plan=studio.songs.prepared[result['token']]['timeline']
    assert plan['count_in']==1 and plan['preview'] and not plan['cues']

async def test_short_sections_keep_each_announcement(config, fake_engine, clock_program):
    value=song()
    for section in value['arrangement']['sections']: section['bars']=1
    plan=await plan_for(config,fake_engine,value,count_in='1',announcement_style='two-bar')
    rows=clock_program(plan,advances=24)
    names=[p['phrase'] for p in rows if p['beat']==1][:4]
    assert names==['Intro','Verse one','Bridge','Outro']

async def test_native_ignores_numeric_and_count_bank_clips(config, fake_engine, native_process, tmp_path):
    value=song();value['bpm']=300
    plan=await plan_for(config,fake_engine,value,count_in='1',click=False)
    # The test supplies its own clips, so enable their output after preparation.
    plan['voice_volume'] = 1
    # A short name leaves every subsequent beat free. Inject both legacy clip
    # formats; any automatic count would exceed the small name's peak.
    for name,sample in [('Intro',3000)]+[(str(n),20000) for n in range(1,13)]+[(f'count:300:{n}',25000) for n in range(1,13)]:
        path=tmp_path/(name.replace(':','-')+'.wav')
        with wave.open(str(path),'wb') as audio:
            audio.setparams((1,2,48000,0,'NONE','not compressed'))
            audio.writeframes(struct.pack('<h',sample)*2400)
        plan['clips'][name]=str(path)
    engine=Engine(config.socket)
    for style in ('one-bar','combined','two-bar'):
        plan['announcement_style']=style
        await engine.call('song-start',rate=48000,run_id=style,**plan)
        async with asyncio.timeout(3):
            state = await engine.call('status')
            while state['frames'] < 4 * 48000 * 60 // value['bpm']:
                await asyncio.sleep(.02)
                state = await engine.call('status')
        assert .059 < state['peak_hold'][16] < .061
        assert state['song_position']['omitted_cues']==0
        await engine.call('stop')
