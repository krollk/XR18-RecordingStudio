import asyncio
import json
from pathlib import Path
import subprocess
import struct
import wave
import pytest
from studio.engine import Engine
from studio.service import Studio
from studio.wav import inspect_wav
from studio.storage import StudioError


async def test_native_capture_playback_and_render(config, native_process):
    engine = Engine(config.socket)
    studio = Studio(config, engine)
    await studio.startup()
    try:
        channels = [{"input":i,"name":f"Input {i}"} for i in range(1,19)]
        await studio.command("arm", {"mode":"new","session":"Native","channels":channels})
        assert not studio.storage.root.exists()
        await asyncio.sleep(.1)
        await studio.command("start", {})
        await asyncio.sleep(.5)
        await studio.command("stop", {})
        manifest = studio.storage.manifest("Native","take-0001")
        telemetry = await engine.call('status')
        assert 0 <= telemetry['capture_queue_high_water_blocks'] <= telemetry['capture_queue_capacity_blocks']
        assert telemetry['capture_sync_max_ms'] >= 0
        assert manifest["frames"] >= 1024
        directory = studio.storage.generation("Native","take-0001")
        infos = [inspect_wav(p) for p in sorted(directory.glob("input*.wav"))]
        assert len(infos) == 18 and len({info["frames"] for info in infos}) == 1
        assert all(info["bits"] == 24 for info in infos)
        await studio.command("play", {})
        await asyncio.sleep(.08)
        await studio.command("pause", {})
        await studio.command("seek", {"seconds":.05})
        await studio.command("play", {})
        await studio.command("stop", {})
        await studio.command("render", {"session":"Native","take":"take-0001"})
        await asyncio.wait_for(studio.render_task, 20)
        assert studio.render_status["state"] == "complete", studio.render_status
        detail = studio.take_detail("Native","take-0001")
        assert detail["preview_ready"]
        assert detail["preview"]["attenuation_db"] <= 0
        assert inspect_wav(directory/"renders/mix.wav")["frames"] == manifest["frames"]
        await studio.command("play", {"mode":"stereo"})
        await asyncio.sleep(.1)
        status = await engine.call("status")
        assert max(status["meters"][:16]) == 0
        assert max(status["meters"][16:]) > 0
        await studio.command("stop", {})
        await studio.command("arm", {"mode":"overwrite","session":"Native","take":"take-0001","channels":channels[:2]})
        await studio.command("start", {})
        await asyncio.sleep(.15)
        await studio.command("stop", {})
        replacement = studio.storage.manifest("Native","take-0001")
        assert replacement["generation"] != manifest["generation"]
        assert len(replacement["channels"]) == 2
        assert not directory.exists()
        assert not studio.take_detail("Native","take-0001")["preview_ready"]
    finally:
        await studio.close()


async def test_native_rejects_invalid_routing(config, native_process):
    engine = Engine(config.socket)
    with pytest.raises(StudioError):
        await engine.call("probe", rate=96000)
    with pytest.raises(StudioError):
        await engine.call("play", rate=48000, tracks=[], frames=0)


async def test_native_44100_recording(config, native_process):
    from dataclasses import replace
    studio = Studio(replace(config, sample_rate=44100), Engine(config.socket))
    await studio.startup()
    try:
        await studio.command("arm", {"mode":"new","session":"Rate test","channels":[{"input":2,"name":"Second"}]})
        await studio.command("start", {})
        await asyncio.sleep(.1)
        await studio.command("stop", {})
        manifest = studio.storage.manifest("Rate test","take-0001")
        directory = studio.storage.generation("Rate test","take-0001")
        assert inspect_wav(directory/"input2-second.wav")["sample_rate"] == 44100
        assert manifest["sample_rate"] == 44100
    finally:
        await studio.close()


@pytest.mark.parametrize("native_process", [4096], indirect=True)
async def test_native_interrupted_overwrite_preserves_previous(config, native_process):
    from studio.storage import Storage
    from test_storage import saved, armed
    storage = Storage(config)
    previous = saved(storage)
    studio = Studio(config, Engine(config.socket))
    await studio.startup()
    try:
        await studio.command("arm", armed("overwrite"))
        await studio.command("start", {})
        for _ in range(30):
            await asyncio.sleep(.1)
            if studio.state == "idle":
                break
        assert studio.state == "idle" and "disconnection" in studio.error
        assert studio.storage.manifest("Rehearsal", "take-0001") == previous
        assert studio.storage.takes("Rehearsal")[0]["attempts"][0]["status"] == "incomplete"
    finally:
        await studio.close()


@pytest.mark.parametrize("settings,expected", [
    ([(-1,False,False),(1,False,False)], (.75,.5)),
    ([(-1,True,False),(1,False,False)], (0,.5)),
    ([(-1,False,True),(1,False,False)], (.75,0)),
])
def test_native_mix_pan_mute_and_solo(config, native_process, settings, expected):
    directory = config.drive
    for index, value in enumerate((.75,.5),1):
        raw = int(value*8388608).to_bytes(3,"little",signed=True)
        with wave.open(str(directory/f"ch-{index:02d}.wav"),"wb") as audio:
            audio.setparams((1,3,48000,4800,"NONE","not compressed"))
            audio.writeframes(raw*4800)
    mix = {"master_db":0,"channels":[{"input":index,"gain_db":0,"pan":pan,"mute":mute,"solo":solo}
             for index,(pan,mute,solo) in enumerate(settings,1)]}
    job = {"rate":48000,"frames":4800,"directory":str(directory),"mix":mix,"output":str(directory/"mix.wav")}
    path = directory/"job.json"
    path.write_text(json.dumps(job))
    result = subprocess.run([config.engine,"--render",str(path)],capture_output=True,text=True,check=True)
    assert json.loads(result.stdout)["attenuation_db"] == 0
    decoded = subprocess.run(["ffmpeg","-v","error","-i",str(directory/"mix.wav"),"-f","f32le","-"],capture_output=True,check=True).stdout
    left,right = struct.unpack("<ff",decoded[:8])
    assert left == pytest.approx(expected[0],abs=1e-6)
    assert right == pytest.approx(expected[1],abs=1e-6)


def test_native_mix_attenuates_clipping(config, native_process):
    directory = config.drive
    with wave.open(str(directory/"ch-01.wav"),"wb") as audio:
        audio.setparams((1,3,48000,4800,"NONE","not compressed"))
        audio.writeframes(int(.9*8388608).to_bytes(3,"little",signed=True)*4800)
    mix = {"master_db":12,"channels":[{"input":1,"gain_db":12,"pan":0,"mute":False,"solo":False}]}
    job = {"rate":48000,"frames":4800,"directory":str(directory),"mix":mix,"output":str(directory/"mix.wav")}
    path = directory/"job.json"
    path.write_text(json.dumps(job))
    result = subprocess.run([config.engine,"--render",str(path)],capture_output=True,text=True,check=True)
    assert json.loads(result.stdout)["attenuation_db"] < 0
    decoded = subprocess.run(["ffmpeg","-v","error","-i",str(directory/"mix.wav"),"-f","f32le","-"],capture_output=True,check=True).stdout
    assert max(struct.unpack("<"+"f"*(len(decoded)//4),decoded)) == pytest.approx(.999,abs=1e-6)

