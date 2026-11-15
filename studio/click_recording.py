"""Capture the USB Aux return on 17/18, preserving dry inputs and durable recovery."""
import struct
import time

from . import stereo_return as aux
from .mixer import osc_string
from .routing import RoutingFailure
from .storage import atomic_json, read_json

TARGET = {path: value for n in range(1, 19) for path, value in (
    (f'/routing/usb/{n:02d}/src', n-1),
    (f'/routing/usb/{n:02d}/pos', 2 if n >= 17 else 0),
)}


def validate(values):
    if not isinstance(values, dict) or set(values) != set(TARGET):
        raise ValueError('Incomplete click recording routing snapshot')
    if any(type(v) is not int or not 0 <= v <= (37 if p.endswith('/src') else 10) for p, v in values.items()):
        raise ValueError('Invalid click recording routing snapshot')
    return values


def write(client, values):
    validate(values)
    actual = client.read(values)
    for _ in range(3):
        remaining = [p for p, value in values.items() if actual[p] != [value]]
        if not remaining: return
        for path in remaining:
            client.sock.sendto(osc_string(path)+osc_string(',i')+struct.pack('>i', values[path]), client.peer)
            time.sleep(.005)
        with aux.RoutingClient(client.peer[0], client.peer[1], client.timeout) as verifier:
            actual = verifier.read(values)
    if any(actual[p] != [v] for p, v in values.items()):
        raise RoutingFailure('Click recording routing was not confirmed. Use Return Live to recover.')


class ClickRecording:
    def __init__(self, path):
        self.path, self.backup, self.error = path, None, None
        try:
            if path.exists(): self.backup = read_json(path)
            if self.backup:
                validate(self.backup['values'])
                if not isinstance(self.backup['device'], str): raise ValueError('Missing mixer identity')
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.error = f'Cannot read click recording recovery: {error}'

    @property
    def active(self): return bool(self.backup or self.error)

    def prepare(self, host, expected):
        if self.error: raise RoutingFailure(self.error)
        with aux.RoutingClient(host) as client:
            device = aux.identity(client, self.backup['device'] if self.backup else expected)
            switches = client.read([f'/ch/{n:02d}/preamp/rtnsw' for n in range(1, 17)] +
                                  ['/rtn/aux/preamp/rtnsw', '/rtn/aux/config/rtnsrc'])
            if any(switches[f'/ch/{n:02d}/preamp/rtnsw'] != [0] for n in range(1, 17)):
                raise RoutingFailure('Select live sources for inputs 1–16 before recording with the click.')
            if switches['/rtn/aux/preamp/rtnsw'] != [1] or switches['/rtn/aux/config/rtnsrc'] != [8]:
                raise RoutingFailure('Start Songs playback before recording its USB 17/18 click return.')
            if not self.backup:
                self.backup = {'device': device, 'values': validate({p: v[0] for p, v in client.read(TARGET).items()})}
                atomic_json(self.path, self.backup)
            try: write(client, TARGET)
            except (OSError, ValueError) as error:
                try: self.restore(host, device)
                except (OSError, ValueError) as rollback:
                    raise RoutingFailure(f'{error} Restore unconfirmed: {rollback}') from error
                raise RoutingFailure(f'{error} Previous USB sends restored.') from error
        return {'device': device}

    def restore(self, host, expected=None):
        if self.error: raise RoutingFailure(self.error)
        if not self.backup: return {}
        with aux.RoutingClient(host) as client:
            device = aux.identity(client, self.backup['device'])
            if expected and device != expected: raise RoutingFailure('Mixer identity changed')
            write(client, self.backup['values'])
        atomic_json(self.path, None)
        self.backup = None
        return {'device': device}
