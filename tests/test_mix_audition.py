import asyncio
import copy
import json
import wave
import struct
import subprocess
from dataclasses import replace
from pathlib import Path
import pytest
from studio.service import Studio
from studio.engine import Engine
from studio.storage import StudioError
from studio.edits import EditConflict
from test_storage import saved


def payload(take):
    return {"session":take["session"],"take":take["take"],"generation":take["generation"],"revision":take["mix_history"]["revision"],"owner":"mix-test-browser","mix":copy.deepcopy(take["mix"])}


async def test_mix_revision_history_and_generation(config,fake_engine):
    studio=Studio(config,fake_engine);saved(studio.storage)
    take=studio.take_detail("Rehearsal","take-0001");p=payload(take)
    p["mix"]["master_db"]=-5
    result=await studio.command("mix",p)
    assert result["mix_history"]["can_undo"]
    with pytest.raises(EditConflict):await studio.command("mix",p)
    p["revision"]=result["mix_history"]["revision"];p["action"]="undo"
    result=await studio.command("mix",p)
    assert result["mix"]["master_db"]==0
    p["generation"]="old"
    with pytest.raises(StudioError,match="replaced"):await studio.command("mix",p)


@pytest.mark.parametrize("rate",[44100,48000])
async def test_live_audition_mix_loop_seek_and_clip_protection(config,native_process,rate):
    engine=Engine(config.socket)
    paths=[]
    for i,level in enumerate((.25,.125),1):
        path=config.drive/f"signal-{i}.wav"
        with wave.open(str(path),"wb") as f:
            f.setparams((1,3,rate,rate*3,"NONE","not compressed"));f.writeframes(int(level*8388608).to_bytes(3,"little",signed=True)*(rate*3))
        paths.append({"path":str(path),"outputs":[i]})
    mix={"master_db":0,"channels":[{"input":i,"gain_db":0,"pan":pan,"mute":False,"solo":False} for i,pan in ((1,-1),(2,1))]}
    await engine.call("play",rate=rate,tracks=paths,frames=rate*3,mix=mix,loop={"enabled":True,"start":0,"end":1})
    await asyncio.sleep(.15)
    s=await engine.call("status")
    assert s["meters"][:16]==[0]*16 and s["meters"][16:]==pytest.approx([.25,.125],abs=1e-5)
    job={"rate":rate,"frames":rate*3,"directory":str(config.drive),"mix":mix,"output":str(config.drive/"rendered.wav")}
    for i,path in enumerate(paths,1):
        (config.drive/f"ch-{i:02d}.wav").write_bytes(Path(path['path']).read_bytes())
    spec=config.drive/'render-job.json';spec.write_text(json.dumps(job))
    result=await asyncio.to_thread(subprocess.run,[config.engine,'--render',str(spec)],capture_output=True,text=True,check=True)
    assert json.loads(result.stdout)['attenuation_db']==0
    audio=await asyncio.to_thread(subprocess.run,['ffmpeg','-v','error','-i',job['output'],'-f','f32le','-'],capture_output=True,check=True)
    assert struct.unpack('<ff',audio.stdout[:8])==pytest.approx(s['meters'][16:],abs=1e-6)
    mix["channels"][0]["mute"]=True
    await engine.call("mix-update",mix=mix);await asyncio.sleep(.2)
    s=await engine.call("status")
    assert s["meters"][16]<.001 and s["meters"][17]==pytest.approx(.125,abs=1e-5)
    mix["channels"][0]["mute"]=False;mix["channels"][0]["solo"]=True;mix["channels"][0]["gain_db"]=12;mix["master_db"]=12
    await engine.call("mix-update",mix=mix);await asyncio.sleep(.15)
    s=await engine.call("status")
    assert .85<s["meters"][16]<.9 and s["gain_reduction_db"]<0
    assert s["meters"][17]<.001
    await engine.call("pause");await engine.call("seek",seconds=1.5);await engine.call("resume")
    for start in (1.2,.2,2):
        await engine.call("loop",enabled=True,start=start,end=start+.4,restart=True)
        await asyncio.sleep(.1)
        s=await engine.call("status")
        assert s["mode"]=="playing" and start<=s["seconds"]<start+.45
    assert s["xruns"]==0
    await engine.call("stop")


async def test_audition_draft_survives_browser_departure(config,fake_engine):
    s=Studio(config,fake_engine);saved(s.storage)
    target={"session":"Rehearsal","take":"take-0001"}
    t=s.take_detail(**target);await s.command("play",{**target,"mode":"audition"})
    p=payload(t);p["mix"]["master_db"]=-12
    await s.command("mix-update",p)
    s._flush_mix_drafts(force=True)
    assert s.take_detail(**target)["mix"]["master_db"]==-12
    with pytest.raises(EditConflict):await s.command("mix-update",p)
