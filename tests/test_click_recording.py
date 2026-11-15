import asyncio
import copy
from dataclasses import replace
from unittest.mock import AsyncMock

import pytest

from studio.click_recording import ClickRecording, TARGET
from studio.engine import Engine
from studio.service import Studio
from studio.storage import StudioError, track_filename
from studio.wav import inspect_wav
from test_stereo_return import stereo_peer
from test_songs import song, plan_for
from conftest import FakeEngine


class DuplexEngine(FakeEngine):
    def __init__(self):
        super().__init__(); self.song_run=''; self.with_song=False

    async def call(self, command, **values):
        if command == 'song-start': self.mode='songs'; self.song_run=values['run_id']
        if command == 'song-record':
            assert self.mode=='songs' and values['run_id']==self.song_run
            result=await super().call('record', **values); self.with_song=True
        elif command == 'song-nudge':
            assert self.mode in ('songs', 'recording') and values['run_id']==self.song_run
            result={'mode':self.mode}
        else: result=await super().call(command, **values)
        return {**result,'song_run_id':self.song_run,'song_position':{'phase':'song','song_bar':5,'audible_frame':48000},'song_clock_ready':bool(self.song_run)}


async def playing(config, stereo_peer):
    stereo_peer['allow_usb']=True
    studio=Studio(replace(config,mixer_ip='127.0.0.1'),DuplexEngine())
    ready=await studio.songs.prepare({'song':song(),'options':{'voice':False}})
    run=await studio.command('songs',{'action':'start','token':ready['token']})
    return studio,run


async def arm(studio, run):
    await studio.command('arm',{'mode':'new','session':'Click capture test','channels':[{'input':1,'name':'Mic'}],
                               'record_click':True,'run_id':run['run_id']})


async def test_disarm_keeps_song_and_recording_stops_both_with_restored_routing(config, stereo_peer):
    before=copy.deepcopy(stereo_peer['values'])
    studio,run=await playing(config,stereo_peer)
    click=copy.deepcopy(stereo_peer['values'])
    await arm(studio,run)
    assert studio.state=='songs' and studio.armed['song_run_id']==run['run_id']
    assert [c['input'] for c in studio.armed['channels']]==[1,17,18]
    assert stereo_peer['values']['/routing/usb/17/pos']==2
    assert all(stereo_peer['values'][p]==v for p,v in click.items() if p not in TARGET)
    await studio.command('disarm',{'run_id':run['run_id']})
    assert studio.state=='songs' and studio.armed is None and stereo_peer['values']==pytest.approx(click)
    await arm(studio,run)
    await studio.command('start',{'run_id':run['run_id']})
    assert studio.state=='recording' and studio.song_running and studio.click_recording.active
    assert studio.active['song']['recorded_click_channels']==[17,18]
    await studio.command('songs',{'action':'nudge','run_id':run['run_id'],'delta':1})
    for action in ('start','stop'):
        with pytest.raises(StudioError): await studio.command(action,{'run_id':'old'})
    await studio.command('songs',{'action':'stop','run_id':run['run_id']})
    assert studio.state=='idle' and not studio.click_recording.active and not studio.click_return.active
    assert stereo_peer['values']==pytest.approx(before)
    saved=studio.storage.manifest('Click capture test','take-0001')
    assert saved['status']=='complete' and saved['frames']==4800 and saved['song_run_id']==run['run_id']
    assert [c['name'] for c in saved['channels']]==['Mic','Click + cues L','Click + cues R']


async def test_record_start_failure_preserves_previous_data_and_restores_every_return(config, stereo_peer):
    before=copy.deepcopy(stereo_peer['values'])
    studio,run=await playing(config,stereo_peer)
    await arm(studio,run)
    studio.engine.fail_record=True
    with pytest.raises(StudioError): await studio.command('start',{'run_id':run['run_id']})
    assert studio.state=='idle' and studio.armed is None and studio.engine.mode=='idle'
    assert stereo_peer['values']==pytest.approx(before)
    assert not studio.click_recording.active and not studio.click_return.active


async def test_routing_failure_rolls_back_and_never_arms(config, stereo_peer):
    studio,run=await playing(config,stereo_peer)
    before=copy.deepcopy(stereo_peer['values'])
    stereo_peer['reject']=('/routing/usb/18/pos',2)
    with pytest.raises(StudioError): await arm(studio,run)
    assert studio.state=='songs' and studio.armed is None
    assert stereo_peer['values']==pytest.approx(before) and not studio.click_recording.active
    await studio.command('songs',{'action':'stop','run_id':run['run_id']})


async def test_routing_recovers_after_restart_and_rejects_other_mixer(config, stereo_peer):
    studio,run=await playing(config,stereo_peer)
    before=copy.deepcopy(stereo_peer['values'])
    await arm(studio,run)
    recovered=ClickRecording(studio.click_recording.path)
    with pytest.raises(OSError): recovered.restore('127.0.0.1','Wrong mixer')
    assert recovered.active
    recovered.restore('127.0.0.1','Stereo-test')
    assert stereo_peer['values']==pytest.approx(before)
    studio.click_recording=recovered
    await studio.command('songs',{'action':'stop','run_id':run['run_id']})


async def test_requires_explicit_active_run_and_no_preview_or_capture(config, stereo_peer):
    studio,run=await playing(config,stereo_peer)
    with pytest.raises(StudioError): await studio.command('arm',{'mode':'new','session':'Test','channels':[{'input':1}]})
    for key in ('capture','preview'):
        studio.songs.session[key]=True
        with pytest.raises(StudioError): await arm(studio,run)
        studio.songs.session[key]=False
    with pytest.raises(StudioError): await arm(studio,{'run_id':'old'})
    await studio.command('songs',{'action':'stop','run_id':run['run_id']})
    assert not studio.click_recording.active


async def test_unconfirmed_restore_keeps_recovery_and_blocks_new_transport(config, stereo_peer):
    studio,run=await playing(config,stereo_peer)
    await arm(studio,run)
    stereo_peer['reject']=('/routing/usb/17/pos',0)
    with pytest.raises(StudioError): await studio.command('songs',{'action':'stop','run_id':run['run_id']})
    assert studio.state=='idle' and studio.click_recording.active
    with pytest.raises(StudioError): studio._require_idle()
    stereo_peer['reject']=None
    await studio.command('return-live',{})
    assert not studio.click_recording.active and not studio.click_return.active


async def test_native_capture_keeps_song_clock_and_equal_recording_lengths(config, fake_engine, native_process, tmp_path):
    plan=await plan_for(config,fake_engine,count_in='off')
    engine=Engine(config.socket)
    await engine.call('song-start',rate=48000,run_id='duplex',**plan)
    await asyncio.sleep(.2)
    before=await engine.call('status')
    channels=[{'input':n} for n in (1,16,17,18)]
    await engine.call('song-record',rate=48000,run_id='duplex',directory=str(tmp_path),channels=channels)
    await asyncio.sleep(.25)
    during=await engine.call('status')
    assert during['mode']=='recording' and during['song_recording']
    assert during['song_position']['audible_frame']>before['song_position']['audible_frame']
    assert during['frames']<during['song_position']['audible_frame']
    await engine.call('song-nudge',run_id='duplex',delta=1)
    with pytest.raises(StudioError): await engine.call('song-record',run_id='duplex',rate=48000,directory=str(tmp_path),channels=channels)
    result=await engine.call('stop')
    assert result['mode']=='idle' and not result['error'] and result['xruns']==0
    assert result['frames']>0
    for channel in channels:
        info=inspect_wav(tmp_path/track_filename(channel))
        assert info['frames']==result['frames'] and info['bits']==24
    await engine.call('song-start',rate=48000,run_id='next',**plan)
    assert not (await engine.call('status'))['song_recording']
    await engine.call('stop')


@pytest.mark.parametrize('native_process',[9600],indirect=True)
async def test_native_capture_failure_stops_click_and_drains_files(config, fake_engine, native_process, tmp_path):
    plan=await plan_for(config,fake_engine,count_in='off')
    engine=Engine(config.socket)
    await engine.call('song-start',rate=48000,run_id='fail',**plan)
    await engine.call('song-record',rate=48000,run_id='fail',directory=str(tmp_path),channels=[{'input':17},{'input':18}])
    await asyncio.sleep(.4)
    status=await engine.call('status')
    assert status['mode']=='idle' and 'disconnection' in status['error']
    result=await engine.call('stop')
    for n in (17,18): assert inspect_wav(tmp_path/f'ch-{n:02d}.wav')['frames']==result['frames']
