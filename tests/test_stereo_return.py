import asyncio
import copy
import socket
import struct
import threading
from dataclasses import replace
import pytest
from studio.stereo_return import StereoReturn, TARGET, PREFIX, RoutingClient
from studio.routing import profile, parse
from studio.mixer import osc_string
from studio.service import Studio
from studio.storage import StudioError, read_json
from test_storage import saved


@pytest.fixture
def stereo_peer(monkeypatch):
    sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);sock.bind(('127.0.0.1',0));sock.settimeout(.05)
    values={**profile('recording'),**TARGET}
    values.update({'/lr/mix/on':1, '/lr/mix/fader':.75})
    values.update({f'/rtn/{i}/{p}':0 for i in range(1,5) for p in ('config/rtnsrc','preamp/rtnsw')})
    values.update({PREFIX+'mix/fader':.43,PREFIX+'mix/on':0,PREFIX+'preamp/rtnsw':0,PREFIX+'eq/on':1,PREFIX+'mix/01/level':.7})
    state={'values':values,'device':'Stereo-test','writes':[],'reject':None,'missing':None,'bad_output':False,'errors':[]}
    stop=threading.Event()
    def serve():
        while not stop.is_set():
            try:packet,addr=sock.recvfrom(4096)
            except socket.timeout:continue
            try:
                path,args=parse(packet)
                if path==state['missing']:continue
                if args:
                    assert path in TARGET or (state.get('allow_usb') and path.startswith('/routing/usb/'))
                    state['writes'].append((path,args[0]))
                    if (path,args[0])!=state['reject']:values[path]=args[0]
                    sock.sendto(packet,addr)
                    continue
                if path=='/xinfo':args=['127.0.0.1',state['device'],'XR18V2','1.26']
                elif path.startswith('/routing/aux/'):
                    n=int(path[-2:]);args=[16 if state['bad_output'] else 25+n,10]
                else:args=[values[path]]
                tags=''.join('s' if isinstance(v,str) else 'i' if type(v) is int else 'f' for v in args)
                raw=osc_string(path)+osc_string(','+tags)
                for tag,v in zip(tags,args):raw+=osc_string(v) if tag=='s' else struct.pack('>'+tag,v)
                sock.sendto(raw,addr)
            except Exception as e:state['errors'].append(e);break
    thread=threading.Thread(target=serve);thread.start()
    monkeypatch.setattr('studio.stereo_return.RoutingClient',lambda host,*args:RoutingClient(host,sock.getsockname()[1],.025))
    yield state
    stop.set();thread.join(2);sock.close()
    assert not state['errors']


def test_only_aux_writes_restore_and_restart(config,stereo_peer):
    before=copy.deepcopy(stereo_peer['values']);path=config.routing_backup.with_name('stereo.json')
    r=StereoReturn(path);r.prepare('127.0.0.1','Stereo-test')
    assert all(p.startswith(PREFIX) for p,v in stereo_peer['writes'])
    assert all(stereo_peer['values'][p]==pytest.approx(v,abs=.0015) for p,v in TARGET.items())
    assert all(stereo_peer['values'][p]==v for p,v in before.items() if p not in TARGET)
    assert read_json(path)['values']==pytest.approx({p:before[p] for p in TARGET})
    restarted=StereoReturn(path);restarted.restore('127.0.0.1','Stereo-test')
    assert stereo_peer['values']==pytest.approx(before) and not restarted.active


@pytest.mark.parametrize('failure',['identity','missing','output','reject','other_return'])
def test_failed_preparation_keeps_previous_controls(config,stereo_peer,failure):
    before=copy.deepcopy(stereo_peer['values']);r=StereoReturn(config.routing_backup.with_name('stereo.json'))
    if failure=='identity':stereo_peer['device']='Different'
    if failure=='missing':stereo_peer['missing']=PREFIX+'mix/lr'
    if failure=='output':stereo_peer['bad_output']=True
    if failure=='reject':stereo_peer['reject']=(PREFIX+'mix/fader',.75)
    if failure=='other_return':
        stereo_peer['values']['/rtn/1/config/rtnsrc']=8;stereo_peer['values']['/rtn/1/preamp/rtnsw']=1
        before=copy.deepcopy(stereo_peer['values'])
    with pytest.raises(OSError):r.prepare('127.0.0.1','Stereo-test')
    assert stereo_peer['values']==pytest.approx(before)
    if failure!='reject':assert not stereo_peer['writes']


async def test_service_audition_resume_stop_isolation_and_room_guard(config,fake_engine,stereo_peer):
    s=Studio(replace(config,mixer_ip='127.0.0.1'),fake_engine);saved(s.storage)
    before=copy.deepcopy(stereo_peer['values'])
    await s.command('play',{'session':'Rehearsal','take':'take-0001','mode':'audition'})
    assert s.stereo_return.active and s.snapshot()['soundcheck']['return_available']
    assert not (await s.command('room',{'destination':'main'}))['ready']
    with pytest.raises(StudioError):await s.command('room',{'destination':'main','action':'groups','groups':[]})
    assert not s.room.directory.exists()
    await s.command('pause',{});await s.command('play',{})
    assert s.state=='playing'
    await s.command('stop',{})
    assert s.state=='idle' and not s.stereo_return.active
    assert stereo_peer['values']==pytest.approx(before)


async def test_natural_end_and_engine_failure_restore_return(config,fake_engine,stereo_peer):
    s=Studio(replace(config,mixer_ip='127.0.0.1'),fake_engine);saved(s.storage)
    before=copy.deepcopy(stereo_peer['values'])
    await s.command('play',{'session':'Rehearsal','take':'take-0001','mode':'audition'})
    fake_engine.mode='idle'
    task=asyncio.create_task(s._monitor())
    try:
        for _ in range(40):
            if not s.stereo_return.active:break
            await asyncio.sleep(.05)
        assert not s.stereo_return.active and stereo_peer['values']==pytest.approx(before)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):await task
