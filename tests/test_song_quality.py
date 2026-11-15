import asyncio
import time
import wave
from array import array
from aiohttp.test_utils import TestClient, TestServer
from studio.songs import SpeechCache
from studio.service import Studio
from studio.web import create_app, STUDIO
import json
import shutil
from pathlib import Path


def test_trim_keeps_consonants_and_short_tail(tmp_path):
    path=tmp_path/'voice.wav'
    with wave.open(str(path),'wb') as f:
        f.setparams((1,2,48000,0,'NONE','not compressed'))
        f.writeframes(array('h',[0]*4800+[1000]*9600+[0]*9600).tobytes())
    SpeechCache.trim(path)
    with wave.open(str(path)) as f:
        assert f.getnframes()==9600+384+1440
        assert f.getframerate()==48000


def test_piper_batch_cache_and_failure_keep_click_available(tmp_path,monkeypatch):
    root=tmp_path/'piper';(root/'bin').mkdir(parents=True);(root/'voices').mkdir()
    (root/'bin/python').touch();(root/'voices/en_GB-alba-medium.onnx').touch();(root/'voices/en_GB-alba-medium.onnx.json').touch()
    calls=[]
    monkeypatch.setattr('studio.songs.shutil.which',lambda name:'/mock/'+name)
    def run(args,**kwargs):
        calls.append(args)
        if args[0].endswith('/bin/python'):
            request=json.loads(kwargs['input']);assert len(request['items'])==2
            for item in request['items']:
                with wave.open(item['path'],'wb') as f:
                    f.setparams((1,2,48000,0,'NONE','not compressed'))
                    f.writeframes(array('h',[0]*480+[1000]*9600+[0]*2400).tobytes())
        else:shutil.copy2(args[args.index('-i')+1],args[-1])
    monkeypatch.setattr('studio.songs.subprocess.run',run)
    cache=SpeechCache(tmp_path/'cache',root)
    clips,warnings=cache.prepare(['Intro','2','Intro'],48000)
    assert len(clips)==2 and not warnings and len(calls)==3
    again,warnings=cache.prepare(['2','Intro'],48000)
    assert again==clips and not warnings and len(calls)==3
    def fail(*args,**kwargs):raise OSError('voice failed')
    monkeypatch.setattr('studio.songs.subprocess.run',fail)
    missing,warnings=cache.prepare(['Missing'],48000)
    assert not missing and warnings


def test_clock_rejects_stale_unready_and_other_runs(config,fake_engine):
    s=Studio(config,fake_engine)
    s.state='songs';s.songs.session={'run_id':'active'}
    s.engine_status={'mode':'songs','song_clock_ready':True,'song_run_id':'active','sample_rate':48000,'song_position':{'audible_frame':100}}
    s.engine_sample_at_ms=time.monotonic()*1000
    assert s.song_clock_frame()['run_id']=='active'
    s.engine_status['song_run_id']='old';assert s.song_clock_frame()['run_id'] is None
    s.engine_status['song_run_id']='active';s.engine_status['song_clock_ready']=False
    assert s.song_clock_frame()['run_id'] is None
    s.engine_status['song_clock_ready']=True;s.engine_sample_at_ms-=300
    assert s.song_clock_frame()['run_id'] is None


async def test_audio_clock_and_sync_continue_during_pending_room_readback(config,fake_engine,monkeypatch):
    async with TestClient(TestServer(create_app(config,fake_engine))) as client:
        s=client.server.app[STUDIO];n=0
        def clock():
            nonlocal n
            n+=1
            return {'type':'song-clock','run_id':'test','sequence':n,'sampled_ms':time.monotonic()*1000,'sample_rate':48000,'position':{}}
        monkeypatch.setattr(s,'song_clock_frame',clock)
        entered=asyncio.Event();release=asyncio.Event()
        async def slow(payload): entered.set();await release.wait();return {}
        monkeypatch.setattr(s.room,'command',slow)
        ws=await client.ws_connect('/ws?song_clock=1')
        await ws.send_json({'client':'xr18-studio','id':'room','command':'room','payload':{}})
        await asyncio.wait_for(entered.wait(),1)
        await ws.send_json({'type':'song-clock-ping','client_ms':1234})
        frames=[];sync=None;start=time.monotonic()
        try:
            while len(frames)<15 or sync is None:
                message=await ws.receive_json(timeout=1)
                if message.get('type')=='song-clock': frames.append(message)
                if message.get('type')=='song-clock-sync': sync=message
            assert time.monotonic()-start<.8
            assert sync['client_ms']==1234 and sync['server_ms']>0
            assert all(b['sequence']>a['sequence'] for a,b in zip(frames,frames[1:]))
        finally:
            release.set();await ws.close()


async def test_entry_page_revalidates_after_release(config,fake_engine):
    async with TestClient(TestServer(create_app(config,fake_engine))) as client:
        response=await client.get('/')
        assert response.status==200 and response.headers['Cache-Control']=='no-store'
