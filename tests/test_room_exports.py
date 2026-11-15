import asyncio
import copy
from dataclasses import replace
import json
from pathlib import Path
import signal
import subprocess
import wave
from urllib.parse import quote

import pytest
from studio.edits import annotations_document, annotation_view
from studio.main_lr_routing import TARGET, MAIN_SOURCE
from studio.room import Room
from studio.room_transport import RoomTransport
from studio.room_exports import RoomExports, section
from studio.routing import RoutingClient, RoutingFailure, parse
from studio.service import Studio
from studio.storage import StudioError, atomic_json, read_json, track_filename
from studio.wav import inspect_wav
from test_preamp import InputConsole


class ExportConsole(InputConsole):
    def __init__(self):
        super().__init__()
        self.values[MAIN_SOURCE] = [0]
        for p in TARGET: self.values.setdefault(p,[0])

    def datagram_received(self,data,addr):
        path,args = parse(data)
        if args and path in TARGET:
            self.writes.append((path,args[0]))
            if path != self.reject: self.values[path] = args
            self.transport.sendto(data,addr)
        else: super().datagram_received(data,addr)


@pytest.fixture
async def exporter(config,fake_engine,fake_mixer,monkeypatch):
    peer = ExportConsole()
    transport,_ = await asyncio.get_running_loop().create_datagram_endpoint(lambda:peer,local_addr=('127.0.0.1',0))
    port = transport.get_extra_info('sockname')[1]
    monkeypatch.setattr('studio.main_lr_routing.RoutingClient',lambda host:RoutingClient(host,port,.04))
    s = Studio(replace(config,mixer_ip='127.0.0.1'),fake_engine)
    s.room = Room(s,lambda host,expected:RoomTransport(host,expected,port))
    s.engine_status['simulated'] = True
    fake_mixer['device'] = 'Test console'
    m = s.storage.begin({'mode':'new','session':'Rehearsal','sample_rate':48000,
        'channels':[{'input':1,'name':'Left'},{'input':2,'name':'Right'}]})
    directory = s.storage.generation(m['session'],m['take'],m)
    for c in m['channels']:
        with wave.open(str(directory/track_filename(c)),'wb') as f:
            f.setparams((1,3,48000,48000,'NONE','not compressed'))
            f.writeframes((123456 if c['input']==1 else -456789).to_bytes(3,'little',signed=True)*48000)
    s.storage.commit(m,48000)
    atomic_json(directory/'annotations.json',{'markers':[{'name':'Chorus','seconds':.2,'end_seconds':.4}], 'notes':'','favourite':False})
    v = await s.room.command({'destination':'main'})
    s.console.online(v['identity'])
    p = {**{k:m[k] for k in ('session','take','generation')},'confirmed':True,
        'section':{'kind':'marker','index':0,'start':.2,'end':.4},
        'annotations_revision':annotation_view(annotations_document(s.storage,directory))['revision'],
        'identity':v['identity'],'epoch':v['epoch'],'live_inputs':[]}
    yield s,peer,p,fake_mixer
    if s.room_exports.active: await s.room_exports.cancel()
    await s.room.close();transport.close()


def test_section_is_bounded_and_revision_checked():
    m = {'frames':48000,'sample_rate':48000}
    a = {'revision':'r1','markers':[{'name':'Chorus','seconds':.2,'end_seconds':.4},{'name':'Cue','seconds':.6}]}
    p = {'annotations_revision':'r1','section':{'kind':'marker','index':0,'start':.2,'end':.4}}
    assert section(m,a,p)['end_frame']-section(m,a,p)['start_frame']==9600
    for change in ({'annotations_revision':'old'},{'section':{'kind':'marker','index':0,'start':.1,'end':.4}},
                   {'section':{'kind':'marker','index':1}}, {'section':{'kind':'custom','start':-.1,'end':.4}},
                   {'section':{'kind':'custom','start':.1,'end':float('nan')}},
                   {'section':{'kind':'custom','start':.1,'end':.11}}):
        with pytest.raises(StudioError): section(m,a,{**p,**change})
    assert section(m,a,{**p,'section':{'kind':'whole'}})['end_frame']==48000
    assert section(m,a,{**p,'section':{'kind':'custom','start':.5,'end':.7}})['name']=='Custom section'


async def test_one_pass_publishes_exact_unmixed_audio_and_restores_sends(exporter):
    s,peer,p,mixer = exporter
    before = copy.deepcopy(peer.values)
    result = await s.command('room-export',p|{'action':'start'})
    assert result['state']=='preparing' and s.state=='exporting' and s.storage.pins
    await asyncio.wait_for(s.room_exports.task,10)
    status = s.room_exports.status
    assert status['state']=='complete',status
    value = status['export']
    assert value['frames']==9600 and value['section']['name']=='Chorus' and value['simulated']
    assert peer.values==before and not s.room_exports.routing.active and not s.storage.pins
    assert s.state=='idle' and not read_json(s.room_exports.owner_path)
    assert [command for command,_ in s.engine.calls]==['stop']
    listed = s.room_exports.listing(p)['exports']
    assert listed==[value]
    wav,_ = s.room_exports.download(p['session'],p['take'],p['generation'],value['id'],'main-lr.wav')
    assert inspect_wav(wav)=={'frames':9600,'channels':2,'sample_rate':48000,'bits':24}
    # libsndfile RF64 data starts after its headers; find the data chunk using a
    # real chunk walk rather than assuming a fixed header or searching samples.
    with wav.open('rb') as f:
        f.seek(12)
        import struct
        while True:
            tag,size=struct.unpack('<4sI',f.read(8))
            if tag==b'data': break
            f.seek(size+(size&1),1)
        assert f.read(6)==(123456).to_bytes(3,'little',signed=True)+(-456789).to_bytes(3,'little',signed=True)
    mp3,_ = s.room_exports.download(p['session'],p['take'],p['generation'],value['id'],'main-lr.mp3')
    assert mp3.stat().st_size>100
    assert len(mixer['switches'])==1 and s._live_candidate() # ordinary Return Live recovery remains
    # Renaming a folder leaves generation metadata intact. Resolve the current
    # location for download links, as the rest of Library does.
    old=s.storage.take_path(p['session'],p['take']);old.rename(old.with_name('Renamed'))
    renamed=s.room_exports.listing(p|{'take':'Renamed'})['exports'][0]
    assert renamed['take']=='Renamed'
    new_path,meta=s.room_exports.download(p['session'],'Renamed',p['generation'],value['id'],'main-lr.wav')
    assert new_path.is_file() and meta['take']=='Renamed'


@pytest.mark.parametrize('change', [ {'confirmed':False}, {'generation':'gen-'+'0'*32},
    {'annotations_revision':'old'}, {'epoch':-1}, {'section':{'kind':'custom','start':0,'end':2}} ])
async def test_invalid_export_cannot_stop_or_write(exporter,change):
    s,peer,p,_ = exporter
    with pytest.raises(StudioError): await s.command('room-export',p|change|{'action':'start'})
    assert not s.engine.calls and not peer.writes and not s.room_exports.active and not s.storage.pins


async def test_unsupported_speaker_route_refuses_before_transport_write(exporter):
    s,peer,p,_=exporter
    peer.values[MAIN_SOURCE]=[1]
    with pytest.raises(RoutingFailure): await s.command('room-export',p|{'action':'start'})
    assert not s.engine.calls and not peer.writes


async def test_export_keeps_existing_soundcheck_routing_and_cancel_has_no_file(exporter):
    s,peer,p,mixer=exporter
    s.loaded={k:p[k] for k in ('session','take')};s.playback_generation=p['generation'];s.playback_mode='multitrack'
    s.live_backup={'device':'Test console','values':copy.deepcopy(mixer['values'])}
    s.state='playing';s.engine.mode='playing'
    await s.command('room-export',p|{'action':'start'})
    for _ in range(100):
        if s.room_exports.status['state']=='capturing':break
        await asyncio.sleep(.01)
    with pytest.raises(StudioError): await s.command('play',{})
    await s.command('stop',{})
    assert s.room_exports.status['state']=='cancelled' and s.state=='idle'
    assert not s.room_exports.listing(p)['exports'] and not mixer['switches']
    assert not s.room_exports.routing.active and not s.storage.pins


async def test_capture_failure_rolls_back_without_publishing(exporter):
    s,peer,p,_=exporter
    s.config=replace(s.config,engine='/bin/false')
    before=copy.deepcopy(peer.values)
    await s.command('room-export',p|{'action':'start'})
    await s.room_exports.task
    assert s.room_exports.status['state']=='error'
    assert peer.values==before and not s.room_exports.routing.active and s.state=='idle'
    assert not s.room_exports.listing(p)['exports'] and not s.storage.pins


async def test_cancel_reports_failed_restore_and_blocks_transport_until_recovered(exporter):
    s,peer,p,_=exporter
    before=copy.deepcopy(peer.values)
    await s.command('room-export',p|{'action':'start'})
    for _ in range(100):
        if s.room_exports.status['state']=='capturing':break
        await asyncio.sleep(.01)
    peer.reject='/routing/usb/17/src'
    await s.room_exports.cancel()
    assert s.room_exports.status['state']=='error'
    assert 'restoration is unconfirmed' in s.room_exports.status['error']
    assert s.room_exports.routing.active and s.snapshot()['soundcheck']['return_available']
    with pytest.raises(StudioError,match='Return Live'):await s.command('play',{})
    peer.reject=None
    await s.room_exports.recover()
    assert not s.room_exports.routing.active and peer.values==before


async def test_restart_recovers_owned_partial_and_routing(exporter):
    s,peer,p,_=exporter
    before=copy.deepcopy(peer.values)
    e=s.room_exports;root=e.root(p['session'],p['take']);root.mkdir()
    identifier='a'*32;pending=root/('.pending-'+identifier);pending.mkdir();(pending/'incomplete.wav').write_bytes(b'partial')
    atomic_json(e.owner_path,{**p,'id':identifier})
    await asyncio.to_thread(e.routing.prepare,s.console.ip,s.console.expected)
    recovered=RoomExports(s)
    await recovered.recover()
    assert peer.values==before and not recovered.routing.active and not pending.exists()
    assert not read_json(e.owner_path)


@pytest.mark.parametrize('rate',[44100,48000])
def test_native_one_pass_exact_section_and_channels(config,tmp_path,rate):
    output=tmp_path/'main-lr.wav';tracks=[]
    for channel in (1,2,3):
        path=tmp_path/f'{channel}.wav'
        with wave.open(str(path),'wb') as f:
            f.setparams((1,3,rate,rate,'NONE','not compressed'))
            f.writeframes(b''.join((i*channel).to_bytes(3,'little',signed=True) for i in range(rate)))
        tracks.append({'input':channel,'path':str(path)})
    job={'rate':rate,'frames':rate,'start_frame':rate//5,'end_frame':rate//2,
        'tracks':tracks,'output':str(output),'device':'unused','simulate':True}
    path=tmp_path/'job.json';atomic_json(path,job)
    run=subprocess.run([config.engine,'--print-main-lr',str(path)],capture_output=True,timeout=5)
    assert run.returncode==0,run.stderr
    result=json.loads(run.stdout.splitlines()[-1]);assert result['frames']==rate//2-rate//5 and result['simulated']
    assert inspect_wav(output)['frames']==result['frames']
    # WAV through ffmpeg verifies every sample of the bounded, ordered return.
    raw=subprocess.check_output(['ffmpeg','-v','error','-i',str(output),'-f','s24le','-'])
    expected=b''.join(i.to_bytes(3,'little',signed=True)+(i*2).to_bytes(3,'little',signed=True) for i in range(rate//5,rate//2))
    assert raw==expected


def test_native_cancel_never_reports_completion(config,tmp_path):
    path=tmp_path/'source.wav'
    with wave.open(str(path),'wb') as f:
        f.setparams((1,3,48000,480000,'NONE','not compressed'));f.writeframes(b'\0'*480000*3)
    job={'rate':48000,'frames':480000,'start_frame':0,'end_frame':480000,
        'tracks':[{'input':1,'path':str(path)}],'output':str(tmp_path/'out.wav'),'device':'unused','simulate':True}
    p=tmp_path/'job.json';atomic_json(p,job)
    child=subprocess.Popen([config.engine,'--print-main-lr',str(p)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    assert b'progress' in child.stdout.readline()
    child.send_signal(signal.SIGTERM);stdout,stderr=child.communicate(timeout=4)
    assert child.returncode!=0 and b'complete' not in stdout and not (tmp_path/'out.wav').exists()


async def test_export_download_range_filename_and_invalid_path(exporter):
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from studio.web import STUDIO,boundaries,room_export_download
    s,peer,p,_=exporter
    await s.command('room-export',p|{'action':'start'});await s.room_exports.task
    value=s.room_exports.status['export']
    app=web.Application(middlewares=[boundaries]);app[STUDIO]=s
    app.router.add_get('/api/room-exports/{session}/{take}/{generation}/{identifier}/{filename}',room_export_download)
    base='/api/room-exports/'+ '/'.join(quote(p[k],safe='') for k in ('session','take','generation'))+'/'+value['id']
    async with TestClient(TestServer(app)) as client:
        response=await client.get(base+'/main-lr.wav?download=1',headers={'Range':'bytes=0-31'})
        assert response.status==206 and len(await response.read())==32
        assert "Main%20LR.wav" in response.headers['Content-Disposition']
        assert response.headers['Content-Range'].startswith('bytes 0-31/')
        await asyncio.sleep(.02)
        assert not s.storage.pins
        for suffix in ('/job.json','/export.json','/unknown.mp3'):
            response=await client.get(base+suffix)
            assert response.status==404
