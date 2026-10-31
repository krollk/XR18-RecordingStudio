import asyncio
import copy
from dataclasses import replace
import math
import struct
import wave

import pytest

from studio import usb_audio, service
from studio.routing import parse
from studio.service import Studio
from studio.storage import StudioError, read_json
from studio.usb_audio import UsbAudioCheck, TARGET, PREFIX, analyse, make_signal


@pytest.fixture
def peer(monkeypatch, config):
    values = {p: [v] for p, v in TARGET.items()}
    values.update({PREFIX+'mix/on': [1], PREFIX+'mix/lr': [1], PREFIX+'preamp/rtnsw': [0],
                   PREFIX+'preamp/rtntrim': [.25], PREFIX+'mix/01/level': [.4],
                   '/routing/usb/17/pos': [0], '/routing/usb/18/pos': [0],
                   '/config/solo/source': [3], '/-stat/solosw': [0]*50})
    values.update({f'/routing/aux/{n:02d}': [25+n, 10] for n in range(1, 7)})
    values.update({f'/routing/main/{n:02d}': [0] for n in (1, 2)})
    values.update({f'/routing/p16/{n:02d}': [n-1, 2] for n in range(1, 17)})
    for prefix in [f'/ch/{n:02d}/' for n in range(1, 17)] + [f'/rtn/{n}/' for n in range(1, 5)]:
        values[prefix+'config/rtnsrc'] = [0]
        values[prefix+'preamp/rtnsw'] = [0]
    # Console reads and OSC writes both use IEEE float32 values.
    for path, args in values.items():
        values[path] = [struct.unpack('>f', struct.pack('>f', v))[0] if type(v) is float else v for v in args]
    state = {'values': values, 'writes': [], 'device': 'USB-test', 'reject': None}
    class Sock:
        def sendto(self, packet, addr):
            path, args = parse(packet)
            assert path in TARGET
            assert config.routing_backup.with_name('usb-check-recovery.json').exists()
            state['writes'].append((path, args[0]))
            if (path, args[0]) != state['reject']:
                values[path] = args
    class Client:
        def __init__(self, *args): self.peer = ('127.0.0.1', 10024); self.timeout = .01; self.sock = Sock()
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, paths):
            return {p: ['127.0.0.1', state['device'], 'XR18V2'] if p == '/xinfo' else values[p][:] for p in paths}
    monkeypatch.setattr(usb_audio, 'RoutingClient', Client)
    monkeypatch.setattr(usb_audio.time, 'sleep', lambda _: None)
    return state


def checker(config):
    return UsbAudioCheck(config.routing_backup.with_name('usb-check-recovery.json'))


def test_check_reserves_only_allowlisted_controls_and_survives_restart(config, peer):
    before = copy.deepcopy(peer['values']); check = checker(config)
    check.prepare('127.0.0.1', 'USB-test')
    assert check.active and peer['values'][PREFIX+'mix/on'] == [0]
    assert peer['values']['/routing/usb/17/pos'] == [2]
    assert peer['writes'][0] == (PREFIX+'mix/on', 0)
    restarted = checker(config); restarted.restore('127.0.0.1', 'USB-test')
    assert peer['values'] == before and not restarted.active
    assert peer['writes'][-1] == (PREFIX+'mix/on', 1)


@pytest.mark.parametrize('path,value', [
    ('/config/solo/source', [5]), ('/-stat/solosw', [1]),
    ('/routing/aux/01', [16, 2]), ('/routing/main/01', [10]),
    ('/routing/p16/01', [16, 2]), ('/routing/p16/01', [38, 2]),
    ('/ch/01/preamp/rtnsw', [1]), ('/rtn/1/preamp/rtnsw', [1]),
])
def test_routes_that_could_make_corrupt_test_audio_audible_are_rejected_before_writes(config, peer, path, value):
    peer['values'][path] = value
    with pytest.raises(OSError): checker(config).prepare('127.0.0.1', 'USB-test')
    assert not peer['writes']


def test_failed_restore_keeps_backup_and_refuses_another_mixer(config, peer):
    check = checker(config); check.prepare('127.0.0.1', 'USB-test')
    peer['reject'] = (PREFIX+'preamp/rtntrim', .25)
    with pytest.raises(OSError): check.restore('127.0.0.1', 'USB-test')
    assert check.active and read_json(check.path)['device'] == 'USB-test'
    peer['device'] = 'Different'; before = len(peer['writes'])
    with pytest.raises(OSError): check.restore('127.0.0.1')
    assert len(peer['writes']) == before
    peer['device'] = 'USB-test'; peer['reject'] = None
    check.restore('127.0.0.1'); assert not check.active


def capture_tones(rate, *, swapped=False, gain=1):
    raw = bytearray(3*rate*54)
    for i in range(int(.5*rate), int(2.5*rate)):
        for c, frequency in enumerate(reversed(usb_audio.FREQUENCIES) if swapped else usb_audio.FREQUENCIES):
            v = int(usb_audio.AMPLITUDE*gain*8388607*math.sin(2*math.pi*frequency*i/rate))
            start = i*54+(16+c)*3
            raw[start:start+3] = v.to_bytes(3, 'little', signed=True)
    return bytes(raw)


@pytest.mark.parametrize('rate', [44100, 48000])
def test_signal_analysis_accepts_phase_latency_and_detects_wrong_channels_and_levels(tmp_path, rate):
    path = tmp_path/'signal.wav'; frames = make_signal(path, rate)
    with wave.open(str(path)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()) == (2, 3, rate, frames)
    assert analyse(capture_tones(rate), rate)['ok']
    assert not analyse(capture_tones(rate, swapped=True), rate)['ok']
    assert not analyse(capture_tones(rate, gain=.5), rate)['ok']
    assert not analyse(bytes(3*rate*54), rate)['ok']
    with pytest.raises(ValueError): analyse(b'\0'*54, rate)


def studio(config, fake_engine):
    s = Studio(replace(config, mixer_ip='127.0.0.1'), fake_engine)
    s.console.state['state'] = 'online'; s.console.expected = 'USB-test'
    return s


async def test_service_runs_independently_of_request_and_locks_transport_until_restore(config, fake_engine, peer, monkeypatch):
    s = studio(config, fake_engine); before = copy.deepcopy(peer['values'])
    entered = asyncio.Event(); finish = asyncio.Event()
    async def measure(*args):
        entered.set(); await finish.wait(); return {'ok': True, 'channels': []}
    monkeypatch.setattr(service, 'measure_usb_audio', measure)
    reply = await s.command('usb-check', {})
    assert reply['state'] == 'maintenance' and reply['usb_check']['state'] == 'running'
    await entered.wait()
    with pytest.raises(StudioError): await s.command('arm', {})
    assert not (await s.command('room', {}))['ready']
    finish.set(); await s.usb_check_task
    assert s.state == 'idle' and s.usb_audio.result['state'] == 'passed'
    assert peer['values'] == before and not s.usb_audio.active


@pytest.mark.parametrize('failure', ['capture', 'prepare', 'restore', 'corrupt'])
async def test_service_failures_restore_or_retain_explicit_recovery(config, fake_engine, peer, monkeypatch, failure):
    s = studio(config, fake_engine); before = copy.deepcopy(peer['values'])
    async def measure(*args):
        if failure == 'restore': peer['reject'] = (PREFIX+'preamp/rtntrim', .25)
        if failure == 'capture': raise OSError('Capture interrupted')
        return {'ok': failure != 'corrupt', 'channels': []}
    monkeypatch.setattr(service, 'measure_usb_audio', measure)
    if failure == 'prepare': peer['reject'] = (PREFIX+'preamp/rtntrim', .5)
    await s.command('usb-check', {}); await s.usb_check_task
    assert s.usb_audio.result['state'] == 'failed' and s.state == 'idle'
    if failure == 'restore':
        assert s.usb_audio.active and s.snapshot()['soundcheck']['return_available']
        with pytest.raises(StudioError): s._require_idle()
        peer['reject'] = None
        await s.command('return-live', {})
    assert peer['values'] == before and not s.usb_audio.active


@pytest.mark.parametrize('state', ['armed', 'recording', 'playing', 'paused', 'backing-up', 'maintenance'])
async def test_busy_transport_never_starts_usb_check(config, fake_engine, peer, state):
    s = studio(config, fake_engine); s.state = state
    with pytest.raises(StudioError): await s.command('usb-check', {})
    assert not peer['writes']


async def test_playback_start_failure_reaps_capture_without_concurrent_pipe_reads(config, monkeypatch):
    released = asyncio.Event(); calls = []
    class Process:
        returncode = None
        reads = 0
        async def communicate(self):
            self.reads += 1
            assert self.reads == 1
            await released.wait()
            self.returncode = -15
            return b'', b''
        def terminate(self): released.set()
        async def wait(self): await released.wait(); return -15
    process = Process()
    async def spawn(*args, **kwargs): return process
    class Engine:
        async def call(self, action, **kwargs):
            calls.append(action)
            if action == 'play': raise StudioError('Device disconnected')
    monkeypatch.setattr(asyncio, 'create_subprocess_exec', spawn)
    with pytest.raises(StudioError, match='Device disconnected'):
        await usb_audio.measure(Engine(), 'hw:CARD=XR18,DEV=0', 48000, config.routing_backup.parent)
    assert process.reads == 1 and released.is_set() and calls == ['play', 'stop']


async def test_restart_with_unreachable_mixer_keeps_recovery_and_service_available(config, fake_engine, peer):
    check = checker(config); check.prepare('127.0.0.1', 'USB-test')
    peer['device'] = 'Different'
    s = studio(config, fake_engine)
    # Startup should report failed recovery, not crash/restart in a loop.
    await s.startup()
    try:
        assert s.usb_audio.active and s.error and s.snapshot()['soundcheck']['return_available']
    finally:
        await s.close()
