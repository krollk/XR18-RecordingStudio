import asyncio
import hashlib
import json
import shutil
import wave

import pytest

from aiohttp.test_utils import TestClient, TestServer

from studio.storage import StudioError
from studio.web import SHOWTIME, STUDIO, create_app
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


async def showtime_headers(studio, controller=False):
    manager = studio.personal_mixes
    profile, paired = await member(manager)
    if controller:
        pair = manager.pairing(paired['token'])
        await manager.manage({'action': 'showtime-access', 'profile': profile['id'],
                              'pairing': pair['id'], 'allowed': True})
    return {'Authorization': 'Bearer ' + paired['token'], 'X-Studio-Client': '1'}


def save_catalog(studio, *songs):
    studio.storage.root.mkdir(parents=True, exist_ok=True)
    document = studio.songs.document
    document.change(document.read()['revision'], {'version': 1, 'songs': list(songs)}, label='Test saved catalog')


def showtime_command(state, action, identifier, **fields):
    return {**{key: state[key] for key in ('instance', 'revision', 'run_id')},
            'action': action, 'id': identifier, **fields}


async def test_catalog_chart_is_paired_and_exposes_safe_map_without_starting(config, fake_engine):
    from test_song_reference_store import fixture

    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        studio = client.server.app[STUDIO]
        viewer = await showtime_headers(studio)
        tune, mapping, _ = fixture(studio)
        tune['sources'] = [{'description': 'private original', 'url': 'https://example.test/private'}]
        tune['arrangement']['sections'][0]['_local_path'] = '/path/to/private/file'
        mapping['anchors'][0]['_private'] = 'hidden'
        studio.songs.reference.store.import_map(tune, mapping)
        simple = {**song(), 'id': 'simple', 'arrangement': None, 'audio_quality': {'source_manifest': []}}
        save_catalog(studio, tune, simple)

        route = PATH + 'catalog/' + tune['id'] + '/chart'
        assert (await client.get(route)).status == 401
        response = await client.get(route, headers=viewer)
        assert response.status == 200
        preview = await response.json()
        assert preview['song']['title'] == 'Example'
        assert preview['song']['arrangement']['sections'][0]['id'] == 'intro'
        assert preview['reference']['anchors'][0] == {
            'seconds': .2, 'section_id': 'intro', 'bar': 1, 'beat': 1,
        }
        assert preview['revision'] and preview['map_revision']
        serialized = json.dumps(preview)
        for private in ('audio_quality', 'audio_sha256', 'sources', '_local_path', '_private'):
            assert private not in serialized
        simple_chart = await (await client.get(PATH + 'catalog/simple/chart', headers=viewer)).json()
        assert simple_chart['song']['arrangement'] is None and simple_chart['map_revision'] is None
        assert 'reference' not in simple_chart
        assert (await client.get(PATH + 'catalog/missing/chart', headers=viewer)).status == 404
        assert studio.state == 'idle' and studio.songs.session is None
        assert all(action not in ('play', 'song-start') for action, _ in fake_engine.calls)


async def test_standby_is_silent_shared_and_can_start_only_once(config, fake_engine, monkeypatch):
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        studio = client.server.app[STUDIO]
        controller = await showtime_headers(studio, controller=True)
        other_controller = await showtime_headers(studio, controller=True)
        viewer = await showtime_headers(studio)
        tune = song()
        save_catalog(studio, tune)
        monkeypatch.setattr(studio.console, 'ip', '127.0.0.1')
        speech_calls = []
        def prepare_speech(*_):
            speech_calls.append('prepare')
            return {}, []
        monkeypatch.setattr(studio.songs.speech, 'prepare', prepare_speech)

        async def no_routing(_operation):
            pass

        monkeypatch.setattr(studio, '_click_operation', no_routing)
        engine_call = fake_engine.call

        async def keep_playback_running(action, **fields):
            if action == 'song-start':
                fake_engine.mode = 'songs'
            return await engine_call(action, **fields)

        monkeypatch.setattr(fake_engine, 'call', keep_playback_running)
        stream = await client.get(PATH + 'events', headers=viewer)
        idle = await next_state(stream, lambda state: state['available'])
        assert idle.get('ready', 'missing') is None
        prepare = showtime_command(idle, 'prepare', 'prepare', mode='band', song_id=tune['id'])
        assert (await client.post(PATH + 'command', json=prepare, headers=viewer)).status == 403
        response = await client.post(PATH + 'command', json=prepare, headers=controller)
        assert response.status == 200
        initial = (await response.json())['state']
        assert initial['available'] and initial['run_id'] is None
        ready = initial['ready']
        assert ready['count_in_bars'] == 4
        assert speech_calls == ['prepare']
        assert ready['mode'] == 'band' and ready['song_id'] == tune['id'] and ready['map_revision'] is None
        repeated_prepare = await client.post(PATH + 'command', json=prepare, headers=controller)
        assert (await repeated_prepare.json())['state'] == initial
        stale_prepare = await client.post(PATH + 'command', json={**prepare, 'id': 'stale'}, headers=other_controller)
        assert stale_prepare.status == 409
        assert (await next_state(stream, lambda state: state.get('ready') == ready))['run_id'] is None
        standby_chart = await (await client.get(PATH + 'chart/' + ready['id'], headers=viewer)).json()
        assert standby_chart['revision'] == ready['chart_revision']
        assert studio.state == 'idle' and studio.songs.session is None
        assert all(action not in ('play', 'song-start') for action, _ in fake_engine.calls)

        legacy = showtime_command(initial, 'play', 'legacy', mode='band', song_id=tune['id'])
        assert (await client.post(PATH + 'command', json=legacy, headers=controller)).status == 409
        wrong = showtime_command(initial, 'play', 'wrong', ready_id='other')
        assert (await client.post(PATH + 'command', json=wrong, headers=controller)).status == 409
        play = showtime_command(initial, 'play', 'start', ready_id=ready['id'])
        assert (await client.post(PATH + 'command', json=play, headers=viewer)).status == 403
        first, repeated = await asyncio.gather(
            client.post(PATH + 'command', json=play, headers=other_controller),
            client.post(PATH + 'command', json=play, headers=other_controller),
        )
        assert first.status == repeated.status == 200
        active = (await first.json())['state']
        assert (await repeated.json())['state'] == active
        assert active['song_id'] == tune['id']
        assert active['ready'] is None and active['run_id']
        assert speech_calls == ['prepare']
        assert (await next_state(stream, lambda state: state['run_id'] == active['run_id']))['ready'] is None
        assert active['chart_revision'] == standby_chart['revision']
        assert [action for action, _ in fake_engine.calls].count('song-start') == 1
        busy = showtime_command(active, 'prepare', 'busy', mode='band', song_id=tune['id'])
        assert (await client.post(PATH + 'command', json=busy, headers=controller)).status == 409
        assert (await client.get(PATH + 'chart/' + ready['id'], headers=viewer)).status == 409
        stream.close()


@pytest.mark.parametrize(('setting', 'bars'), [('off', 0), ('2', 2)])
@pytest.mark.skipif(shutil.which('ffmpeg') is None, reason='Reference playback needs ffmpeg')
async def test_reference_play_uses_the_prepared_chart_and_map(config, fake_engine, monkeypatch, setting, bars):
    from test_song_reference_store import fixture

    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        studio = client.server.app[STUDIO]
        controller = await showtime_headers(studio, controller=True)
        tune, mapping, job = fixture(studio)
        audio = job / 'reference.webm'
        with wave.open(str(audio), 'wb') as stream:
            stream.setparams((2, 2, 48000, 0, 'NONE', 'not compressed'))
            stream.writeframes(b'\0' * (3 * 48000 * 4))
        source_hash = hashlib.sha256(audio.read_bytes()).hexdigest()
        tune['audio_quality']['source_manifest']['audio_sha256'] = source_hash
        mapping['audio_sha256'] = source_hash
        mapping['anchors'][0]['_private'] = 'source-only'
        studio.songs.reference.store.import_map(tune, mapping)
        save_catalog(studio, tune)
        client.server.app[SHOWTIME].save_settings('reference', {'count_in': setting})
        monkeypatch.setattr(studio.console, 'ip', '127.0.0.1')
        monkeypatch.setattr(studio.songs.speech, 'prepare', lambda *_: ({}, []))

        async def no_routing(_operation):
            pass

        monkeypatch.setattr(studio, '_click_operation', no_routing)
        engine_call = fake_engine.call

        async def reference_engine(action, **fields):
            response = await engine_call(action, **fields)
            if action == 'play' and fields.get('reference'):
                response.update(reference_playback=True, reference_live=True)
            return response

        monkeypatch.setattr(fake_engine, 'call', reference_engine)
        renders = []
        render = studio.songs.reference.store.prepare_live
        def counted_render(*args, **kwargs):
            renders.append(1)
            return render(*args, **kwargs)
        monkeypatch.setattr(studio.songs.reference.store, 'prepare_live', counted_render)
        idle = await (await client.get(PATH + 'state', headers=controller)).json()
        prepare = showtime_command(idle, 'prepare', 'prepare', mode='reference', song_id=tune['id'])
        prepared = await client.post(PATH + 'command', json=prepare, headers=controller)
        assert prepared.status == 200
        standby = (await prepared.json())['state']
        ready = standby['ready']
        assert ready['count_in_bars'] == bars
        assert renders == [1]
        assert ready['mode'] == 'reference' and ready['map_revision']
        assert all(action not in ('play', 'song-start') for action, _ in fake_engine.calls)
        missing_ack = showtime_command(standby, 'play', 'needs-ack', ready_id=ready['id'])
        assert (await client.post(PATH + 'command', json=missing_ack, headers=controller)).status == 422

        def unexpected_digest(path):
            raise AssertionError('Queued Play must not hash audio')
        from studio import reference_stems, song_reference_store
        monkeypatch.setattr(reference_stems, 'digest', unexpected_digest)
        monkeypatch.setattr(song_reference_store, 'digest', unexpected_digest)
        play = showtime_command(standby, 'play', 'start', ready_id=ready['id'], accept_unverified=True)
        response = await client.post(PATH + 'command', json=play, headers=controller)
        assert response.status == 200
        active = (await response.json())['state']
        assert renders == [1]
        assert active['song_id'] == tune['id']
        assert active['count_in_bars'] == bars
        if bars:
            assert active['cursor']['count_in']['bars'] == bars
        else:
            assert active['cursor']['count_in'] is None
        assert active['mode'] == 'reference' and active['ready'] is None
        assert active['chart_revision'] == ready['chart_revision']
        assert active['map_revision'] == ready['map_revision']
        assert [action for action, _ in fake_engine.calls].count('play') == 1


@pytest.mark.parametrize(('edit', 'mode'), [('chart', 'reference'), ('reference', 'reference'),
                                          ('map', 'reference'), ('decoded', 'reference'), ('reference', 'band')])
@pytest.mark.skipif(shutil.which('ffmpeg') is None, reason='Reference playback needs ffmpeg')
async def test_stale_prepared_inputs_are_rejected_and_can_be_cleared(config, fake_engine, monkeypatch, edit, mode):
    from test_song_reference_store import fixture

    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        studio = client.server.app[STUDIO]
        controller = await showtime_headers(studio, controller=True)
        another = await showtime_headers(studio, controller=True)
        tune, mapping, job = fixture(studio)
        with wave.open(str(job / 'reference.webm'), 'wb') as audio:
            audio.setparams((2, 2, 48000, 0, 'NONE', 'not compressed'))
            audio.writeframes(bytes(3 * 48000 * 4))
        source_hash = hashlib.sha256((job / 'reference.webm').read_bytes()).hexdigest()
        tune['audio_quality']['source_manifest']['audio_sha256'] = mapping['audio_sha256'] = source_hash
        monkeypatch.setattr(studio.console, 'ip', '127.0.0.1')
        monkeypatch.setattr(studio.songs.speech, 'prepare', lambda *_: ({}, []))
        store = studio.songs.reference.store
        store.import_map(tune, mapping)
        save_catalog(studio, tune)

        idle = await (await client.get(PATH + 'state', headers=controller)).json()
        prepare = showtime_command(idle, 'prepare', 'set', mode=mode, song_id=tune['id'])
        response = await client.post(PATH + 'command', json=prepare, headers=controller)
        assert response.status == 200
        standby = (await response.json())['state']
        ready = standby['ready']
        route = PATH + 'chart/' + ready['id']
        expected = await (await client.get(route, headers=controller)).json()
        if edit == 'chart':
            save_catalog(studio, {**tune, 'title': 'Edited after prepare'})
        elif edit == 'decoded':
            (store.asset(tune)[0] / 'live-reference-48000.wav').write_bytes(b'changed decode')
        elif edit == 'reference':
            (store.asset(tune)[0] / 'reference.webm').write_bytes(b'changed source')
        else:
            mapping['anchors'][1]['seconds'] = 1.01
            store.import_map(tune, mapping)
        assert await (await client.get(route, headers=controller)).json() == expected

        play = showtime_command(standby, 'play', 'try', ready_id=ready['id'], accept_unverified=True)
        assert (await client.post(PATH + 'command', json=play, headers=controller)).status == 409
        stale_clear = showtime_command(standby, 'clear_ready', 'stale', ready_id='other')
        assert (await client.post(PATH + 'command', json=stale_clear, headers=another)).status == 409
        clear = showtime_command(standby, 'clear_ready', 'clear', ready_id=ready['id'])
        response = await client.post(PATH + 'command', json=clear, headers=another)
        assert response.status == 200 and (await response.json())['state']['ready'] is None
        assert all(action not in ('play', 'song-start') for action, _ in fake_engine.calls)


async def test_external_transport_clears_standby_even_when_it_ends_between_updates(config, fake_engine, monkeypatch):
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        studio = client.server.app[STUDIO]
        controller = await showtime_headers(studio, controller=True)
        tune = song()
        save_catalog(studio, tune)
        monkeypatch.setattr(studio.console, 'ip', '127.0.0.1')
        monkeypatch.setattr(studio.songs.speech, 'prepare', lambda *_: ({}, []))
        idle = await (await client.get(PATH + 'state', headers=controller)).json()
        prepare = showtime_command(idle, 'prepare', 'set', mode='band', song_id=tune['id'])
        response = await client.post(PATH + 'command', json=prepare, headers=controller)
        assert response.status == 200
        standby = (await response.json())['state']
        studio.state = 'playing'
        studio.state = 'idle'
        current = await (await client.get(PATH + 'state', headers=controller)).json()
        assert current['ready'] is None and current['revision'] != standby['revision']
        assert (await client.get(PATH + 'chart/' + standby['ready']['id'], headers=controller)).status == 409


async def test_band_queue_preserves_other_prepared_editor_starts(config, fake_engine, monkeypatch):
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        studio = client.server.app[STUDIO]
        controller = await showtime_headers(studio, controller=True)
        tune = song()
        save_catalog(studio, tune)
        monkeypatch.setattr(studio.console, 'ip', '127.0.0.1')
        monkeypatch.setattr(studio.songs.speech, 'prepare', lambda *_: ({}, []))
        editor_tokens = []
        for _ in range(8):
            result = await studio.songs.command({'action': 'prepare', 'song': tune})
            editor_tokens.append(result['token'])
        idle = await (await client.get(PATH + 'state', headers=controller)).json()
        request = showtime_command(idle, 'prepare', 'queue', mode='band', song_id=tune['id'])
        assert (await client.post(PATH + 'command', json=request, headers=controller)).status == 200
        assert list(studio.songs.prepared) == editor_tokens


async def test_saved_edit_during_queue_does_not_publish_obsolete_chart(config, fake_engine, monkeypatch):
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        studio = client.server.app[STUDIO]
        controller = await showtime_headers(studio, controller=True)
        tune = song()
        save_catalog(studio, tune)
        monkeypatch.setattr(studio.console, 'ip', '127.0.0.1')

        def edit_during_prepare(*_):
            save_catalog(studio, {**tune, 'title': 'Revised chart'})
            return {}, []

        monkeypatch.setattr(studio.songs.speech, 'prepare', edit_during_prepare)
        idle = await (await client.get(PATH + 'state', headers=controller)).json()
        request = showtime_command(idle, 'prepare', 'queue-edit', mode='band', song_id=tune['id'])
        assert (await client.post(PATH + 'command', json=request, headers=controller)).status == 409
        current = await (await client.get(PATH + 'state', headers=controller)).json()
        assert current['ready'] is None and current['revision'] == idle['revision']
        assert not studio.songs.prepared
        assert all(action not in ('play', 'song-start') for action, _ in fake_engine.calls)


async def test_revocation_while_connecting_output_prevents_queued_audio(config, fake_engine, monkeypatch):
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        studio = client.server.app[STUDIO]
        controller = await showtime_headers(studio, controller=True)
        token = controller['Authorization'].split()[1]
        pairing = studio.personal_mixes.pairing(token)
        tune = song()
        save_catalog(studio, tune)
        monkeypatch.setattr(studio.console, 'ip', '127.0.0.1')
        monkeypatch.setattr(studio.songs.speech, 'prepare', lambda *_: ({}, []))
        async def revoke_while_routing(_operation):
            await studio.personal_mixes.manage({'action': 'showtime-access', 'profile': pairing['profile'],
                'pairing': pairing['id'], 'allowed': False})
        monkeypatch.setattr(studio, '_click_operation', revoke_while_routing)
        idle = await (await client.get(PATH + 'state', headers=controller)).json()
        request = showtime_command(idle, 'prepare', 'revocation-queue', mode='band', song_id=tune['id'])
        queued = (await (await client.post(PATH + 'command', json=request, headers=controller)).json())['state']
        play = showtime_command(queued, 'play', 'revocation-play', ready_id=queued['ready']['id'])
        assert (await client.post(PATH + 'command', json=play, headers=controller)).status == 403
        assert all(action not in ('play', 'song-start') for action, _ in fake_engine.calls)
        assert studio.state == 'idle' and studio.songs.session is None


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


async def test_catalog_reuses_only_current_format_specific_pack_revisions(config, fake_engine, monkeypatch):
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        studio = client.server.app[STUDIO]
        _, paired = await member(studio.personal_mixes)
        headers = {'Authorization': 'Bearer ' + paired['token']}
        tune = song()
        document = studio.songs.document
        document.path.parent.mkdir(exist_ok=True, parents=True)

        def save():
            document.change(document.read()['revision'], {'version': 1, 'songs': [tune]}, label='Edit fixture')
        save()
        monkeypatch.setattr(studio.songs.speech, 'prepare', lambda *_: ({}, []))
        async def revision(query):
            response = await client.get(PATH + 'catalog' + query, headers=headers)
            assert response.status == 200
            return (await response.json())['songs'][0].get('pack_revision')

        query = '?practice_audio=opus-v1'
        assert await revision(query) is None
        response = await client.get(PATH + 'pack/' + tune['id'] + query, headers=headers)
        assert response.status == 200
        pack = await response.json()
        # Catalogue receipts outlive the larger manifest/asset cache.
        client.server.app[SHOWTIME].packs.clear()
        assert await revision(query) == pack['revision']
        assert await revision('') is None
        tune['arrangement']['sections'][0]['bars'] += 1
        save()
        assert await revision(query) is None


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
        controller = await showtime_headers(studio, controller=True)
        monkeypatch.setattr(studio.console, 'ip', '127.0.0.1')
        idle = await (await client.get(PATH + 'state', headers=controller)).json()
        request = showtime_command(idle, 'prepare', 'queue-words', mode='band', song_id=tune['id'])
        queued = await (await client.post(PATH + 'command', json=request, headers=controller)).json()
        chart_path = PATH + 'chart/' + queued['state']['ready']['id']
        queued_chart = await (await client.get(chart_path, headers=headers)).json()
        assert queued['state']['ready']['map_revision'] is None and queued_chart['map_revision'] is None
        assert queued_chart['song']['arrangement']['sections'][0]['lyrics'][0]['word_timings'] == words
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
