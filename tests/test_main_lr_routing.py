import copy
import socket
import struct
import threading
import pytest
from studio.main_lr_routing import MainLrRouting,TARGET,MAIN_SOURCE
from studio.routing import RoutingClient,RoutingFailure,parse
from studio.mixer import osc_string
from studio.storage import read_json


@pytest.fixture
def peer(monkeypatch):
    sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    sock.bind(('127.0.0.1',0));sock.settimeout(.03)
    state={'device':'Main-LR-test','values':{MAIN_SOURCE:0,
        '/routing/usb/17/src':16,'/routing/usb/18/src':17,
        '/routing/usb/17/pos':0,'/routing/usb/18/pos':2},'writes':[],'reject':None,'errors':[]}
    stop=threading.Event()
    def serve():
        while not stop.is_set():
            try:data,address=sock.recvfrom(4096)
            except socket.timeout:continue
            try:
                path,args=parse(data)
                if args:
                    assert path in TARGET and type(args[0]) is int
                    state['writes'].append((path,args[0]))
                    if state['reject'] != (path,args[0]):state['values'][path]=args[0]
                    sock.sendto(data,address)
                else:
                    args=['127.0.0.1',state['device'],'XR18V2','1.26'] if path=='/xinfo' else [state['values'][path]]
                    tags=''.join('s' if isinstance(v,str) else 'i' for v in args)
                    reply=osc_string(path)+osc_string(','+tags)
                    for tag,value in zip(tags,args):reply+=osc_string(value) if tag=='s' else struct.pack('>i',value)
                    sock.sendto(reply,address)
            except Exception as error:state['errors'].append(error);break
    thread=threading.Thread(target=serve);thread.start()
    monkeypatch.setattr('studio.main_lr_routing.RoutingClient',lambda host:RoutingClient(host,sock.getsockname()[1],.025))
    yield state
    stop.set();thread.join(2);sock.close()
    assert not state['errors']


def test_only_four_usb_sends_change_and_restart_restores(config,peer):
    before=copy.deepcopy(peer['values'])
    routing=MainLrRouting(config.routing_backup)
    routing.prepare('127.0.0.1',peer['device'])
    assert read_json(config.routing_backup)['values']=={p:before[p] for p in TARGET}
    assert {p:peer['values'][p] for p in TARGET}==TARGET
    routing.verify('127.0.0.1',peer['device'])
    recovered=MainLrRouting(config.routing_backup)
    recovered.restore('127.0.0.1',peer['device'])
    assert peer['values']==before and not recovered.active


def test_unsupported_speaker_route_and_wrong_console_never_write(config,peer):
    routing=MainLrRouting(config.routing_backup)
    peer['values'][MAIN_SOURCE]=1
    with pytest.raises(RoutingFailure):routing.prepare('127.0.0.1',peer['device'])
    peer['values'][MAIN_SOURCE]=0
    with pytest.raises(RoutingFailure):routing.prepare('127.0.0.1','Other console')
    assert not peer['writes'] and not routing.active


def test_failed_prepare_restores_original_usb_sends(config,peer):
    before=copy.deepcopy(peer['values'])
    peer['reject']=('/routing/usb/18/src',37)
    routing=MainLrRouting(config.routing_backup)
    with pytest.raises(RoutingFailure,match='restored'):routing.prepare('127.0.0.1',peer['device'])
    assert peer['values']==before and not routing.active


def test_failed_restore_keeps_durable_recovery_and_rejects_another_console(config,peer):
    routing=MainLrRouting(config.routing_backup)
    routing.prepare('127.0.0.1',peer['device'])
    peer['reject']=('/routing/usb/17/src',16)
    with pytest.raises(RoutingFailure):routing.restore('127.0.0.1',peer['device'])
    assert routing.active and read_json(config.routing_backup)
    peer['device']='Another console'
    writes=len(peer['writes'])
    with pytest.raises(RoutingFailure):routing.restore('127.0.0.1')
    assert len(peer['writes'])==writes


def test_backup_must_be_durable_before_writing(config,peer,monkeypatch):
    def fail(*args):raise OSError('Disk unavailable')
    monkeypatch.setattr('studio.main_lr_routing.atomic_json',fail)
    routing=MainLrRouting(config.routing_backup)
    with pytest.raises(OSError):routing.prepare('127.0.0.1',peer['device'])
    assert not peer['writes'] and not routing.active


def test_external_route_change_aborts_verification(config,peer):
    routing=MainLrRouting(config.routing_backup)
    routing.prepare('127.0.0.1',peer['device'])
    peer['values']['/routing/usb/17/pos']=8
    writes=len(peer['writes'])
    with pytest.raises(RoutingFailure):routing.verify('127.0.0.1',peer['device'])
    assert len(peer['writes'])==writes
