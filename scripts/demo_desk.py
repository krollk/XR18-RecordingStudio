"""Isolated desk preview: synthetic audio and a loopback-only OSC console."""
import asyncio
import argparse
import math
import sys
import tempfile
from pathlib import Path
from aiohttp import web
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tests"))
from test_room_control import meter_packet
from test_preamp import InputConsole
from studio.config import Config
from studio.storage import Storage, track_filename, atomic_json
from studio.library import rf64_header
from studio.routing import profile, parse
from studio.stereo_return import TARGET
from studio.web import create_app, STUDIO


class DemoConsole(InputConsole):
    def __init__(self):
        super().__init__()
        self.values.update({p:[v] for p,v in profile("recording").items()})
        self.values.update({p:[v] for p,v in TARGET.items() if p not in self.values})
        self.values['/routing/main/01/src']=[0]
        self.values.update({f'/rtn/{i}/{p}':[0] for i in range(1,5) for p in ('config/rtnsrc','preamp/rtnsw')})
        self.subscribers={}
    def connection_made(self,transport):
        super().connection_made(transport)
        self.tick()
    def tick(self):
        now=asyncio.get_running_loop().time()
        packet=meter_packet([-30+22*math.sin(now*3+i/3) for i in range(18)])
        for addr,expiry in list(self.subscribers.items()):
            if expiry>now:self.transport.sendto(packet,addr)
            else:self.subscribers.pop(addr)
        self.meter_timer=asyncio.get_running_loop().call_later(.05,self.tick)
    def connection_lost(self,error):self.meter_timer.cancel()
    def datagram_received(self,data,addr):
        path,args=parse(data)
        if path=="/meters":self.subscribers[addr]=asyncio.get_running_loop().time()+10
        elif args and (path in profile("recording") or path in TARGET):
            self.values[path]=args;self.transport.sendto(data,addr)
        else:super().datagram_received(data,addr)


async def main(args=None):
    root=Path(args.drive if args else "artifacts/mixer-release/demo-drive").absolute();root.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="xr18-desk-") as runtime:
        cfg=Config(drive=root,require_mount=False,reserve_bytes=0,minimum_minutes=1,socket=runtime+"/engine.sock",routing_backup=Path(runtime)/"routing.json",engine=str(Path("build/xr18-engine").absolute()),mixer_ip="127.0.0.1",host="127.0.0.1",port=args.port if args else 8088)
        storage=Storage(cfg)
        if not storage.sessions():
            names=["Pav Vocals","Kelvin Vocal","Pav Guitar","Mikey Guitar","Rich Guitar","K Bass","Input 7","Input 8","Kelvin FX","Kelvin Snare","Kelvin HiHat","Kelvin Crash","Kelvin Tom10","Kelvin Tom12","Kelvin Tom16","Kelvin Kick","Aux Left","Aux Right"]
            a=storage.begin({"mode":"new","session":"Desk demo","sample_rate":48000,"channels":[{"input":i+1,"name":n} for i,n in enumerate(names)]})
            directory=storage.generation(a["session"],a["take"],a)
            for c in a["channels"]:
                sample=b"".join(int(math.sin(n*2*math.pi*(120+c["input"]*30)/48000)*400000).to_bytes(3,"little",signed=True) for n in range(48000))
                with (directory/track_filename(c)).open("wb") as f:f.write(rf64_header(48000*12*3,48000));f.write(sample*12)
            storage.commit(a,48000*12)
            atomic_json(directory/"annotations.json",{"markers":[{"name":"Snare","seconds":1,"end_seconds":3},{"name":"Toms","seconds":4,"end_seconds":7},{"name":"Groove","seconds":8,"end_seconds":11}],"notes":"","favourite":False})
        transport,_=await asyncio.get_running_loop().create_datagram_endpoint(DemoConsole,local_addr=("127.0.0.1",10024))
        process=await asyncio.create_subprocess_exec(cfg.engine,"--socket",cfg.socket,"--simulate")
        runner=None
        try:
            while not Path(cfg.socket).exists():await asyncio.sleep(.05)
            app=create_app(cfg);runner=web.AppRunner(app);await runner.setup()
            app[STUDIO].loaded={"session":"Desk demo","take":"take-0001"}
            await web.TCPSite(runner,cfg.host,cfg.port).start()
            print(f"Desk demo ready: http://localhost:{cfg.port}",flush=True)
            await asyncio.Event().wait()
        finally:
            if runner:await runner.cleanup()
            transport.close();process.terminate();await process.wait()

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drive",default="artifacts/mixer-release/demo-drive")
    parser.add_argument("--port",type=int,default=8088)
    try:asyncio.run(main(parser.parse_args()))
    except KeyboardInterrupt:pass
