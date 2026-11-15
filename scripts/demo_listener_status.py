"""Isolated full-app reference verification with synthetic audio and OSC console."""
import copy, asyncio, math, struct, sys, tempfile, wave, hashlib, os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tests'))
from aiohttp import web
from demo_desk import DemoConsole
from test_songs import song
from studio.config import Config
from studio.web import create_app, STUDIO
from studio.song_reference_store import structure

async def main():
    with tempfile.TemporaryDirectory(prefix='xrsm3-ui-') as tmp:
        root=Path(tmp);drive=root/'drive';drive.mkdir()
        cfg=Config(drive=drive,require_mount=False,reserve_bytes=0,minimum_minutes=1,
            socket=str(root/'engine.sock'),routing_backup=root/'routing.json',
            engine=str(Path(os.environ.get('XR_TEST_ENGINE','artifacts/xrsm-3/phase2/xr18-engine')).absolute()),
            mixer_ip='127.0.0.1',host='127.0.0.1',port=8095)
        source=root/'song-cloud-jobs/test/reference.webm';source.parent.mkdir(parents=True)
        duration=int(os.environ.get('XRSM3_DEMO_SECONDS','10'))
        with wave.open(str(source),'wb') as output:
            output.setparams((2,2,48000,48000*duration,'NONE','not compressed'))
            second=b''.join(struct.pack('<hh',*(int(4000*math.sin(2*math.pi*220*i/48000)),)*2) for i in range(48000))
            for _ in range(duration):output.writeframes(second)
        value=song();value['title']='Reference transport verification'
        value['arrangement']['sections'][0]['lyrics']=[{'text':'First test phrase','start_bar':1,'start_beat':1},{'text':'Second test phrase','start_bar':2,'start_beat':1}]
        key=hashlib.sha256(source.read_bytes()).hexdigest()
        value['audio_quality']={'source_manifest':{'audio_sha256':key,'decoded_duration_seconds':duration}}
        mapping={'audio_sha256':key,'structure_sha256':structure(value),'anchors':[
            {'seconds':t,'section_id':value['arrangement']['sections'][0]['id'],'bar':1+i//4,'beat':1+i%4}
            for i,t in enumerate((.2,.81,1.37,2.04,2.6,3.18,3.71,4.3,4.92,5.51,6.03,6.62))]}
        console,_=await asyncio.get_running_loop().create_datagram_endpoint(DemoConsole,local_addr=('127.0.0.1',10024))
        process=await asyncio.create_subprocess_exec(cfg.engine,'--socket',cfg.socket,'--simulate')
        runner=None
        try:
            while not Path(cfg.socket).exists(): await asyncio.sleep(.02)
            app=create_app(cfg);runner=web.AppRunner(app);await runner.setup()
            studio=app[STUDIO];library=studio.songs.read()
            studio.songs.save({'songs':[value],'revision':library['revision']})
            if not os.environ.get('XRSM3_DEMO_MISSING_MAP'):
                studio.songs.reference.store.import_map(value,mapping)
            from studio import reference_verification as verification
            other=copy.deepcopy(value);other['id']='review-example';other['title']='Structure changed example'
            studio.songs.save({'songs':[value,other],'revision':studio.songs.read()['revision']})
            for item in [value,other]:
                state=verification.status(studio.songs.reference.store,item,mapping)
                for section in item['arrangement']['sections']:
                    verification.check(studio.songs.reference.store,item,mapping,section['id'],True,state['basis'])
            other['arrangement']['sections'][1]['bars']+=1
            studio.songs.save({'songs':[value,other],'revision':studio.songs.read()['revision']})
            await web.TCPSite(runner,cfg.host,cfg.port).start()
            print('Reference demo: http://localhost:8095',flush=True)
            await asyncio.Event().wait()
        finally:
            if runner:await runner.cleanup()
            console.close();process.terminate();await process.wait()
if __name__=='__main__':
    try:asyncio.run(main())
    except KeyboardInterrupt:pass
