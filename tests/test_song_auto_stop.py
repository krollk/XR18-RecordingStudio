import asyncio
import copy
from dataclasses import replace

import pytest

from studio.engine import Engine
from studio.service import Studio
from studio.storage import StudioError, track_filename
from studio.wav import inspect_wav
from test_songs import song, plan_for
from test_song_record_start import CombinedEngine, start_payload
from test_stereo_return import stereo_peer


def short_song():
    value = song()
    value['bpm'] = 300
    value['arrangement']['cues'] = []
    value['arrangement']['sections'] = [
        {'id':'a','name':'Intro','bars':1,'bpm':300,'meter':'2/4','spoken_label':'Intro','lyrics':[]},
        {'id':'b','name':'End','bars':1,'bpm':240,'meter':'3/4','spoken_label':'End','lyrics':[]}]
    return value


async def test_section_jump_preserves_run_and_absolute_bars_with_two_destination_bars(
        config, fake_engine, native_process):
    value = short_song()
    value['arrangement']['sections'][0]['bars'] = 8
    plan = await plan_for(config, fake_engine, value, count_in='off', stop_at_end=True)
    engine = Engine(config.socket)
    await engine.call('song-start', run_id='navigation', rate=48000, **plan)

    async def position(phase, section, count_bar=None):
        for _ in range(400):
            current = await engine.call('status')
            row = current['song_position']
            if (row['phase'], row['section_id']) == (phase, section) and (
                    count_bar is None or row['count_in_bar'] == count_bar):
                assert current['song_run_id'] == 'navigation'
                return row
            await asyncio.sleep(.01)
        pytest.fail(f"Did not reach {phase} in section {section}")

    try:
        await position('song', 'a')
        with pytest.raises(StudioError, match='navigable'):
            await engine.call('song-jump', run_id='old', section=1)
        with pytest.raises(StudioError, match='playing arrangement'):
            await engine.call('song-jump', run_id='navigation', section=2)
        await engine.call('song-jump', run_id='navigation', section=1)
        first = await position('count-in', 'b', 1)
        second = await position('count-in', 'b', 2)
        verse = await position('song', 'b')
        assert first['bpm'] == 240 and first['meter'] == '3/4' and first['count_in_bars'] == 2
        assert (second['bar_frame'] - first['bar_frame']) == 36000
        assert (verse['bar_frame'] - first['bar_frame']) == 72000
        assert (verse['song_bar'], verse['section_bar'], verse['total_bars']) == (9, 1, 9)
        await engine.call('song-jump', run_id='navigation', section=1)
        restarted = await position('count-in', 'b', 1)
        assert restarted['audible_frame'] > verse['audible_frame']
        await engine.call('song-jump', run_id='navigation', section=0)
        beginning = await position('count-in', 'a', 1)
        assert beginning['bpm'] == 300 and beginning['meter'] == '2/4'
        assert (await position('song', 'a'))['song_bar'] == 1
    finally:
        await engine.call('stop')


@pytest.mark.parametrize('options', [
    {'stop_at_end':'yes'}, {'record_tail_seconds':True}, {'record_tail_seconds':-1},
    {'record_tail_seconds':31}, {'record_tail_seconds':1.5}])
async def test_invalid_end_settings_are_rejected(config, fake_engine, options):
    with pytest.raises(StudioError, match='whole seconds'):
        await plan_for(config, fake_engine, **options)


async def test_defaults_manual_and_preview_capture_do_not_auto_stop(config, fake_engine):
    assert not (await plan_for(config, fake_engine))['stop_at_end']
    value = song(); value['arrangement'] = None
    with pytest.raises(StudioError, match='arrangement'):
        await plan_for(config, fake_engine, value, stop_at_end=True)
    studio = Studio(config, fake_engine)
    for mode in ('preview', 'capture'):
        ready = await studio.songs.prepare({'song':song(), mode:True,
            'options':{'voice':False,'stop_at_end':True,'record_tail_seconds':5}})
        assert not studio.songs.prepared[ready['token']]['timeline']['stop_at_end']


@pytest.mark.parametrize('kind', ['complete', 'wrong-run', 'error'])
async def test_monitor_commits_only_successful_matching_auto_completion(config, stereo_peer, kind):
    stereo_peer['allow_usb'] = True
    before = copy.deepcopy(stereo_peer['values'])
    engine = CombinedEngine(); studio = Studio(replace(config,mixer_ip='127.0.0.1'),engine)
    ready = await studio.songs.prepare({'song':song(),'options':{'voice':False,'stop_at_end':True,'record_tail_seconds':5}})
    run = await studio.command('songs', start_payload(ready['token']))
    assert studio.active['song']['stop_at_end'] and studio.active['song']['record_tail_seconds']==5
    original = engine.call
    async def ended(command, **values):
        result = await original(command, **values)
        if command == 'status':
            result.update(mode='idle',song_auto_finished=True,song_run_id='stale' if kind=='wrong-run' else run['run_id'])
            if kind=='error': result['error']='Disk write failed'
        return result
    engine.call = ended
    monitor = asyncio.create_task(studio._monitor())
    try:
        for _ in range(100):
            if studio.state=='idle': break
            await asyncio.sleep(.02)
        assert studio.state=='idle'
    finally:
        monitor.cancel()
        with pytest.raises(asyncio.CancelledError): await monitor
    assert stereo_peer['values']==pytest.approx(before)
    if kind=='complete':
        assert not studio.error
        assert studio.storage.manifest('Together','take-0001')['status']=='complete'
    else:
        assert studio.error
        with pytest.raises(StudioError): studio.storage.manifest('Together','take-0001')


@pytest.mark.parametrize('count,tail', [('off',0), ('1',1), ('2',0), ('4',1)])
async def test_native_stops_after_changed_meter_and_recorded_tail(config, fake_engine, native_process, tmp_path, count, tail):
    value = short_song(); before=copy.deepcopy(value)
    plan = await plan_for(config,fake_engine,value,count_in=count,stop_at_end=True,record_tail_seconds=tail)
    engine = Engine(config.socket)
    channels=[{'input':n} for n in (1,17,18)]
    await engine.call('song-start',rate=48000,run_id='auto',**plan,
        recording={'directory':str(tmp_path),'channels':channels})
    await engine.call('song-nudge',run_id='auto',delta=-1)
    tail_positions=[]
    for _ in range(300):
        state=await engine.call('status')
        if state['song_ending']: tail_positions.append(state)
        if state['mode']=='idle': break
        await asyncio.sleep(.02)
    assert state['mode']=='idle' and state['song_auto_finished'] and not state['error'] and state['xruns']==0
    assert tail_positions and tail_positions[0]['song_position']['phase']=='completed'
    end_frame=tail_positions[0]['song_position']['bar_frame']
    assert end_frame/48000+tail <= state['seconds'] <= end_frame/48000+tail+.2
    assert value==before
    result=await engine.call('stop')
    after=await engine.call('status')
    assert after['frames'] == result['frames'] == state['frames'] > 0
    for status in (result, after):
        assert status['mode'] == 'idle' and status['song_recording'] is False
        assert status['song_auto_finished']
    for c in channels: assert inspect_wav(tmp_path/track_filename(c))['frames']==result['frames']


async def test_native_manual_stop_during_tail_cancels_auto_and_restart_resets(config, fake_engine, native_process, tmp_path):
    plan=await plan_for(config,fake_engine,short_song(),count_in='off',stop_at_end=True,record_tail_seconds=30)
    engine=Engine(config.socket)
    await engine.call('song-start',rate=48000,run_id='manual',**plan,
        recording={'directory':str(tmp_path),'channels':[{'input':17},{'input':18}]})
    for _ in range(150):
        state=await engine.call('status')
        if state['song_ending']: break
        await asyncio.sleep(.02)
    assert state['record_tail_remaining_seconds']>29
    with pytest.raises(StudioError): await engine.call('song-nudge',run_id='manual',delta=1)
    state=await engine.call('stop')
    assert not state['song_auto_finished'] and state['seconds']<3
    assert state['mode'] == 'idle' and state['song_recording'] is False
    assert state['frames'] == inspect_wav(tmp_path / 'ch-17.wav')['frames']
    plan['stop_at_end']=False
    await engine.call('song-start',rate=48000,run_id='next',**plan)
    await asyncio.sleep(1.35)
    state=await engine.call('status')
    assert state['mode']=='songs' and state['song_position']['phase']=='completed'
    assert not state['song_ending'] and not state['song_auto_finished'] and state['record_tail_remaining_seconds']==0
    await engine.call('stop')


async def test_native_play_only_stops_without_waiting_for_recording_tail(config, fake_engine, native_process):
    plan=await plan_for(config,fake_engine,short_song(),count_in='off',stop_at_end=True,record_tail_seconds=30)
    engine=Engine(config.socket)
    await engine.call('song-start',rate=48000,run_id='play',**plan)
    await asyncio.sleep(1.4)
    state=await engine.call('status')
    assert state['mode']=='idle' and state['song_auto_finished'] and not state['song_recording']
    assert not state['error']


async def test_native_recording_joined_after_song_start_uses_tail(config, fake_engine, native_process, tmp_path):
    plan=await plan_for(config,fake_engine,short_song(),count_in='off',stop_at_end=True,record_tail_seconds=1)
    engine=Engine(config.socket)
    await engine.call('song-start',rate=48000,run_id='join',**plan)
    await asyncio.sleep(.2)
    await engine.call('song-record',rate=48000,run_id='join',directory=str(tmp_path),channels=[{'input':1},{'input':17},{'input':18}])
    for _ in range(150):
        state=await engine.call('status')
        if state['mode']=='idle': break
        await asyncio.sleep(.02)
    assert state['song_auto_finished'] and not state['error'] and 1.8<state['seconds']<2.3
    result=await engine.call('stop')
    after=await engine.call('status')
    assert after['mode'] == result['mode'] == 'idle'
    assert not after['song_recording'] and not result['song_recording']
    assert inspect_wav(tmp_path/'ch-01.wav')['frames']==result['frames']==after['frames']==state['frames']


@pytest.mark.parametrize('native_process',[96000],indirect=True)
async def test_native_failure_during_tail_remains_an_error(config, fake_engine, native_process, tmp_path):
    plan=await plan_for(config,fake_engine,short_song(),count_in='off',stop_at_end=True,record_tail_seconds=5)
    engine=Engine(config.socket)
    await engine.call('song-start',rate=48000,run_id='fail-tail',**plan,
        recording={'directory':str(tmp_path),'channels':[{'input':17},{'input':18}]})
    for _ in range(150):
        state=await engine.call('status')
        if state['mode']=='idle': break
        await asyncio.sleep(.02)
    assert state['mode']=='idle' and state['song_ending'] and 'disconnection' in state['error']
    assert not state['song_auto_finished']
