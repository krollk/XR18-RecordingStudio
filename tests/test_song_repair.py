import asyncio
import copy
import json
from unittest.mock import AsyncMock

from aiohttp.test_utils import TestClient, TestServer
import pytest

from studio import song_repair
from studio.ai_settings import SETTINGS
from studio.edits import EditConflict
from studio.storage import StudioError
from studio.web import STUDIO, create_app
from test_openai_settings import HEADERS, private_vault, save_payload
from test_timing_repair import manager


def operation(kind, section_id=None, value=None):
    return {'kind': kind, 'section_id': section_id, 'value': value}


def baseline(tmp_path):
    timing, fixture, document = manager(tmp_path)
    timing.songs.timing_repair = timing
    song = document.read()['value']['songs'][0]
    intro, verse = song['arrangement']['sections']
    intro['lyrics'] = [
        {'text': 'Repeat', 'start_seconds': 1, 'line_number': 1},
        {'text': 'Repeat', 'start_seconds': 5, 'line_number': 2},
        {'text': 'Someone sang this', 'start_seconds': None, 'line_number': 3},
    ]
    verse['lyrics'] = [{'text': 'Outro line', 'start_seconds': 6.5, 'line_number': 4}]
    document.change(document.read()['revision'], {'version': 1, 'songs': [song]})
    return song_repair.SongRepair(timing.songs), fixture['mapping'], document, song


async def proposal(service, document, song, monkeypatch, operations, section=None):
    monkeypatch.setattr(song_repair, 'research_plan', AsyncMock(return_value=('Requested repair', operations, [])))
    params = {'song_id': song['id'], 'section_id': section, 'revision': document.read()['revision'],
              'prompt': 'Preserve the structure and remap lyrics'}
    start = await service.command('repair-start', params, 'owner', 'test-key', lambda: None)
    await service.task[1]
    return params | {'id': start['id']}


async def test_song_remap_preserves_lyrics_structure_and_undo(tmp_path, monkeypatch):
    service, _, document, song = baseline(tmp_path)
    before = document.read()
    params = await proposal(service, document, song, monkeypatch, [operation('remap_lyrics')])
    view = await service.command('repair-status', params, 'owner', '', lambda: None)
    assert view['status'] == 'ready', view['message']
    assert len(view['changes']) == 1
    assert view['changes'][0]['before']['section'] == song['arrangement']['sections'][0]['name']
    assert view['changes'][0]['after']['section'] == song['arrangement']['sections'][1]['name']
    assert view['changes'][0]['after']['beat'] == 3
    assert '1 lyric line' in view['warnings'][0]
    assert document.read() == before
    with pytest.raises(StudioError, match='unavailable'):
        await service.command('repair-apply', params, 'other-browser', '', lambda: None)
    await service.command('repair-apply', params, 'owner', '', lambda: None)
    after = document.read()
    saved = after['value']['songs'][0]
    intro, verse = saved['arrangement']['sections']
    assert [line['line_number'] for line in intro['lyrics']] == [1, 3]
    assert [line['line_number'] for line in verse['lyrics']] == [2, 4]
    assert verse['lyrics'][0]['text'] == 'Repeat'
    assert verse['lyrics'][0]['repair_position'] == {'start': .5, 'end': None}
    for a, b in zip(song['arrangement']['sections'], saved['arrangement']['sections']):
        assert {key: value for key, value in a.items() if key != 'lyrics'} == {
            key: value for key, value in b.items() if key != 'lyrics'}
    assert saved['arrangement']['cues'] == song['arrangement']['cues']
    versions = service.songs.versions.command({'action': 'version-list', 'song_id': song['id']})
    assert [(entry['kind'], entry.get('reason')) for entry in versions['versions'][:2]] == [
        ('minor', 'Applied AI repair'), ('recovery', 'Before AI repair')]
    document.change(after['revision'], action='undo')
    assert document.read()['value'] == before['value']


async def test_section_scope_rejects_outside_operations_and_reports_unmapped_rows(tmp_path, monkeypatch):
    service, _, document, song = baseline(tmp_path)
    before = document.read()
    params = await proposal(service, document, song, monkeypatch, [
        operation('remap_lyrics'), operation('align_lyrics', 'verse'),
        operation('rename_section', 'verse', 'Remap lyrics'),
        operation('research_key', value='A major'), operation('remap_lyrics', 'intro'),
    ], section='intro')
    view = await service.command('repair-status', params, 'owner', '', lambda: None)
    assert view['status'] == 'ready'
    assert view['changes'] == []
    assert '2 lyric lines' in view['warnings'][0]
    with pytest.raises(StudioError, match='with changes'):
        await service.command('repair-apply', params, 'owner', '', lambda: None)
    assert document.read() == before


async def test_remap_rejects_stale_mapping_and_revision(tmp_path, monkeypatch):
    service, mapping, document, song = baseline(tmp_path)
    params = await proposal(service, document, song, monkeypatch, [operation('remap_lyrics')])
    before = document.read()
    mapping['anchors'][0]['seconds'] += .1
    with pytest.raises(StudioError, match='Reference alignment changed'):
        await service.command('repair-apply', params, 'owner', '', lambda: None)
    assert document.read() == before
    edited = copy.deepcopy(before['value'])
    edited['songs'][0]['title'] = 'Changed elsewhere'
    document.change(before['revision'], edited)
    with pytest.raises(EditConflict):
        await service.command('repair-apply', params, 'owner', '', lambda: None)
    assert document.read()['value'] == edited


async def test_audio_request_reuses_specialists_and_preserves_the_other_section(tmp_path, monkeypatch):
    service, _, document, song = baseline(tmp_path)
    store = service.songs.reference.store
    monkeypatch.setattr(store, 'retain', lambda _: tmp_path)
    monkeypatch.setattr(store, 'asset', lambda _: (tmp_path, {'decoded_duration_seconds': 8}))
    aligned = AsyncMock(return_value={1: {'accepted': True, 'start_seconds': 6, 'end_seconds': 6.5}})
    chords = AsyncMock(return_value={'events': [], 'unresolved': [{}], 'basis': 'Acoustic estimate'})
    monkeypatch.setattr(song_repair.timing_repair, 'research', aligned)
    monkeypatch.setattr(song_repair.timing_repair, 'research_chords', chords)
    params = await proposal(service, document, song, monkeypatch, [
        operation('align_lyrics', 'verse'), operation('research_chords', 'verse'),
    ], section='verse')
    view = await service.command('repair-status', params, 'owner', '', lambda: None)
    assert view['status'] == 'ready', view['message']
    assert 'ElevenLabs' in view['methods'][1]
    assert view['changes'][0]['after']['seconds'] == 6
    assert view['changes'][0]['before']['seconds'] == 6.5
    assert 'chord regions lacked clear evidence' in view['warnings'][0]
    assert aligned.await_args.args[1] == [{'text': 'Outro line', 'line_number': 1}]
    assert chords.await_args.args[3] == 'verse'
    await service.command('repair-apply', params, 'owner', '', lambda: None)
    saved = document.read()['value']['songs'][0]
    assert saved['arrangement']['sections'][0] == song['arrangement']['sections'][0]
    assert saved['arrangement']['sections'][1]['lyrics'][0]['start_seconds'] == 6


async def test_planner_uses_bounded_responses_and_keeps_lyrics_and_audio_private(tmp_path, monkeypatch):
    _, _, _, song = baseline(tmp_path)
    text = json.dumps({'findings': 'Review the key', 'operations': [operation('research_key', value='E minor')]})
    request = AsyncMock(return_value={'status': 'completed', 'output': [
        {'type': 'message', 'content': [{'type': 'output_text', 'text': text, 'annotations': [
            {'type': 'url_citation', 'url': 'https://example.com/score', 'title': 'Fixture score', 'start_index': 0, 'end_index': 10},
            {'type': 'url_citation', 'url': 'javascript:alert(1)', 'start_index': 0, 'end_index': 10},
        ]}]},
    ]})
    monkeypatch.setattr(song_repair, 'openai_request', request)
    _, changes, sources = await song_repair.research_plan('key', song, None, 'Find the original key')
    assert changes == [operation('research_key', value='E minor')]
    assert sources == [{'url': 'https://example.com/score', 'title': 'Fixture score'}]
    key, method, path, payload = request.await_args.args
    assert (key, method, path) == ('key', 'POST', '/responses')
    assert payload['store'] is False
    assert payload['text']['format']['strict'] is True
    assert 'Someone sang this' not in payload['input'] and 'audio_quality' not in payload['input']
    assert json.loads(payload['input'])['request'] == 'Find the original key'


async def test_real_api_requires_managed_lookup_and_keeps_proposals_browser_private(config, fake_engine, monkeypatch):
    app = create_app(config, fake_engine)
    settings = app[SETTINGS]
    timing = app[STUDIO].songs.timing_repair
    from test_timing_repair import example
    song, mapping, _ = example()
    monkeypatch.setattr(timing, 'context', lambda _: mapping)
    app[STUDIO].storage.root.mkdir(parents=True, exist_ok=True)
    doc = app[STUDIO].songs.document
    current = doc.change(doc.read()['revision'], {'version': 1, 'songs': [song]})
    waiting = asyncio.Event()

    async def plan(*_):
        await waiting.wait()

    monkeypatch.setattr(song_repair, 'research_plan', plan)
    async with TestClient(TestServer(app)) as client:
        payload = {'song_id': song['id'], 'revision': current['revision'], 'prompt': 'Fix timing'}
        assert (await client.post('/api/openai/repair-start', json=payload, headers=HEADERS)).status == 401
        assert (await client.post('/api/openai/save', json=save_payload(), headers=HEADERS)).status == 200
        response = await client.post('/api/openai/repair-start', json=payload, headers=HEADERS)
        assert response.status == 200, await response.text()
        job = await response.json()
        assert job['status'] == 'running' and 'candidate' not in job
        assert (await client.post('/api/openai/repair-apply', json=payload | {'id': job['id']}, headers=HEADERS)).status == 422
        from aiohttp import ClientSession
        async with ClientSession() as other:
            unseen = await other.post(client.make_url('/api/openai/repair-status'), json=payload, headers=HEADERS)
            assert unseen.status == 200 and await unseen.json() is None
            denied = await other.post(client.make_url('/api/openai/repair-apply'), json=payload | {'id': job['id']}, headers=HEADERS)
            assert denied.status == 404
        assert (await client.post('/api/openai/repair-cancel', json=payload | {'id': job['id']}, headers=HEADERS)).status == 200
        assert settings.repair.jobs == {}
        assert doc.read()['value']['songs'] == [song]
