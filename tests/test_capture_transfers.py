"""In-process downloads while the same controller records. No USB, network or real audio."""
import asyncio
import hashlib
import io
import json
import math
import struct
import tarfile
import threading
import time

import pytest
from aiohttp.test_utils import make_mocked_request

from studio.engine import Engine
from studio.room import Room, master_path
from studio.storage import StudioError, track_filename
from studio.wav import inspect_wav
from studio.web import STUDIO, create_app
from test_room_io import MemoryMixer
from test_service import PAYLOAD, record
from test_showtime import PATH, showtime_headers, song


ARCHIVE = '/api/archive/Band/take-0001'
TRACK = '/api/files/Band/take-0001/input1-voice.wav'
BURST = 64 * 1024
RATE = 1024 * 1024


async def fetch(app, path, headers=None, *, observe=None, method='GET'):
    """Use aiohttp's actual router, range parsing and response preparation with an in-memory sink."""
    request = make_mocked_request(method, path, app=app, headers=headers)
    route = await app.router.resolve(request)
    request.match_info.update(route)
    body = bytearray()

    async def write(data):
        if observe:
            await observe(data)
        body.extend(data)

    request.writer.write = write
    response = await route.handler(request)
    await response.prepare(request)
    return response, bytes(body)


@pytest.fixture
async def library(config, fake_engine, monkeypatch):
    # Exercise aiohttp's normal fallback when the transport can't use sendfile.
    async def unsupported(*args):
        raise NotImplementedError

    monkeypatch.setattr(asyncio.get_running_loop(), 'sendfile', unsupported)
    app = create_app(config, fake_engine)
    studio = app[STUDIO]
    fake_engine.frames = 96_000
    await record(studio)
    fake_engine.frames = 4800
    try:
        yield app
    finally:
        await studio.close()


async def practice(app, monkeypatch):
    studio = app[STUDIO]
    headers = await showtime_headers(studio)
    tune = song()
    cue = studio.storage.generation('Band', 'take-0001') / 'input1-voice.wav'
    monkeypatch.setattr(studio.songs, 'saved_song', lambda identifier: tune.copy())
    monkeypatch.setattr(studio.songs.speech, 'prepare', lambda phrases, rate: (
        {phrases[0]: {'path': cue, 'seconds': 2}}, []))
    manifest, _ = await fetch(app, PATH + 'pack/' + tune['id'] + '?practice_audio=opus-v1', headers)
    sha = hashlib.sha256(cue.read_bytes()).hexdigest()
    assert sha in json.loads(manifest.body)['assets']
    return PATH + 'asset/' + tune['id'] + '/' + sha + '?practice_audio=opus-v1', headers


def check_archive(data, directory):
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        manifest = json.load(archive.extractfile('take-0001/take.json'))
        assert json.load(archive.extractfile('take-0001/mix.json'))
        assert manifest['generation'] == directory.name
        assert manifest['channels'] == json.loads((directory.parent / 'take.json').read_text())['channels']
        for channel in manifest['channels']:
            filename = track_filename(channel)
            assert archive.extractfile('take-0001/' + filename).read() == (directory / filename).read_bytes()


async def test_shared_capture_budget_including_a_download_already_in_progress(library, monkeypatch):
    studio = library[STUDIO]
    asset, headers = await practice(library, monkeypatch)
    directory = studio.storage.generation('Band', 'take-0001')
    audio = (directory / 'input1-voice.wav').read_bytes()
    export = directory / 'room-exports' / ('a' * 32)
    export.mkdir(parents=True)
    (export / 'export.json').write_text(json.dumps({'generation': directory.name}))
    (export / 'main-lr.wav').write_bytes(audio)
    room = f'/api/room-exports/Band/take-0001/{directory.name}/{export.name}/main-lr.wav'
    waiting, resume = asyncio.Event(), asyncio.Event()
    writes = []

    async def observe(data):
        writes.append((time.monotonic(), len(data)))

    async def pause_first(data):
        if not waiting.is_set():
            waiting.set()
            await resume.wait()
        else:
            await observe(data)

    track = asyncio.create_task(fetch(library, TRACK + '?download=1', observe=pause_first))
    try:
        await asyncio.wait_for(waiting.wait(), 2)
        assert studio.storage.pins[directory] == 1
        await studio.command('arm', dict(PAYLOAD, session='Live'))
        await studio.command('start', {})
        start = time.monotonic()
        resume.set()
        original, pack, archive, exported = await asyncio.wait_for(asyncio.gather(
            track, fetch(library, asset, headers, observe=observe),
            fetch(library, ARCHIVE, observe=observe), fetch(library, room, observe=observe)), 8)
    finally:
        resume.set()
        await asyncio.gather(track, return_exceptions=True)

    assert original[0].headers['Content-Disposition'].startswith('attachment;')
    assert original[1] == pack[1] == exported[1] == audio
    check_archive(archive[1], directory)
    assert not studio.storage.pins
    total = sum(size for _, size in writes)
    elapsed = writes[-1][0] - start
    print(f'{total} contested bytes in {elapsed:.3f}s, largest write {max(size for _, size in writes)}')
    assert all(size <= BURST for _, size in writes)
    assert total <= elapsed * RATE + BURST
    # A transfer opened while idle must switch to paced reads too.
    assert total >= len(audio) * 5 - BURST


async def test_resume_head_and_aborted_transfers_keep_pin_accounting(library):
    studio = library[STUDIO]
    directory = studio.storage.generation('Band', 'take-0001')
    await studio.command('arm', dict(PAYLOAD, session='Live'))
    response, data = await fetch(library, TRACK, {'Range': 'bytes=321-67321'})
    assert response.status == 206 and data == (directory / 'input1-voice.wav').read_bytes()[321:67322]
    assert (await fetch(library, TRACK, {'Range': 'bytes=9999999-'}))[0].status == 416
    assert not (await fetch(library, TRACK, method='HEAD'))[1]
    assert not (await fetch(library, ARCHIVE, method='HEAD'))[1]
    unchanged, data = await fetch(library, TRACK, {'If-None-Match': response.headers['ETag']})
    assert unchanged.status == 304 and not data
    tail, data = await fetch(library, TRACK, {'Range': 'bytes=-333'})
    assert tail.status == 206 and data == (directory / 'input1-voice.wav').read_bytes()[-333:]

    async def disconnected(data):
        assert studio.storage.pins[directory] == 1
        raise ConnectionResetError

    for path in (TRACK, ARCHIVE):
        with pytest.raises(ConnectionResetError):
            await fetch(library, path, observe=disconnected)
        assert not studio.storage.pins


@pytest.mark.parametrize('path', (TRACK, ARCHIVE))
async def test_download_metadata_never_holds_the_transport_lock_during_capture(library, monkeypatch, path):
    studio = library[STUDIO]
    await studio.command('arm', dict(PAYLOAD, session='Live'))
    await studio.command('start', {})
    entered, release = asyncio.Event(), threading.Event()
    loop = asyncio.get_running_loop()
    original = studio.storage.manifest
    timed_out = []

    def slow(session, take):
        if session == 'Band' and not entered.is_set() and not timed_out:
            loop.call_soon_threadsafe(entered.set)
            if not release.wait(1):
                timed_out.append(True)
        return original(session, take)

    monkeypatch.setattr(studio.storage, 'manifest', slow)
    pending = asyncio.create_task(fetch(library, path))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        await asyncio.wait_for(studio.command('stop', {}), .8)
        assert not timed_out and not pending.done()
    finally:
        release.set()
        await pending
    assert not studio.storage.pins


async def test_stop_can_replace_a_generation_during_a_download_lookup(library, monkeypatch):
    studio = library[STUDIO]
    old = studio.storage.generation('Band', 'take-0001')
    await studio.command('arm', dict(PAYLOAD, mode='overwrite', take='take-0001'))
    await studio.command('start', {})
    entered, release = asyncio.Event(), threading.Event()
    loop = asyncio.get_running_loop()
    original = studio.storage.generation

    def delayed_generation(session, take, manifest=None):
        result = original(session, take, manifest)
        if result == old and not entered.is_set():
            loop.call_soon_threadsafe(entered.set)
            release.wait(3)
        return result

    monkeypatch.setattr(studio.storage, 'generation', delayed_generation)
    pending = asyncio.create_task(fetch(library, TRACK))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        await asyncio.wait_for(studio.command('stop', {}), 2)
    finally:
        release.set()
    response, audio = await pending
    new = original('Band', 'take-0001')
    assert new != old and not old.exists()
    assert response.status == 200 and audio == (new / 'input1-voice.wav').read_bytes()
    assert not studio.storage.pins


async def test_active_download_pins_a_superseded_generation_until_the_last_byte(library):
    studio = library[STUDIO]
    old = studio.storage.generation('Band', 'take-0001')
    original = (old / 'input1-voice.wav').read_bytes()
    entered, release = asyncio.Event(), asyncio.Event()

    async def paused(data):
        entered.set()
        await release.wait()

    track = asyncio.create_task(fetch(library, TRACK, observe=paused))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        await studio.command('arm', dict(PAYLOAD, mode='overwrite', take='take-0001'))
        await studio.command('start', {})
        await studio.command('stop', {})
        assert studio.storage.generation('Band', 'take-0001') != old
        assert studio.storage.pins[old] == 1 and old.exists()
    finally:
        release.set()
    response, body = await track
    assert response.status == 200 and body == original
    assert not studio.storage.pins and old in studio.storage.pending_cleanup
    # test_capture_protection verifies retirement on the next idle poll.


async def test_failed_archive_setup_does_not_leave_the_take_busy(library, monkeypatch):
    studio = library[STUDIO]

    def unreadable(*args):
        raise StudioError('unreadable mix')

    monkeypatch.setattr(studio, 'mix', unreadable)
    with pytest.raises(StudioError, match='unreadable mix'):
        await fetch(library, ARCHIVE)
    assert not studio.storage.pins


async def test_bounded_archive_workers_and_cancellation(library, monkeypatch):
    studio = library[STUDIO]
    await studio.command('arm', dict(PAYLOAD, session='Live'))
    started = []
    original = tarfile.open
    waiting = asyncio.Event()

    def counted(*args, **kwargs):
        started.append(threading.current_thread())
        return original(*args, **kwargs)

    async def stalled(data):
        waiting.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(tarfile, 'open', counted)
    clients = [asyncio.create_task(fetch(library, ARCHIVE, observe=stalled)) for _ in range(6)]
    try:
        await asyncio.wait_for(waiting.wait(), 2)
        await asyncio.sleep(.15)
        print(f'{len(started)} producers started with six stalled archive clients')
        assert 1 <= len(started) <= 2
    finally:
        for task in clients:
            task.cancel()
        await asyncio.gather(*clients, return_exceptions=True)
    assert not studio.storage.pins and not any(thread.is_alive() for thread in started)


async def test_cached_opus_stems_survive_paced_practice_download(library, monkeypatch):
    from studio.practice_opus import opus_frames
    from test_reference_stems import generation
    from test_song_reference_store import fixture

    studio = library[STUDIO]
    headers = await showtime_headers(studio)
    tune, _, _ = fixture(studio)
    studio.songs.reference.store.retain(tune)
    _, source = generation(studio, tune)
    tune['_reference_stems'] = {key: source[key] for key in ('generation', 'audio_sha256')}
    monkeypatch.setattr(studio.songs, 'saved_song', lambda identifier: tune.copy())
    monkeypatch.setattr(studio.songs.speech, 'prepare', lambda *args: ({}, []))
    response, _ = await fetch(library, PATH + 'pack/' + tune['id'] + '?practice_audio=opus-v1', headers)
    manifest = json.loads(response.body)
    assert manifest['version'] == 3
    pcm = manifest['reference']['pcm']
    assert pcm['encoding'] == 'opus-v1' and pcm['channels'] == 12
    chunk = pcm['chunks'][0]
    sha = chunk['asset']
    await studio.command('arm', dict(PAYLOAD, session='Live'))
    await studio.command('start', {})
    response, audio = await fetch(library, PATH + 'asset/' + tune['id'] + '/' + sha + '?practice_audio=opus-v1', headers)
    assert response.status == 200 and hashlib.sha256(audio).hexdigest() == sha
    pos = 24
    for size in struct.unpack_from('<6I', audio):
        assert opus_frames(audio[pos:pos + size]) == chunk['encoded_frames']
        pos += size
    assert pos == len(audio)
    print(f'Cached Opus Practice {len(audio)} bytes, six stereo streams, {chunk["encoded_frames"]} frames each')


@pytest.mark.parametrize('competing', [False, True], ids=['baseline', 'downloads'])
async def test_native_recording_room_and_stop(library, monkeypatch, native_process, competing):
    studio = library[STUDIO]
    asset, headers = await practice(library, monkeypatch)
    directory = studio.storage.generation('Band', 'take-0001')
    studio.engine = Engine(studio.config.socket)
    channels = [{'input': i, 'name': f'Input {i}'} for i in range(1, 19)]
    await studio.command('arm', {'mode': 'new', 'session': 'Live', 'channels': channels})
    await studio.command('start', {})
    deadline = time.monotonic() + 1.2
    studio.console.ip = '127.0.0.1'
    studio.room = Room(studio, MemoryMixer)
    await studio.room.command({'destination': 'main'})
    waiting, release = asyncio.Event(), asyncio.Event()

    async def stalled(data):
        waiting.set()
        await release.wait()

    track = None
    tar = audio = b''
    try:
        if competing:
            track = asyncio.create_task(fetch(library, TRACK, observe=stalled))
            await asyncio.wait_for(waiting.wait(), 2)
            archive = asyncio.create_task(fetch(library, ARCHIVE))
            cue = asyncio.create_task(fetch(library, asset, headers))
        await asyncio.sleep(.03)
        started = time.monotonic()
        studio.room.client.queue(master_path('6'), .2)
        sent = await asyncio.wait_for(studio.room.client.dispatched, 1)
        assert sent - started < .1
        if competing:
            (_, tar), (_, audio) = await asyncio.wait_for(asyncio.gather(archive, cue), 5)
            check_archive(tar, directory)
            assert audio == (directory / 'input1-voice.wav').read_bytes()
        await asyncio.sleep(max(0, deadline - time.monotonic()))
        stop = time.monotonic()
        await asyncio.wait_for(studio.command('stop', {}), 2)
        stopped = time.monotonic()
        if track:
            assert not track.done()
    finally:
        if track:
            release.set()
            await track

    status = await studio.engine.call('status')
    assert status['mode'] == 'idle' and not status['xruns'] and not status['error']
    take = studio.storage.manifest('Live', 'take-0001')
    assert take['frames'] > 0
    live = studio.storage.generation('Live', 'take-0001')
    print(f"18 tracks, {take['frames']} frames each, archive {len(tar)} bytes, Practice {len(audio)} bytes, "
          f"queue {status['capture_queue_high_water_blocks']}/{status['capture_queue_capacity_blocks']}, "
          f"Room {(sent-started)*1000:.1f}ms, Stop {(stopped-stop)*1000:.1f}ms")
    assert len(take['channels']) == 18
    for channel in take['channels']:
        path = live / track_filename(channel)
        info = inspect_wav(path)
        assert info == {'frames': take['frames'], 'channels': 1, 'bits': 24, 'sample_rate': 48000}
        raw = path.read_bytes()
        offset = raw.index(b'data') + 8  # Engine writes RF64, which wave.open does not support.
        payload = raw[offset:offset + 3*take['frames']]
        hz = 110 + (channel['input'] - 1) * 37
        for i in range(take['frames']):
            sample = int.from_bytes(payload[3*i:3*i+3], 'little', signed=True)
            expected = int(math.sin(math.tau * hz * i / 48000) * .15 * 2147483647) >> 8
            assert abs(sample - expected) <= 1
