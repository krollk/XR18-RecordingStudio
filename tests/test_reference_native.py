import asyncio
import hashlib
import json
import os
from pathlib import Path
import subprocess
import wave
import pytest
from studio.engine import Engine
from studio.song_reference_store import ReferenceStore
from test_song_reference_store import fixture
from studio.service import Studio


async def test_reference_pause_seek_acknowledgement_and_exact_frozen_position(tmp_path):
    if os.name!='posix':pytest.skip('Linux native transport')
    binary=Path(os.environ.get('XR_TEST_ENGINE','build/xr18-engine')).absolute()
    if not binary.is_file():pytest.skip('Build the Linux native engine')
    track=tmp_path/'test.wav'
    with wave.open(str(track),'wb') as w:
        w.setparams((2,2,48000,480000,'NONE','not compressed'));w.writeframes(b'\0'*480000*4)
    socket=tmp_path/'engine.sock'
    process=subprocess.Popen([str(binary),'--socket',str(socket),'--simulate'])
    try:
        for _ in range(100):
            if socket.exists():break
            await asyncio.sleep(.02)
        engine=Engine(str(socket))
        await engine.call('play',rate=48000,tracks=[{'path':str(track),'outputs':[17,18]}],frames=480000,reference=True)
        previous_epoch=0
        for target in (.25,3.200019,.500009,7.):
            await asyncio.sleep(.06)
            await engine.call('pause')
            async def settled():
                for _ in range(100):
                    status=await engine.call('status')
                    assert not status['error']
                    if not status['reference_pending']:return status
                    await asyncio.sleep(.01)
                pytest.fail('Reference position was never acknowledged')
            paused=await settled()
            assert paused['mode']=='paused' and paused['reference_epoch']>previous_epoch
            await asyncio.sleep(.08)
            assert (await engine.call('status'))['reference_frame']==paused['reference_frame']
            await engine.call('seek',seconds=target)
            sought=await settled()
            assert sought['reference_frame']==round(target*48000)
            assert sought['reference_epoch']>paused['reference_epoch']
            previous_epoch=sought['reference_epoch']
            await engine.call('resume')
            resumed=await settled()
            assert resumed['mode']=='playing'
            await asyncio.sleep(.08)
            assert (await engine.call('status'))['reference_frame']>sought['reference_frame']
        await engine.call('stop')
        assert (await engine.call('status'))['mode']=='idle'
    finally:
        process.terminate();process.wait(timeout=5)


async def test_reference_range_finishes_at_exact_sample_and_loops_back(config, native_process, tmp_path):
    track = tmp_path / "range.wav"
    with wave.open(str(track), "wb") as wav:
        wav.setparams((2, 2, 48000, 48000, "NONE", "not compressed"))
        wav.writeframes(bytes(48000 * 4))
    engine = Engine(config.socket)
    arguments = dict(rate=48000, frames=48000, reference=True, seconds=.15, end_seconds=.22,
                     tracks=[{"path": str(track), "outputs": [17, 18]}])
    assert (await engine.call("play", **arguments))["reference_ranges"]
    for _ in range(100):
        status = await engine.call("status")
        if status["mode"] == "idle":
            break
        await asyncio.sleep(.01)
    else:
        pytest.fail("Bounded playback did not stop")
    assert status["frames"] == round(.22 * 48000)
    assert not status["error"]

    await engine.call("play", **arguments, loop={"enabled": True, "start": .11, "end": .22})
    positions = []
    for _ in range(50):
        status = await engine.call("status")
        assert status["mode"] == "playing" and not status["error"]
        positions.append(status["reference_frame"])
        await asyncio.sleep(.01)
    assert all(round(.11 * 48000) <= frame <= round(.22 * 48000) for frame in positions)
    assert any(b < a for a, b in zip(positions, positions[1:]))
    await engine.call("stop")


def test_render_preserves_length_places_variable_clicks_and_reuses_disk(config,fake_engine):
    if os.name!='posix':pytest.skip('FFmpeg render on Linux')
    studio=Studio(config,fake_engine);song,mapping,job=fixture(studio)
    source=job/'reference.webm'
    with wave.open(str(source),'wb') as w:
        w.setparams((2,2,48000,96000,'NONE','not compressed'));w.writeframes(b'\0'*96000*4)
    song['audio_quality']['source_manifest']['audio_sha256']=hashlib.sha256(source.read_bytes()).hexdigest()
    song['audio_quality']['source_manifest']['decoded_duration_seconds']=2
    mapping['audio_sha256']=song['audio_quality']['source_manifest']['audio_sha256']
    store=studio.songs.reference.store;store.import_map(song,mapping)
    output,frames,_=store.render(song,48000,False,True)
    assert frames==96000
    with wave.open(str(output)) as w:
        assert w.getnframes()==96000
        import array
        data=array.array('h',w.readframes(96000))
    active=[i for i in range(96000) if data[2*i]]
    assert active[0]==9601
    assert all(9600<i<10464 or 38880<i<39744 for i in active)
    previous=output.stat().st_mtime_ns
    assert store.render(song,48000,False,True)[0]==output
    assert output.stat().st_mtime_ns==previous
