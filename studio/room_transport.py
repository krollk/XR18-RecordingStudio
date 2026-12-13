"""Persistent XR18 control connection. Writes are explicitly queued, never replayed."""
import asyncio
import struct
import time
from .console import CONTROL_TIMEOUT
from .mixer import osc_string, query
from .routing import parse
from .room_math import same
from .storage import StudioError


class Receiver(asyncio.DatagramProtocol):
    def __init__(self, client): self.client=client
    def datagram_received(self,data,addr): self.client.receive(data)
    def error_received(self,error): self.client.error=str(error)


class RoomTransport:
    def __init__(self, host, expected, port=10024):
        self.host,self.expected,self.port=host,expected,port
        self.transport=None
        self.values={}
        self.counts={}
        self.meters=[0.]*17
        self.meter_at=0
        self.meter_sequence=0
        self.pending={}
        self.read_lock=asyncio.Lock()
        self.flush_lock=asyncio.Lock()
        self.on_invalid=None
        self.on_checked=None
        self.model=None
        self.last_identity=0
        self.error=None
        self.device=None
        self.epoch=0
        self.last_write=0
        self.last_subscription=0

    async def open(self):
        self.transport,_=await asyncio.get_running_loop().create_datagram_endpoint(lambda:Receiver(self),remote_addr=(self.host,self.port))
        await self.verify_identity()

    async def verify_identity(self):
        epoch=self.epoch
        try:
            info=(await self.read(["/xinfo"]))["/xinfo"]
            if (epoch!=self.epoch or len(info)<3 or not isinstance(info[1],str) or not info[1].strip()
                    or not isinstance(info[2],str) or not info[2].startswith("XR18")
                    or (self.model and info[2]!=self.model)
                    or (self.device and info[1]!=self.device) or (self.expected and info[1]!=self.expected)):
                raise OSError("Room Control found a different mixer. Reconnect the verified XR18.")
            self.device,self.model=info[1:3]
            self.last_identity=time.monotonic()
        except OSError as exc:
            if epoch==self.epoch:
                self.close()
                if self.on_invalid: self.on_invalid(self,str(exc))
            raise

    def close(self):
        self.pending.clear(); self.epoch+=1
        self.meters=[0.]*17; self.meter_at=0
        if self.transport: self.transport.close()
        self.transport=None

    def receive(self,data):
        try:
            if data.startswith(osc_string("/meters/1")):
                offset=len(osc_string("/meters/1"))+len(osc_string(",b"))
                if data[len(osc_string("/meters/1")):offset]!=osc_string(",b"): return
                size=struct.unpack_from(">I",data,offset)[0]
                blob=data[offset+4:offset+4+size]
                count=struct.unpack_from("<I",blob)[0]
                if not 18<=count<=256 or len(blob)<4+count*2: return
                db=struct.unpack_from("<"+"h"*count,blob,4)
                self.meters=[10**(v/256/20) for v in db[:16]]+[10**(max(db[16:18])/256/20)]
                self.meter_at=time.monotonic()
                self.meter_sequence+=1
                return
            path,values=parse(data)
            self.values[path]=values
            self.counts[path]=self.counts.get(path,0)+1
        except (ValueError,UnicodeError,struct.error,IndexError,OverflowError): pass

    def send(self,path,value=None):
        if not self.transport: raise OSError("Room Control is disconnected")
        tag = "s" if isinstance(value,str) else "i" if type(value) is int else "f"
        data=query(path) if value is None else osc_string(path)+osc_string(","+tag)+(osc_string(value) if tag=="s" else struct.pack(">"+tag,value))
        self.transport.sendto(data)

    async def read(self,paths):
        async with self.read_lock:
            epoch=self.epoch
            before={p:self.counts.get(p,0) for p in paths}
            pending=set(paths)
            for _ in range(3):
                for p in sorted(pending):
                    if epoch!=self.epoch: raise OSError("Room Control connection changed")
                    self.send(p)
                    await asyncio.sleep(.002)
                deadline=time.monotonic()+.55
                while pending and time.monotonic()<deadline:
                    pending={p for p in pending if self.counts.get(p,0)<=before[p]}
                    if pending: await asyncio.sleep(.01)
                if not pending: return {p:self.values[p] for p in paths}
            raise OSError("XR18 did not answer Room Control: "+", ".join(sorted(pending)[:3]))

    def queue(self,path,value,*,guards=None,sent=None):
        self.last_write=time.monotonic()
        self.pending[path]=(value,guards,sent,self.last_write)

    def withdraw(self, guards):
        # flush() rechecks membership and guard identity after the last
        # await before each send, even for a batch already under way.
        for path, (_, current, _, _) in tuple(self.pending.items()):
            if current is guards:
                del self.pending[path]

    def _require_fresh(self, queued_at):
        if time.monotonic() - min(self.last_identity, queued_at) >= CONTROL_TIMEOUT:
            raise StudioError("Room Control expired. Read the current mix before adjusting it.", 409)

    async def _check_batch(self,batch):
        # Check a coalesced batch once, not every browser movement. A queued
        # target isn't evidence that the desk ever received that value.
        checks,levels={},{}
        for path,(_,guards,sent,queued_at) in batch.items():
            self._require_fresh(queued_at)
            if guards:
                if any(p in checks and checks[p]!=v for p,v in guards.items()):
                    raise StudioError("Console links or routing changed. Read console again.",409)
                checks.update(guards)
            if sent is not None: levels[path]=sent[path]
        if not checks and not levels: return
        raw=await self.read([*checks,*levels])
        if any(raw[p]!=v for p,v in checks.items()):
            raise StudioError("Console links or routing changed. Read console again.",409)
        for path,expected in levels.items():
            values=raw[path]
            if len(values)!=1 or type(values[0]) not in (int,float) or not same(values,[expected]):
                raise StudioError("The console did not confirm the previous input levels. Read the mix again.",409)

    async def flush(self):
        # A queue can outlive the desk at this IP. Never trust the time of
        # the last drag as proof of identity. Check each send, even in a long
        # group fade, and pop only the newest target after the network wait.
        async with self.flush_lock:
            epoch=self.epoch
            while self.pending and epoch==self.epoch:
                batch=self.pending.copy()
                try:
                    await self._check_batch(batch)
                    for path,(_,guards,sent,queued_at) in batch.items():
                        if epoch!=self.epoch or not self.pending: break
                        self._require_fresh(queued_at)
                        await self.verify_identity()
                        if epoch!=self.epoch or path not in self.pending: continue
                        value,current_guards,current_sent,queued_at=self.pending[path]
                        if current_guards is not guards or current_sent is not sent: continue
                        self._require_fresh(queued_at)
                        if guards and self.on_checked: self.on_checked(guards)
                        self.pending.pop(path)
                        self.send(path,value)
                        if sent is not None: sent[path]=value
                        await asyncio.sleep(.008)
                except (StudioError,OSError) as error:
                    if epoch==self.epoch:
                        self.close()
                        if self.on_invalid: self.on_invalid(self,str(error))
                    raise

    def subscribe(self):
        if time.monotonic()-self.last_subscription>4:
            self.send("/xremote")
            self.send("/meters","/meters/1")
            self.last_subscription=time.monotonic()
