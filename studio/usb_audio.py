"""Explicit, idle-only USB loopback check with durable mixer recovery."""
import asyncio
import math
from pathlib import Path
import struct
import tempfile
import time
import wave

from .mixer import osc_string
from .routing import RoutingClient, RoutingFailure
from .stereo_return import identity
from .storage import atomic_json, read_json

PREFIX = '/rtn/aux/'
RATE_SECONDS = 3
AMPLITUDE = .01
FREQUENCIES = (997, 1429)
TARGET = {
    PREFIX+'config/rtnsrc': 8, PREFIX+'preamp/rtnsw': 1,
    PREFIX+'preamp/rtntrim': .5, PREFIX+'mix/on': 0, PREFIX+'mix/lr': 0,
    **{PREFIX+f'mix/{n:02d}/level': 0. for n in range(1, 11)},
    **{PREFIX+f'mix/{n:02d}/grpon': 0 for n in range(1, 11)},
    '/routing/usb/17/src': 16, '/routing/usb/18/src': 17,
    '/routing/usb/17/pos': 2, '/routing/usb/18/pos': 2,
}


def validate(values):
    if not isinstance(values, dict) or set(values) != set(TARGET):
        raise ValueError('Incomplete USB check recovery snapshot')
    for p, v in values.items():
        maximum = 37 if p.endswith('/src') else 10 if p.endswith('/pos') else 8 if p.endswith('/rtnsrc') else 1
        if type(v) not in (float, int) or not math.isfinite(v) or not 0 <= v <= maximum:
            raise ValueError('Invalid USB check recovery value')
        if type(TARGET[p]) is int and type(v) is not int:
            raise ValueError('Invalid USB check recovery switch')
    return values


def write(client, values):
    validate(values)
    def send(p, v):
        tag = 'i' if type(TARGET[p]) is int else 'f'
        client.sock.sendto(osc_string(p)+osc_string(','+tag)+struct.pack('>'+tag, v), client.peer)
        time.sleep(.005)
    send(PREFIX+'mix/on', 0)
    # Source/tap changes happen while muted. Restore the previous mute last.
    paths = sorted(values, key=lambda p: (p == PREFIX+'mix/on', p.endswith('/rtnsw'), p))
    remaining = paths
    for _ in range(3):
        for p in remaining:
            send(p, values[p])
        with RoutingClient(client.peer[0], client.peer[1], client.timeout) as verifier:
            actual = verifier.read(paths)
        remaining = [p for p in paths if len(actual[p]) != 1 or abs(actual[p][0]-values[p]) > .0015]
        if not remaining:
            return
    raise RoutingFailure('USB check routing was not confirmed. Use Return Live to recover.')


class UsbAudioCheck:
    def __init__(self, path):
        self.path = path
        self.backup = None
        self.error = None
        self.result = {'state': 'not-checked', 'message': 'USB audio has not been checked during this app startup.'}
        try:
            if path.exists():
                self.backup = read_json(path)
            if self.backup:
                validate(self.backup['values'])
                if not isinstance(self.backup['device'], str):
                    raise ValueError('Missing mixer identity')
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.error = f'Cannot read USB check recovery: {error}'

    @property
    def active(self):
        return bool(self.backup or self.error)

    def prepare(self, host, expected):
        if self.active:
            raise RoutingFailure(self.error or 'Use Return Live to restore the previous USB check first.')
        with RoutingClient(host) as client:
            device = identity(client, expected)
            # Refuse routes that could bypass the muted Aux strip.
            routes = client.read(['/config/solo/source', '/-stat/solosw'] +
                [f'/routing/aux/{i:02d}' for i in range(1, 7)] +
                [f'/routing/main/{i:02d}' for i in (1, 2)] +
                [f'/routing/p16/{i:02d}' for i in range(1, 17)])
            if routes['/config/solo/source'][0] in (4, 5) or any(routes['/-stat/solosw']):
                raise RoutingFailure('Clear console solos and select Main LR for headphone monitoring before checking USB audio.')
            if any(routes[f'/routing/aux/{i:02d}'][:2] != [25+i, 10] for i in range(1, 7)):
                raise RoutingFailure('USB check needs Aux outputs routed from their monitor buses post-fader. Review X AIR routing.')
            if any(routes[f'/routing/main/{i:02d}'][0] not in (0, 1) for i in (1, 2)):
                raise RoutingFailure('USB check needs Main outputs sourced from Main LR or Monitor. Review X AIR routing.')
            if any(routes[f'/routing/p16/{i:02d}'][0] in (16, 17) or routes[f'/routing/p16/{i:02d}'][0] >= 38 for i in range(1, 17)):
                raise RoutingFailure('USB check cannot run with direct Aux/USB sources on Ultranet. Review X AIR routing.')
            prefixes = [f'/ch/{i:02d}/' for i in range(1, 17)] + [f'/rtn/{i}/' for i in range(1, 5)]
            sources = client.read([p+s for p in prefixes for s in ('config/rtnsrc', 'preamp/rtnsw')])
            for p in prefixes:
                # Corrupt USB framing can spill the test into other returns.
                # Keep every other input on its live source throughout the test.
                if sources[p+'preamp/rtnsw'] != [0]:
                    raise RoutingFailure('Return Live and select live sources for the other channel/FX inputs before checking USB audio.')
            values = validate({p: v[0] for p, v in client.read(TARGET).items()})
            self.backup = {'device': device, 'values': values}
            atomic_json(self.path, self.backup)
            write(client, TARGET)
        return device

    def restore(self, host, expected=None):
        if self.error:
            raise RoutingFailure(self.error)
        if not self.backup:
            return
        with RoutingClient(host) as client:
            device = identity(client, self.backup['device'])
            if expected and expected != device:
                raise RoutingFailure('Mixer identity changed during USB check recovery')
            write(client, self.backup['values'])
        atomic_json(self.path, None)
        self.backup = None


def make_signal(path, rate):
    frames = int(rate*2.5)
    data = bytearray()
    for i in range(frames):
        for frequency in FREQUENCIES:
            sample = int(AMPLITUDE*8388607*math.sin(2*math.pi*frequency*i/rate)) if .1*rate <= i < 2.3*rate else 0
            data.extend(sample.to_bytes(3, 'little', signed=True))
    with wave.open(str(path), 'wb') as audio:
        audio.setparams((2, 3, rate, frames, 'NONE', 'not compressed'))
        audio.writeframes(data)
    return frames


def analyse(raw, rate):
    if len(raw) != RATE_SECONDS*rate*18*3:
        raise ValueError('USB capture was incomplete; the check did not pass.')
    channels = []
    # Ignore stream startup and shutdown, and fit each channel's own test tone.
    for channel, frequency in zip((16, 17), FREQUENCIES):
        samples = [int.from_bytes(raw[i:i+3], 'little', signed=True)/8388608
                   for i in range(int(.75*rate)*54+channel*3, int(1.75*rate)*54, 54)]
        n = len(samples)
        sine = sum(v*math.sin(2*math.pi*frequency*i/rate) for i, v in enumerate(samples))*2/n
        cosine = sum(v*math.cos(2*math.pi*frequency*i/rate) for i, v in enumerate(samples))*2/n
        amplitude = math.hypot(sine, cosine)
        energy = sum(v*v for v in samples)/n
        residual = math.sqrt(max(0, energy-amplitude*amplitude/2))
        relative = residual/(AMPLITUDE/math.sqrt(2))
        passed = .98*AMPLITUDE <= amplitude <= 1.02*AMPLITUDE and relative < .01
        channels.append({'input': channel+1, 'ok': passed,
                         'gain_db': 20*math.log10(max(amplitude/AMPLITUDE, 1e-12)),
                         'error_db': 20*math.log10(max(relative, 1e-12))})
    return {'ok': all(c['ok'] for c in channels), 'channels': channels, 'sample_rate': rate}


async def measure(engine, device, rate, directory):
    process = None
    capture = None
    # The two systemd services have separate PrivateTmp namespaces.
    with tempfile.TemporaryDirectory(prefix='usb-check-', dir=directory) as directory:
        signal = Path(directory)/'signal.wav'
        frames = await asyncio.to_thread(make_signal, signal, rate)
        try:
            process = await asyncio.create_subprocess_exec(
                'arecord', '-q', '-D', device, '-f', 'S24_3LE', '-c', '18',
                '-r', str(rate), '-t', 'raw', '-d', str(RATE_SECONDS),
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            # Drain capture immediately: an unread pipe would stall USB capture.
            capture = asyncio.create_task(process.communicate())
            await asyncio.sleep(.1)
            await engine.call('play', rate=rate, tracks=[{'path': str(signal), 'outputs': [17, 18]}], frames=frames)
            raw, errors = await asyncio.wait_for(capture, 8)
            if process.returncode or errors:
                raise ValueError('USB capture failed: '+errors.decode(errors='replace').strip())
            state = await engine.call('status')
            if state.get('error') or state.get('xruns', 0):
                raise ValueError(state.get('error') or 'USB playback underrun during the check')
            return await asyncio.to_thread(analyse, raw, rate)
        finally:
            if process is not None and process.returncode is None:
                process.terminate()
            if capture is not None and not capture.cancelled():
                try:
                    await capture
                except Exception:
                    pass
            if process is not None:
                await process.wait()
            await engine.call('stop')
