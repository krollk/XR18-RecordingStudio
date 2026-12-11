"""Disposable full application for section-markers-browser.mjs (Linux simulator)."""
import asyncio
import hashlib
import os
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
from aiohttp import web
from demo_desk import DemoConsole
from test_section_markers import fixture_chart
from studio.config import Config
from studio.song_reference_store import structure
from studio.web import STUDIO, create_app


async def main():
    with tempfile.TemporaryDirectory(prefix='xrsm81-') as folder:
        root = Path(folder)
        drive = root / 'drive'
        drive.mkdir()
        cfg = Config(drive=drive, require_mount=False, reserve_bytes=0, minimum_minutes=1,
                     socket=str(root/'engine.sock'), routing_backup=root/'routing.json',
                     engine=str(Path(os.environ.get('XR_TEST_ENGINE', ROOT/'build/xr18-engine')).resolve()),
                     mixer_ip='127.0.0.1', host='127.0.0.1', port=18081)
        chart = fixture_chart()
        chart.update(id='marker-chart', title='Marker chart', bpm=240)
        recording = fixture_chart()
        recording.update(id='marker-wave', title='Marker waveform', bpm=240)
        source = root/'song-cloud-jobs/test/reference.webm'
        source.parent.mkdir(parents=True)
        with wave.open(str(source),'wb') as audio:
            audio.setparams((1,2,8000,0,'NONE','none'))
            audio.writeframes((b'\x10\x00'*120+b'\x00\x00'*1880)*180)
        sha = hashlib.sha256(source.read_bytes()).hexdigest()
        recording['audio_quality']={'source_manifest':{'audio_sha256':sha,'decoded_duration_seconds':45}}
        anchors = []
        for section in recording['arrangement']['sections']:
            pulses=3 if section.get('meter')=='3/4' else 4
            for bar in range(section['bars']):
                for beat in range(pulses):
                    anchors.append(dict(seconds=.12+len(anchors)*.25, section_id=section['id'],bar=bar+1,beat=beat+1))
        console,_=await asyncio.get_running_loop().create_datagram_endpoint(DemoConsole,local_addr=('127.0.0.1',10024))
        process=await asyncio.create_subprocess_exec(cfg.engine,'--socket',cfg.socket,'--simulate')
        runner=None
        try:
            while not Path(cfg.socket).exists():
                if process.returncode is not None: raise RuntimeError('Simulator exited')
                await asyncio.sleep(.02)
            app=create_app(cfg)
            runner=web.AppRunner(app)
            await runner.setup()
            songs=app[STUDIO].songs
            # Exercise both native cue paths without a speech model or a physical speaker.
            cue = root/'cue.wav'
            with wave.open(str(cue),'wb') as clip:
                clip.setparams((1,2,48000,0,'NONE','none'))
                clip.writeframes((b'\x80\x10'*40+b'\x80\xef'*40)*48)
            songs.speech.prepare = lambda phrases,rate: ({p:{'seconds':.08,'path':str(cue)} for p in phrases}, [])
            songs.save({'songs':[chart,recording],'revision':songs.read()['revision']})
            songs.reference.store.import_map(recording,dict(anchors=anchors,audio_sha256=sha,structure_sha256=structure(recording)))
            await web.TCPSite(runner,cfg.host,cfg.port).start()
            print('Disposable marker fixtures ready on port 18081',flush=True)
            await asyncio.Event().wait()
        finally:
            if runner: await runner.cleanup()
            console.close()
            if process.returncode is None:
                process.terminate()
                await process.wait()


if __name__=='__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
