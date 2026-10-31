"""An exclusive, recoverable Aux USB return for Main LR stereo audition.

Only the allowlisted Aux-return controls are written. Channel strips, output
masters and USB recording sources are never included in these transactions.
OSC paths/encodings: pmaillot/X32-Behringer XAirSetSceneParse.c, rtn_aux cases.
"""
import math
import struct
import time
from .routing import RoutingClient, RoutingFailure
from .mixer import osc_string
from .storage import atomic_json, read_json

PREFIX = "/rtn/aux/"
TARGET = {
    PREFIX+"config/rtnsrc": 8, PREFIX+"preamp/rtnsw": 1,
    PREFIX+"preamp/rtntrim": .5, PREFIX+"eq/on": 0,
    PREFIX+"mix/on": 1, PREFIX+"mix/lr": 1,
    PREFIX+"mix/fader": .75, PREFIX+"mix/pan": .5,
    **{PREFIX+f"mix/{i:02d}/level": 0. for i in range(1,11)},
    **{PREFIX+f"mix/{i:02d}/grpon": 0 for i in range(1,11)},
}


def validate(values):
    if not isinstance(values, dict) or set(values) != set(TARGET):
        raise ValueError("Incomplete stereo return snapshot")
    for path, value in values.items():
        hi = 8 if path.endswith("rtnsrc") else 1
        if type(value) not in (int,float) or not math.isfinite(value) or not 0 <= value <= hi:
            raise ValueError("Invalid stereo return snapshot")
        if type(TARGET[path]) is int and type(value) is not int:
            raise ValueError("Invalid stereo return switch")
    return values


def identity(client, expected):
    info = client.read(["/xinfo"])["/xinfo"]
    if len(info)<3 or not isinstance(info[1],str) or not isinstance(info[2],str) or not info[2].startswith("XR18"):
        raise RoutingFailure("Stereo playback requires a verified XR18")
    if expected and info[1] != expected:
        raise RoutingFailure("Stereo return belongs to a different mixer; nothing changed")
    return info[1]


def write(client, values):
    validate(values)
    # Silence the return while changing its source and destinations. Unmute last.
    def send(path, value):
        tag = "i" if type(TARGET[path]) is int else "f"
        client.sock.sendto(osc_string(path)+osc_string(","+tag)+struct.pack(">"+tag,value),client.peer)
        time.sleep(.005)
    send(PREFIX+"mix/on",0)
    paths = sorted(values, key=lambda p: (p==PREFIX+"mix/on", p.endswith("/rtnsw"),p))
    remaining = paths
    for _ in range(3):
        for p in remaining: send(p, values[p])
        with RoutingClient(client.peer[0],client.peer[1],client.timeout) as verifier:
            raw = verifier.read(paths)
        remaining = [p for p in paths if len(raw[p])!=1 or abs(raw[p][0]-values[p])>.0015]
        if not remaining: return
    raise RoutingFailure("XR18 did not confirm the stereo return; use Return Live to recover")


class StereoReturn:
    def __init__(self, path):
        self.path = path
        self.backup = None
        self.error = None
        try:
            if path.exists(): self.backup = read_json(path)
            if self.backup:
                validate(self.backup["values"])
                if not isinstance(self.backup["device"],str): raise ValueError("Missing mixer identity")
        except (OSError,ValueError,KeyError,TypeError) as error:
            self.error = f"Cannot read stereo return recovery: {error}"

    @property
    def active(self):
        return bool(self.backup or self.error)

    def prepare(self, host, expected):
        if self.error: raise RoutingFailure(self.error)
        with RoutingClient(host) as client:
            device = identity(client, self.backup["device"] if self.backup else expected)
            # A monitor output sourced directly from Aux/LR would bypass send levels.
            outputs = [f"/routing/aux/{i:02d}" for i in range(1,7)]
            routes = client.read(outputs)
            if any(routes[p][:2] != [26+i,10] for i,p in enumerate(outputs)):
                raise RoutingFailure("Main-only playback needs Aux outputs 1–6 sourced from their monitor buses post-fader. Check X AIR routing.")
            # USB 17/18 must not also feed a live channel or an FX return.
            prefixes = [f"/ch/{i:02d}/" for i in range(1,17)] + [f"/rtn/{i}/" for i in range(1,5)]
            sources = client.read([p+s for p in prefixes for s in ("config/rtnsrc","preamp/rtnsw")])
            for p in prefixes:
                if sources[p+"preamp/rtnsw"] == [1] and sources[p+"config/rtnsrc"][0] >= (16 if p.startswith('/ch/') else 8):
                    raise RoutingFailure("USB 17/18 also feeds another console input. Select its live source in X AIR before Main-only playback.")
            if not self.backup:
                values = validate({p:v[0] for p,v in client.read(TARGET).items()})
                backup = {"device": device, "values":values}
                atomic_json(self.path,backup)  # Durable before the first console write.
                self.backup = backup
            try:
                write(client,TARGET)
            except (OSError,ValueError) as error:
                try: self.restore(host,device)
                except (OSError,ValueError) as rollback:
                    raise RoutingFailure(f"Stereo routing failed: {error}. Restore unconfirmed: {rollback}") from error
                raise RoutingFailure(f"Stereo routing failed: {error}. Previous Aux return restored") from error
        return {"device":device}

    def restore(self, host, expected=None):
        if self.error: raise RoutingFailure(self.error)
        if not self.backup: return {}
        with RoutingClient(host) as client:
            device = identity(client,self.backup["device"])
            if expected and expected != device: raise RoutingFailure("Mixer identity changed")
            write(client,self.backup["values"])
        atomic_json(self.path,None)
        self.backup = None
        return {"device":device}
