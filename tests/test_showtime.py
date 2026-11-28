import asyncio
import json

from aiohttp.test_utils import TestClient, TestServer

from studio.storage import StudioError
from studio.web import STUDIO, create_app
from test_personal_mix import member
from test_songs import song


PATH = '/api/showtime/v1/'


async def test_studio_serves_its_home_and_paired_api_without_mobile_pages(config, fake_engine):
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        assert (await client.get('/')).status == 200
        assert (await client.get(PATH + 'state')).status == 401
        for path in ('/showtime', '/showtime?layout=phone', '/showtime?view=practice',
                     '/practice-worker.js', '/static/ui/practice-worker.js',
                     '/static/ui/embedded-showtime.html'):
            assert (await client.get(path)).status == 404, path


async def next_state(stream, predicate):
    async with asyncio.timeout(3):
        while line := await stream.content.readline():
            if line.startswith(b'data: '):
                state = json.loads(line[6:])
                if predicate(state):
                    return state
    raise AssertionError("Showtime stream ended early")


async def test_follow_late_join_exit_and_revocation(config, fake_engine):
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        studio = client.server.app[STUDIO]
        manager = studio.personal_mixes
        profile, paired = await member(manager)
        headers = {'Authorization': 'Bearer ' + paired['token'], 'X-Studio-Client': '1'}
        assert (await client.get(PATH + 'state')).status == 401
        assert (await client.get(PATH + 'presets', headers=headers)).status == 403
        stream = await client.get(PATH + 'events', headers=headers)
        idle = await next_state(stream, lambda value: value['run_id'] is None)
        assert not idle['controller']
        command = {**{k: idle[k] for k in ('revision', 'instance', 'run_id')}, 'action': 'play', 'id': 'first'}
        assert (await client.post(PATH + 'command', json=command, headers=headers)).status == 403

        value = song()
        fake_engine.mode = 'songs'
        studio.songs.session = {'run_id': 'active', 'song': value, 'warnings': [], 'capture': False}
        studio.state = 'songs'
        active = await next_state(stream, lambda state: state['run_id'] == 'active')
        stream.close()
        assert studio.state == 'songs'

        late = await client.get(PATH + 'events', headers=headers)
        joined = await next_state(late, lambda state: state['run_id'] == 'active')
        assert active['chart_revision'] == joined['chart_revision']
        response = await client.get(PATH + 'chart/active', headers=headers)
        assert (await response.json())['song']['title'] == value['title']
        assert (await client.get(PATH + 'chart/stale', headers=headers)).status == 409
        clock = await (await client.get(PATH + 'clock', headers=headers)).json()
        assert clock['instance'] == joined['instance'] and clock['received_ms'] <= clock['sent_ms']

        pair = manager.pairing(paired['token'])
        await manager.manage({'action': 'showtime-access', 'profile': profile['id'], 'pairing': pair['id'], 'allowed': True})
        await next_state(late, lambda state: state['controller'])
        await manager.manage({'action': 'revoke', 'profile': profile['id'], 'pairing': pair['id']})
        async with asyncio.timeout(3):
            while await late.content.readline():
                pass
        assert (await client.get(PATH + 'state', headers=headers)).status == 401
        assert studio.state == 'songs'


async def test_deduplicate_control_and_reject_old_run(config, fake_engine):
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        studio = client.server.app[STUDIO]
        manager = studio.personal_mixes
        profile, paired = await member(manager)
        pair = manager.pairing(paired['token'])
        await manager.manage({'action': 'showtime-access', 'profile': profile['id'], 'pairing': pair['id'], 'allowed': True})
        headers = {'Authorization': 'Bearer ' + paired['token'], 'X-Studio-Client': '1'}
        fake_engine.mode = 'songs'
        studio.songs.session = {'run_id': 'play', 'song': song(), 'warnings': [], 'capture': False, 'gains': {'click': .5}}
        studio.state = 'songs'
        initial = await (await client.get(PATH + 'state', headers=headers)).json()
        base = {k: initial[k] for k in ('instance', 'run_id', 'revision')}
        command = {**base, 'id': 'gain', 'action': 'gains', 'gains': {'click': .25}}
        first = await client.post(PATH + 'command', json=command, headers=headers)
        repeated = await client.post(PATH + 'command', json=command, headers=headers)
        assert first.status == repeated.status == 200
        assert await first.json() == await repeated.json()
        assert [action for action, _ in fake_engine.calls].count('song-gains') == 1
        stale = await client.post(PATH + 'command', json={**base, 'id': 'stop', 'action': 'stop'}, headers=headers)
        assert stale.status == 409
        assert studio.state == 'songs'


async def test_practice_pack_revision_and_asset_allowlist(config, fake_engine, monkeypatch, tmp_path):
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        studio = client.server.app[STUDIO]
        _, paired = await member(studio.personal_mixes)
        headers = {'Authorization': 'Bearer ' + paired['token']}
        tune = song()
        sounds = tmp_path / 'piper.wav'
        sounds.write_bytes(b'disposable cue')
        monkeypatch.setattr(studio.songs.speech, 'prepare', lambda phrases, _rate: (
            {phrases[0]: {'path': sounds, 'seconds': 1}}, [],
        ))
        def saved(identifier):
            if identifier != tune['id']:
                raise StudioError('Song was removed', 404)
            return tune.copy()
        monkeypatch.setattr(studio.songs, 'saved_song', saved)
        route = PATH + 'pack/' + tune['id']
        first = await (await client.get(route, headers=headers)).json()
        sha = next(iter(first['assets']))
        response = await client.get(PATH + 'asset/' + tune['id'] + '/' + sha, headers=headers)
        assert response.status == 200 and await response.read() == sounds.read_bytes()
        assert (await client.get(PATH + 'asset/' + tune['id'] + '/' + '0'*64, headers=headers)).status == 409
        tune['lyric_offset_ms'] = 200
        second = await (await client.get(route, headers=headers)).json()
        assert second['revision'] == first['revision']
        assert second['assets'] == first['assets']
        tune['title'] = 'Edited practice chart'
        third = await (await client.get(route, headers=headers)).json()
        assert third['revision'] != first['revision']
        assert third['assets'] == first['assets']


async def test_studio_paired_chart_and_practice_pack_share_archived_words(config, fake_engine, monkeypatch):
    from test_song_reference_store import fixture
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        studio = client.server.app[STUDIO]
        _, paired = await member(studio.personal_mixes)
        headers = {'Authorization': 'Bearer ' + paired['token']}
        tune, mapping, folder = fixture(studio)
        line = {'text': 'Wait', 'start_seconds': .2, 'line_number': 1}
        tune['arrangement']['sections'][0]['lyrics'] = [line]
        source = tune['audio_quality']['source_manifest']
        (folder/'reference-manifest.json').write_text(json.dumps(source))
        (folder.parent/'music-lyric-words.json').write_text(json.dumps({
            'audio_sha256': source['audio_sha256'], 'lines': [{**line, 'word_timings': [
                {'text': 'Wait', 'start_seconds': .2, 'end_seconds': .81}]}]}))
        studio.songs.reference.store.import_map(tune, mapping)
        monkeypatch.setattr(studio.songs, 'saved_song', lambda _: tune.copy())
        monkeypatch.setattr(studio.songs.speech, 'prepare', lambda *_: ({}, []))
        response = await client.post('/api/songs', json={'action': 'playback-arrangement', 'song': tune},
                                     headers={'X-Studio-Client': '1'})
        assert response.status == 200
        arrangement = await response.json()
        words = arrangement['sections'][0]['lyrics'][0]['word_timings']
        assert [(w['text'], w['start'], w['end']) for w in words] == [('Wait', 0, .25)]
        pack = await (await client.get(PATH + 'pack/' + tune['id'], headers=headers)).json()
        assert pack['song']['arrangement'] == arrangement
        fake_engine.mode = 'songs'
        studio.state = 'songs'
        studio.songs.session = {'run_id': 'active', 'song': tune, 'warnings': [], 'capture': False}
        live = await (await client.get(PATH + 'chart/active', headers=headers)).json()
        assert live['song']['arrangement'] == arrangement
        assert 'word_timings' not in line


async def test_catalog_reports_retained_audio_without_hashing_or_leaking_metadata(config, fake_engine, monkeypatch):
    from studio import reference_stems, song_reference_store
    from test_reference_stems import generation
    from test_song_reference_store import fixture

    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        studio = client.server.app[STUDIO]
        _, paired = await member(studio.personal_mixes)
        headers = {'Authorization': 'Bearer ' + paired['token']}
        assert (await client.get(PATH + 'catalog')).status == 401

        tune, _, _ = fixture(studio)
        store = studio.songs.reference.store
        store.retain(tune)
        root, manifest = generation(studio, tune)
        binding = {key: manifest[key] for key in ('audio_sha256', 'generation')}
        rows = [
            {**song(), 'id': 'no-source'},
            {**tune, 'id': 'missing', 'audio_quality': {'source_manifest': {
                'audio_sha256': '0' * 64, 'decoded_duration_seconds': 30,
            }}},
            {**tune, 'id': 'retained'},
            {**tune, 'id': 'complete', '_reference_stems': binding},
            {**tune, 'id': 'incompatible', '_reference_stems': {**binding, 'audio_sha256': '0' * 64}},
            {**tune, 'id': 'unknown', 'audio_quality': {'source_manifest': {'audio_sha256': 'invalid'}}},
            {**tune, 'id': 'unreadable', '_reference_stems': binding},
        ]
        doc = studio.songs.document
        doc.change(doc.read()['revision'], {'version': 1, 'songs': rows}, label='Test saved catalog')

        def unexpected_hash(_path):
            raise AssertionError('Catalog must not hash audio')

        monkeypatch.setattr(reference_stems, 'digest', unexpected_hash)
        monkeypatch.setattr(song_reference_store, 'digest', unexpected_hash)
        retained_source = store.retained_source

        def detect_source(value):
            if value['id'] == 'unreadable':
                raise PermissionError('fixture path')
            return retained_source(value)

        monkeypatch.setattr(store, 'retained_source', detect_source)

        async def catalog():
            response = await client.get(PATH + 'catalog', headers=headers)
            assert response.status == 200
            entries = (await response.json())['songs']
            assert all(set(entry) <= {'id', 'title', 'artist', 'bpm', 'meter', 'audio_availability'}
                       for entry in entries)
            return {entry['id']: entry.get('audio_availability') for entry in entries}

        assert await catalog() == {
            'no-source': 'none', 'missing': 'none', 'retained': 'reference',
            'complete': 'reference_and_stems', 'incompatible': 'reference',
            'unknown': None, 'unreadable': None,
        }
        # Stored metadata still names the same generation after a file disappears.
        (root / 'pcm-0000.pcm').unlink()
        assert (await catalog())['complete'] == 'reference'
