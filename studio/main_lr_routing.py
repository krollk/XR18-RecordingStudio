"""Temporary, durably reversible Main LR USB capture routing.

X AIR USB source enum: L=36, R=37; tap POST=10 (XAirSetScene.h).
Only USB sends 17/18 are owned here. No console mix or speaker control is written.
"""
from .routing import RoutingClient, RoutingFailure
from .stereo_return import identity
from .mixer import osc_string
from .storage import atomic_json, read_json
import struct
import time

TARGET = {'/routing/usb/17/src':36, '/routing/usb/18/src':37,
          '/routing/usb/17/pos':10, '/routing/usb/18/pos':10}
MAIN_SOURCE = '/routing/main/01/src'


def validate(values):
    if not isinstance(values,dict) or set(values) != set(TARGET):
        raise ValueError('Incomplete Main LR export recovery snapshot')
    for path,value in values.items():
        if type(value) is not int or not 0 <= value <= (37 if path.endswith('/src') else 10):
            raise ValueError('Invalid Main LR export routing value')
    return values


def write(client,values):
    validate(values)
    pending = list(values)
    for _ in range(3):
        for path in pending:
            client.sock.sendto(osc_string(path)+osc_string(',i')+struct.pack('>i',values[path]),client.peer)
            time.sleep(.005)
        actual = client.read(list(values))
        pending = [p for p,v in values.items() if actual[p] != [v]]
        if not pending: return
    raise RoutingFailure('Main LR USB routing was not confirmed. Use Return Live to restore it.')


class MainLrRouting:
    def __init__(self,path):
        self.path = path
        self.backup = None
        self.error = None
        try:
            if path.exists(): self.backup = read_json(path)
            if self.backup:
                validate(self.backup['values'])
                if not isinstance(self.backup['device'],str) or not self.backup['device']:
                    raise ValueError('Missing mixer identity')
        except (OSError,ValueError,KeyError,TypeError) as error:
            self.error = f'Cannot read Main LR export recovery: {error}'

    @property
    def active(self):
        return bool(self.backup or self.error)

    def preflight(self,host,expected):
        with RoutingClient(host) as client:
            identity(client,expected)
            if client.read([MAIN_SOURCE])[MAIN_SOURCE] != [0]:
                raise RoutingFailure('The physical Main output is not sourced from Main LR. Review its routing in X AIR.')

    def prepare(self,host,expected,apply=True):
        if self.active:
            raise RoutingFailure('Restore the previous Main LR export routing with Return Live first.')
        with RoutingClient(host) as client:
            device = identity(client,expected)
            if client.read([MAIN_SOURCE])[MAIN_SOURCE] != [0]:
                raise RoutingFailure('The physical Main output is not sourced from Main LR. Review its routing in X AIR.')
            before = validate({p:v[0] for p,v in client.read(list(TARGET)).items()})
            self.backup = {'device':device,'values':before}
            try:
                atomic_json(self.path,self.backup)  # Must succeed before any write.
            except BaseException:
                self.backup = None
                raise
            try:
                if apply: write(client,TARGET)
            except (OSError,ValueError) as error:
                try: self.restore(host,device)
                except (OSError,ValueError) as recovery:
                    raise RoutingFailure(f'Export routing failed: {error}. Restoration is unconfirmed: {recovery}') from error
                raise RoutingFailure(f'Export routing failed: {error}. Previous USB sends restored.') from error
        return {'device':device}

    def enable(self,host,expected):
        if not self.backup or self.error: raise RoutingFailure('No Main LR export routing owner')
        with RoutingClient(host) as client:
            identity(client,self.backup['device'])
            if expected != self.backup['device'] or client.read([MAIN_SOURCE])[MAIN_SOURCE] != [0]:
                raise RoutingFailure('Console identity or Main output routing changed')
            write(client,TARGET)

    def verify(self,host,expected):
        if not self.backup or self.error: raise RoutingFailure('Main LR capture has no verified routing owner')
        with RoutingClient(host) as client:
            identity(client,self.backup['device'])
            if expected != self.backup['device']: raise RoutingFailure('Mixer identity changed')
            actual = client.read(list(TARGET)+[MAIN_SOURCE])
            if actual[MAIN_SOURCE] != [0] or any(actual[p] != [v] for p,v in TARGET.items()):
                raise RoutingFailure('Main LR export routing changed during capture')

    def restore(self,host,expected=None):
        if self.error: raise RoutingFailure(self.error)
        if not self.backup: return
        with RoutingClient(host) as client:
            identity(client,self.backup['device'])
            if expected and expected != self.backup['device']: raise RoutingFailure('Mixer identity changed')
            write(client,self.backup['values'])
        atomic_json(self.path,None)
        self.backup = None
