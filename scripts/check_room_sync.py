"""Controlled silent Pi Soundcheck test, with durable restoration snapshots.

prepare / sample LABEL / external DEST DB / app DEST DB / exercise / finish
External writes use a separate OSC client; they are not claimed as X AIR UI actions.
"""
import asyncio
import copy
import json
import os
import pwd
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

sys.dont_write_bytecode = True
sys.path.insert(0, '/opt/xr18-studio/current')
from studio.config import Config
from studio.storage import Storage, track_filename, atomic_json
from studio.library import rf64_header
from studio.routing import RoutingClient, read_routing
from studio.room import level_paths, master_path
from studio.room_math import wire, same, effective
from studio.room_transport import RoomTransport

STATE = Path('/home/xradmin/room-sync-check.json')


def call(command, payload=None):
    req = Request('http://127.0.0.1:8080/api/' + command,
                  data=None if payload is None else json.dumps(payload).encode(),
                  headers={'Content-Type': 'application/json', 'X-Studio-Client': '1'})
    with urlopen(req, timeout=25) as response:
        return json.load(response)


def request(room, **action):
    return {'destination': room['destination'], 'identity': room['identity'],
            'epoch': room['epoch'], 'revision': room['revision'],
            'owner': 'soundcheck-sync-check', **action}


def persist(state):
    atomic_json(STATE, state)


def read_console(state):
    with RoutingClient(state['ip']) as client:
        info = client.read(['/xinfo'])['/xinfo']
        assert info[1] == state['identity'], 'Mixer identity changed'
        return client.read(list(state['levels']))


async def write_console(state, values):
    client = RoomTransport(state['ip'], state['identity'])
    await client.open()
    try:
        for path, value in values.items():
            assert path in state['levels']
            client.queue(path, value)
        await client.flush()
        # Verify from a different socket, independently of writer echoes.
        with RoutingClient(state['ip']) as check:
            actual = check.read(list(values))
        assert same([actual[p][0] for p in values], list(values.values()))
    finally:
        client.close()


def prepare():
    if STATE.exists():
        assert json.loads(STATE.read_text()).get('restored'), 'Finish the previous test first'
    initial = call('status')
    assert initial['state'] == 'idle' and not initial['soundcheck']['return_available']
    assert not initial.get('stereo_return_active')
    ip = initial['console']['ip']
    routing = read_routing(ip)
    paths = [p for d in ('main', '1', '2', '3', '4', '5', '6')
             for p in level_paths(d) + [master_path(d)]]
    with RoutingClient(ip) as client:
        levels = client.read(paths)
    state = {'status': 'prepared', 'started': time.time(), 'ip': ip,
             'identity': routing['device'], 'routing': routing['values'],
             'levels': levels, 'initial_loaded': initial['loaded'], 'rooms': {},
             'presets': {}, 'samples': [], 'restored': False,
             'session': 'Room sync verification ' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}
    persist(state)
    for dest in ('main', '1'):
        room = call('room', {'destination': dest, 'refresh': True})
        assert room['ready'], room.get('error')
        assert not any(10 in pair for pair in room['pairs']), 'Choose an unlinked test input'
        state['rooms'][dest] = copy.deepcopy(room['value'])
        persist(state)
        room = call('room', request(room, action='save-preset', name='Temporary sync-check baseline'))
        state['presets'][dest] = room['value']['presets'][-1]['id']
        persist(state)
    storage = Storage(Config.load('/etc/xr18-studio.toml'))
    attempt = storage.begin({'mode': 'new', 'session': state['session'], 'sample_rate': 48000,
                             'channels': [{'input': i, 'name': 'Silent check ' + str(i)} for i in range(1, 19)]})
    directory = storage.generation(state['session'], attempt['take'], attempt)
    frames = 48000 * 8
    for channel in attempt['channels']:
        with (directory / track_filename(channel)).open('xb') as f:
            f.write(rf64_header(frames * 3, 48000))
            f.write(bytes(frames * 3))
    storage.commit(attempt, frames)
    account = pwd.getpwnam('xr18-studio')
    for path in [storage.root / state['session'], *(storage.root / state['session']).rglob('*')]:
        os.chown(path, account.pw_uid, account.pw_gid)
    state['target'] = {'session': state['session'], 'take': attempt['take']}
    persist(state)
    call('load', state['target'])
    call('play', {**state['target'], 'mode': 'multitrack', 'loop': {'enabled': True, 'start': 1, 'end': 3}})
    state.update(status='playing', playback_started=time.time())
    persist(state)
    print(json.dumps({'status': state['status'], 'session': state['session'], 'test_input': 10}), flush=True)


def sample(state, label, dest='main', expected=None):
    start = time.monotonic()
    while True:
        status = call('status')
        assert status['state'] == 'playing' and status['playback_mode'] == 'multitrack'
        assert status['engine']['xruns'] == 0 and not any(status['engine']['meters'])
        room = call('room', {'destination': dest})
        actual = read_console(state)
        wanted = [wire(v, dest != 'main') for v in effective(room['value'])] if room.get('value') else []
        match = room['ready'] and same([actual[p][0] for p in level_paths(dest)], wanted)
        if expected is not None:
            match = match and same([actual[level_paths(dest)[9]][0]], [wire(expected, dest != 'main')])
        if match:
            item = {'label': label, 'destination': dest, 'seconds': status['engine']['seconds'],
                    'xruns': status['engine']['xruns'], 'ready': room['ready'],
                    'input10_db': room['actual_db'][9], 'master_db': room['master_db'],
                    'observed_sync_seconds': round(time.monotonic() - start, 3)}
            state['samples'].append(item)
            persist(state)
            print(json.dumps(item), flush=True)
            return room
        assert time.monotonic() - start < 8, 'Console/app did not resynchronise'
        time.sleep(.2)


def change(state, source, dest, db):
    if source == 'external':
        asyncio.run(write_console(state, {level_paths(dest)[9]: wire(db, dest != 'main')}))
    else:
        room = call('room', {'destination': dest})
        assert room['ready']
        call('room', request(room, action='level', kind='input', target=10, db=db, commit=True))
    sample(state, source + ' level change', dest, db)


def finish(state):
    # Restore levels while silent USB playback still owns the inputs.
    for dest, preset in state['presets'].items():
        room = call('room', {'destination': dest, 'refresh': True})
        preview = call('room', request(room, action='preview', id=preset))
        room = call('room', request(room, action='apply', token=preview['token']))
        room = call('room', request(room, action='delete-preset', id=preset))
        assert room['value'] == state['rooms'][dest], 'Room settings not restored'
    current = read_console(state)
    changed = {p: v[0] for p, v in state['levels'].items() if current[p] != v}
    if changed:
        asyncio.run(write_console(state, changed))
    assert read_console(state) == state['levels'], 'Levels not exactly restored'
    state['levels_restored'] = True
    status = call('status')
    state['playback_seconds'] = round(time.time() - state['playback_started'], 2)
    state['final_xruns'] = status['engine']['xruns']
    call('return-live', {})
    assert read_routing(state['ip'])['values'] == state['routing'], 'Routing not restored'
    state['routing_restored'] = True
    if state.get('target'):
        prepared = call('prepare-delete', {'session': state['session']})
        state['trash'] = call('delete', {'session': state['session'], 'token': prepared['token'], 'confirmed': True})
    if state['initial_loaded']:
        call('load', state['initial_loaded'])
    state.update(status='complete', restored=True)
    persist(state)
    print(json.dumps({k: state[k] for k in ('status', 'restored', 'levels_restored', 'routing_restored', 'playback_seconds', 'final_xruns')}), flush=True)


if __name__ == '__main__':
    action = sys.argv[1]
    if action == 'prepare':
        prepare()
    else:
        state = json.loads(STATE.read_text())
        if action == 'sample': sample(state, sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else 'main')
        elif action in ('external', 'app'): change(state, action, sys.argv[2], float(sys.argv[3]))
        elif action == 'exercise':
            for dest in ('main', '1'):
                for db in (-14, -18, -12):
                    change(state, 'app', dest, db)
                    change(state, 'external', dest, db - 1)
                    time.sleep(.25)
        elif action == 'finish': finish(state)
        else: raise ValueError('Unknown operation')
