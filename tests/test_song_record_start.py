import asyncio
import copy
from dataclasses import replace

import pytest

from studio.engine import Engine
from studio.service import Studio
from studio.storage import StudioError, read_json, track_filename
from studio.wav import inspect_wav
from conftest import FakeEngine
from test_songs import song, plan_for
from test_stereo_return import stereo_peer


class CombinedEngine(FakeEngine):
    async def call(self, command, **values):
        if command == 'song-start' and 'recording' in values:
            self.calls.append((command, copy.deepcopy(values)))
            result = await super().call('record', rate=values['rate'], **values['recording'])
            return {**result, 'song_position': {'phase': 'count-in' if values['count_in'] else 'song',
                    'audible_frame': 0, 'song_bar': 0 if values['count_in'] else 1, 'beat': 1}}
        return await super().call(command, **values)


async def prepared(studio, **options):
    return await studio.command('songs', {'action': 'prepare', 'song': song(),
                                          'options': {'voice': False, **options}})


def start_payload(token, **recording):
    return {'action': 'record-start', 'token': token,
            'recording': {'session': 'Together', 'channels': [{'input': 1, 'name': 'Mic'}], **recording}}


@pytest.mark.parametrize('count_in', ['off', '1', '2', '4'])
async def test_new_take_and_song_start_as_one_transaction(config, stereo_peer, count_in):
    stereo_peer['allow_usb'] = True
    before = copy.deepcopy(stereo_peer['values'])
    engine = CombinedEngine()
    studio = Studio(replace(config, mixer_ip='127.0.0.1'), engine)
    ready = await prepared(studio, count_in=count_in)
    run = await studio.command('songs', start_payload(ready['token']))
    assert studio.state == 'recording' and studio.song_running and studio.armed is None
    assert studio.active['song_run_id'] == run['run_id']
    assert [c['input'] for c in studio.active['channels']] == [1, 17, 18]
    assert [c['name'] for c in studio.active['channels']] == ['Mic', 'Click + cues L', 'Click + cues R']
    assert studio.active['song']['start_mode'] == 'from_beginning'
    assert studio.active['song']['count_in_bars'] == (0 if count_in == 'off' else int(count_in))
    assert studio.active['song']['start_position']['audible_frame'] == 0
    assert len([c for c, _ in engine.calls if c == 'song-start']) == 1
    with pytest.raises(StudioError): await studio.command('songs', start_payload(ready['token']))
    with pytest.raises(StudioError): await studio.command('stop', {'run_id': 'previous'})
    await studio.command('songs', {'action': 'stop', 'run_id': run['run_id']})
    take = studio.storage.manifest('Together', 'take-0001')
    assert take['status'] == 'complete' and take['song']['start_mode'] == 'from_beginning'
    assert stereo_peer['values'] == pytest.approx(before)
    assert not studio.click_return.active and not studio.click_recording.active
    with pytest.raises(StudioError): await studio.command('songs', start_payload(ready['token']))


@pytest.mark.parametrize('failure', ['destination', 'preview', 'capture', 'routing', 'engine'])
async def test_rejected_start_never_leaves_audio_or_routes_active(config, stereo_peer, failure):
    stereo_peer['allow_usb'] = True
    before = copy.deepcopy(stereo_peer['values'])
    engine = CombinedEngine()
    studio = Studio(replace(config, mixer_ip='127.0.0.1'), engine)
    ready = await prepared(studio)
    payload = start_payload(ready['token'])
    if failure == 'destination': payload['recording']['session'] = '../invalid'
    if failure in ('preview', 'capture'): studio.songs.prepared[ready['token']]['timeline'][failure] = True
    if failure == 'routing': stereo_peer['reject'] = ('/routing/usb/17/pos', 2)
    if failure == 'engine': engine.fail_record = True
    with pytest.raises(StudioError): await studio.command('songs', payload)
    assert studio.state == 'idle' and studio.active is None and studio.armed is None
    assert engine.mode == 'idle' and not studio.click_recording.active and not studio.click_return.active
    assert stereo_peer['values'] == pytest.approx(before)
    if failure != 'engine': assert not any(c == 'song-start' for c, _ in engine.calls)
    else:
        attempts = list(studio.storage.root.glob('Together/take-*/gen-*/attempt.json'))
        assert len(attempts) == 1 and read_json(attempts[0])['status'] == 'incomplete'


async def test_disconnect_during_start_completes_one_recording(config, stereo_peer):
    stereo_peer['allow_usb'] = True
    engine = CombinedEngine()
    studio = Studio(replace(config, mixer_ip='127.0.0.1'), engine)
    ready = await prepared(studio)
    original = engine.call
    entered, release = asyncio.Event(), asyncio.Event()
    async def slow(command, **values):
        if command == 'song-start':
            entered.set()
            await release.wait()
        return await original(command, **values)
    engine.call = slow
    task = asyncio.create_task(studio.command('songs', start_payload(ready['token'])))
    await asyncio.wait_for(entered.wait(), 2)
    task.cancel()
    check = asyncio.create_task(studio.command('songs', {'action': 'transport-recover', 'token': ready['token']}))
    await asyncio.sleep(0)
    assert not check.done()
    release.set()
    with pytest.raises(asyncio.CancelledError): await task
    assert studio.state == 'recording'
    recovered = await asyncio.wait_for(check, 2)
    assert recovered['state'] == 'recording'
    assert recovered['songs']['run_id'] == studio.songs.session['run_id']
    assert studio.songs.session['draft'] is True
    assert len([c for c, _ in engine.calls if c == 'song-start']) == 1
    await studio.command('stop', {'run_id': studio.songs.session['run_id']})
    assert studio.storage.manifest('Together', 'take-0001')['status'] == 'complete'


@pytest.mark.parametrize('count_in', ['off', '1', '2', '4'])
async def test_native_capture_saves_frames_before_first_song_sample(config, fake_engine, native_process, tmp_path, count_in):
    plan = await plan_for(config, fake_engine, count_in=count_in)
    engine = Engine(config.socket)
    channels = [{'input': n} for n in (1, 16, 17, 18)]
    result = await engine.call('song-start', rate=48000, run_id='together', **plan,
                              recording={'directory': str(tmp_path), 'channels': channels})
    assert result['mode'] == 'recording' and result['song_recording']
    assert result['frames'] >= 1024
    assert result['song_position']['audible_frame'] == 0
    assert result['song_position']['phase'] == ('song' if count_in == 'off' else 'count-in')
    await asyncio.sleep(.25)
    result = await engine.call('status')
    assert result['frames'] >= result['song_position']['audible_frame'] + 1024
    before_stop = result['frames']
    await engine.call('song-nudge', run_id='together', delta=1)
    result = await engine.call('stop')
    assert not result['error'] and result['xruns'] == 0
    after = await engine.call('status')
    assert after['frames'] == result['frames'] >= before_stop
    for status in (result, after):
        assert status['mode'] == 'idle' and status['song_recording'] is False
    for channel in channels:
        assert inspect_wav(tmp_path/track_filename(channel))['frames'] == result['frames']


@pytest.mark.parametrize('native_process', [1024], indirect=True)
async def test_native_failed_capture_never_releases_song(config, fake_engine, native_process, tmp_path):
    plan = await plan_for(config, fake_engine, count_in='4')
    engine = Engine(config.socket)
    with pytest.raises(StudioError, match='disconnection'):
        await engine.call('song-start', rate=48000, run_id='failed', **plan,
                          recording={'directory': str(tmp_path), 'channels': [{'input': 17}, {'input': 18}]})
    result = await engine.call('status')
    assert result['mode'] == 'idle' and result['frames'] == 0
    assert result['song_recording'] is False
    assert not result['song_clock_ready'] and result['song_position']['audible_frame'] == 0
