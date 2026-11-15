import asyncio
from dataclasses import replace
import pytest
from studio.preamp import command
from studio.room import Room
from studio.room_transport import RoomTransport
from studio.routing import parse, profile
from studio.mixer import osc_string
from studio.service import Studio
from studio.storage import StudioError
from test_room_control import Console


class InputConsole(Console):
    def __init__(self):
        super().__init__()
        self.values.update({p:[v] for p,v in profile('recording').items()})
        for i in range(1,17):
            self.values[f'/ch/{i:02d}/config/rtnsrc'] = [i-1]
            self.values[f'/ch/{i:02d}/preamp/rtntrim'] = [.5]
            self.values[f'/headamp/{i:02d}/gain'] = [.5]
            self.values[f'/headamp/{i:02d}/phantom'] = [0]
        self.tags = []

    def datagram_received(self, data, addr):
        path, args = parse(data)
        if args and (path.startswith('/headamp/') or path.endswith('/preamp/rtntrim')):
            self.writes.append((path, args[0]))
            self.tags.append(data[len(osc_string(path)):len(osc_string(path))+4])
            if path != self.reject: self.values[path] = args
            self.transport.sendto(data, addr)
        else: super().datagram_received(data, addr)


@pytest.fixture
async def preamp(config, fake_engine):
    peer = InputConsole()
    transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(lambda:peer, local_addr=('127.0.0.1',0))
    studio = Studio(replace(config,mixer_ip='127.0.0.1'),fake_engine)
    port = transport.get_extra_info('sockname')[1]
    studio.room = Room(studio,lambda host,expected:RoomTransport(host,expected,port))
    yield studio, peer
    await studio.room.close()
    transport.close()


def request(value, **action):
    return {'channel':value['channel'], 'identity':value['identity'], 'epoch':value['epoch'], 'expected':value, **action}


async def test_read_resolves_physical_source_and_never_writes(preamp):
    studio, peer = preamp
    peer.values['/ch/01/config/insrc'] = [3]
    peer.values['/headamp/04/gain'] = [(37.5+12)/72]
    peer.values['/headamp/04/phantom'] = [1]
    value = await studio.command('input-settings', {'channel':1})
    assert value['physical_input'] == 4 and value['gain_db'] == 37.5 and value['phantom'] is True
    assert not peer.writes


@pytest.mark.parametrize('db', [-12,-11.5,0,24,59.5,60])
async def test_gain_changes_only_resolved_preamp_and_confirms_readback(preamp,db):
    studio, peer = preamp
    peer.values['/ch/01/config/insrc'] = [3]
    before = dict(peer.values)
    value = await command(studio.room, {'channel':1})
    updated = await command(studio.room, request(value, action='gain', gain_db=db))
    assert updated['gain_db'] == db
    assert peer.writes == ([] if db == 24 else [('/headamp/04/gain',pytest.approx((db+12)/72))])
    assert all(v == peer.values[p] for p,v in before.items() if p != '/headamp/04/gain')
    assert all(t == b',f\0\0' for t in peer.tags)


async def test_phantom_requires_confirmation_and_uses_integer_osc(preamp):
    studio, peer = preamp
    value = await command(studio.room, {'channel':1})
    with pytest.raises(StudioError,match='Confirm'):
        await command(studio.room,request(value, action='phantom',phantom=True))
    assert not peer.writes
    enabled = await command(studio.room,request(value, action='phantom',phantom=True,confirmed=True))
    disabled = await command(studio.room,request(enabled, action='phantom',phantom=False,confirmed=True))
    assert disabled['phantom'] is False
    assert peer.writes == [('/headamp/01/phantom',1),('/headamp/01/phantom',0)]
    assert peer.tags == [b',i\0\0',b',i\0\0']


@pytest.mark.parametrize('mutation', ['gain','phantom','source','usb','identity','epoch'])
async def test_stale_settings_and_changed_connection_never_write(preamp,mutation):
    studio, peer = preamp
    value = await command(studio.room, {'channel':1})
    payload = request(value,action='gain',gain_db=30)
    if mutation == 'gain': peer.values['/headamp/01/gain'] = [.25]
    elif mutation == 'phantom': peer.values['/headamp/01/phantom'] = [1]
    elif mutation == 'source': peer.values['/ch/01/config/insrc'] = [1]
    elif mutation == 'usb': peer.values['/ch/01/preamp/rtnsw'] = [1]
    else: payload[mutation] = 'changed'
    with pytest.raises(StudioError): await command(studio.room,payload)
    assert not peer.writes


@pytest.mark.parametrize('db', [-12.5,60.5,0.1,True,None,'24',float('nan')])
async def test_invalid_gain_is_rejected_before_any_write(preamp,db):
    studio, peer = preamp
    value = await command(studio.room,{'channel':1})
    with pytest.raises(StudioError): await command(studio.room,request(value,action='gain',gain_db=db))
    assert not peer.writes


async def test_usb_and_line_sources_are_readable_but_cannot_edit_hardware(preamp):
    studio, peer = preamp
    for source,usb in [(16,0),(18,0)]:
        peer.values['/ch/01/config/insrc'] = [source]
        peer.values['/ch/01/preamp/rtnsw'] = [usb]
        value = await command(studio.room,{'channel':1})
        with pytest.raises(StudioError,match='analogue'):
            await command(studio.room,request(value,action='gain',gain_db=30))
    assert not peer.writes


@pytest.mark.parametrize('state',['routing','maintenance','backing-up'])
async def test_maintenance_blocks_hardware_operations(preamp,state):
    studio, peer = preamp
    studio.state = state
    with pytest.raises(StudioError): await command(studio.room,{'channel':1})
    assert await command(studio.room, {'action':'get-all'}) == {'available':False, 'channels':[]}
    assert not peer.writes


async def test_unconfirmed_readback_never_retries_or_restores_hardware(preamp):
    studio, peer = preamp
    value = await command(studio.room,{'channel':1})
    peer.reject = '/headamp/01/gain'
    with pytest.raises(StudioError,match='did not confirm'):
        await command(studio.room,request(value,action='gain',gain_db=30))
    await asyncio.sleep(.1)
    assert peer.writes == [('/headamp/01/gain',pytest.approx(42/72))]


@pytest.mark.parametrize('channel',[0,17,18,True,'1'])
async def test_invalid_channels_cannot_target_hardware(preamp,channel):
    studio, peer = preamp
    with pytest.raises(StudioError): await command(studio.room,{'channel':channel})
    assert not peer.writes


async def test_console_swap_and_routing_change_during_read_cannot_write(preamp,monkeypatch):
    studio, peer = preamp
    value = await command(studio.room,{'channel':1})
    peer.values['/xinfo'][1] = 'Another console'
    with pytest.raises(StudioError,match='identity'):
        await command(studio.room,request(value,action='phantom',phantom=True,confirmed=True))
    peer.values['/xinfo'][1] = value['identity']
    original = studio.room.client.read
    async def change_routing(paths):
        result = await original(paths)
        if '/headamp/01/gain' in paths:
            studio.room.suspend()
        return result
    monkeypatch.setattr(studio.room.client,'read',change_routing)
    with pytest.raises(StudioError,match='connection'):
        await command(studio.room,request(value,action='gain',gain_db=30))
    assert not peer.writes


@pytest.mark.parametrize('feature',['usb_audio','stereo_return'])
async def test_usb_transactions_block_preamp_controls(preamp,feature):
    studio, peer = preamp
    getattr(studio,feature).backup = {'active':True}
    with pytest.raises(StudioError): await command(studio.room,{'channel':1})
    assert await command(studio.room, {'action':'get-all'}) == {'available':False, 'channels':[]}
    assert not peer.writes


@pytest.mark.parametrize('path,values',[('/headamp/01/phantom',[0.0]),('/headamp/01/gain',[])])
async def test_malformed_hardware_readback_never_allows_a_write(preamp,path,values):
    studio, peer = preamp
    value = await command(studio.room,{'channel':1})
    peer.values[path] = values
    with pytest.raises(StudioError):
        await command(studio.room,request(value,action='phantom',phantom=True,confirmed=True))
    assert not peer.writes


async def test_all_input_settings_share_one_read_and_never_write(preamp):
    studio, peer = preamp
    peer.values['/ch/02/preamp/rtnsw'] = [1]
    peer.values['/ch/02/preamp/rtntrim'] = [(3.3+18)/36]
    result = await studio.command('input-settings', {'action':'get-all'})
    assert len(result['channels']) == 16
    assert [c['channel'] for c in result['channels']] == list(range(1,17))
    assert result['channels'][1]['usb'] is True
    assert result['channels'][1]['usb_return'] == 2
    assert result['channels'][1]['usb_trim_db'] == 3.3
    assert not peer.writes


@pytest.mark.parametrize('usb',[0,1])
@pytest.mark.parametrize('db',[-18,-17.9,0,3.3,18])
async def test_usb_trim_is_per_channel_and_independent_of_mic_gain(preamp,usb,db):
    studio, peer = preamp
    peer.values['/ch/01/preamp/rtnsw'] = [usb]
    peer.values['/ch/01/config/insrc'] = [3]
    original = dict(peer.values)
    value = await command(studio.room,{'channel':1})
    updated = await command(studio.room,request(value,action='usb-trim',usb_trim_db=db))
    assert updated['usb_trim_db'] == db
    assert updated['gain_db'] == value['gain_db']
    assert updated['usb'] == bool(usb)
    assert peer.writes == ([] if db == 0 else [('/ch/01/preamp/rtntrim',pytest.approx((db+18)/36))])
    assert all(v == peer.values[p] for p,v in original.items() if p != '/ch/01/preamp/rtntrim')


async def test_mic_gain_and_phantom_remain_independent_during_usb_playback(preamp):
    studio, peer = preamp
    peer.values['/ch/01/preamp/rtnsw'] = [1]
    value = await command(studio.room,{'channel':1})
    value = await command(studio.room,request(value,action='gain',gain_db=30))
    assert value['usb'] is True and value['usb_trim_db'] == 0
    value = await command(studio.room,request(value,action='phantom',phantom=True,confirmed=True))
    assert value['phantom'] is True and value['gain_db'] == 30
    assert [p for p,v in peer.writes] == ['/headamp/01/gain','/headamp/01/phantom']


@pytest.mark.parametrize('db',[-18.1,18.1,.01,True,None,'3.3',float('nan')])
async def test_invalid_usb_trim_never_writes(preamp,db):
    studio, peer = preamp
    value = await command(studio.room,{'channel':1})
    with pytest.raises(StudioError):
        await command(studio.room,request(value,action='usb-trim',usb_trim_db=db))
    assert not peer.writes


@pytest.mark.parametrize('field',['usb_return','usb_trim_db'])
async def test_stale_return_source_and_trim_are_refused(preamp,field):
    studio, peer = preamp
    value = await command(studio.room,{'channel':1})
    peer.values['/ch/01/config/rtnsrc' if field == 'usb_return' else '/ch/01/preamp/rtntrim'] = [1 if field == 'usb_return' else .6]
    with pytest.raises(StudioError,match='changed'):
        await command(studio.room,request(value,action='usb-trim',usb_trim_db=3.3))
    assert not peer.writes


async def test_aux_analog_source_keeps_its_independent_usb_trim(preamp):
    studio, peer = preamp
    peer.values['/ch/01/config/insrc'] = [16]
    value = await command(studio.room,{'channel':1})
    assert value['physical_input'] is None and value['analog_input'] == 17
    updated = await command(studio.room,request(value,action='usb-trim',usb_trim_db=3.3))
    assert updated['usb_trim_db'] == 3.3 and updated['phantom'] is None


async def test_lost_trim_readback_does_not_retry_or_restore(preamp):
    studio, peer = preamp
    value = await command(studio.room,{'channel':1})
    peer.reject = '/ch/01/preamp/rtntrim'
    with pytest.raises(StudioError,match='did not confirm'):
        await command(studio.room,request(value,action='usb-trim',usb_trim_db=3.3))
    assert len(peer.writes) == 1


async def test_snapshot_rejects_source_change_while_reading_gain(preamp,monkeypatch):
    studio, peer = preamp
    original = studio.room.factory
    # Mutation happens after the first selector scan, before the final scan.
    await command(studio.room,{'channel':1})
    read = studio.room.client.read
    async def changed(paths):
        result = await read(paths)
        if '/headamp/01/gain' in paths:
            peer.values['/ch/01/config/insrc'] = [3]
        return result
    monkeypatch.setattr(studio.room.client,'read',changed)
    with pytest.raises(StudioError,match='routing changed'):
        await command(studio.room,{'channel':1})
    assert not peer.writes
