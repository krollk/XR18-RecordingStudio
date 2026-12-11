import asyncio
import copy
import json
import time

import pytest

from studio.edits import Document, EditConflict
from studio.service import Studio
from studio.storage import StudioError, atomic_json
from test_songs import song
from test_song_reference_store import fixture


def test_document_cache_detects_external_replacement_and_isolates_values(tmp_path, monkeypatch):
    doc = Document(tmp_path/'data.json', {'items': []})
    first = doc.read()
    saved = doc.change(first['revision'], {'items': ['saved']})
    import studio.edits as edits
    original = edits.read_json
    reads = []
    monkeypatch.setattr(edits, 'read_json', lambda path: (reads.append(path), original(path))[1])
    doc.read()['value']['items'].append('not saved')
    assert doc.read()['value'] == {'items': ['saved']}
    assert not reads
    atomic_json(doc.path, {'items': ['other']})
    external = doc.read()
    assert external['value'] == {'items': ['other']} and reads
    with pytest.raises(EditConflict):
        doc.change(saved['revision'], {'items': []})
    undone = doc.change(external['revision'], action='undo')
    assert undone['value'] == {'items': ['saved']}
    assert doc.change(undone['revision'], action='redo')['value'] == {'items': ['other']}


def test_failed_mirror_write_recovers_committed_journal(tmp_path, monkeypatch):
    import studio.edits as edits
    doc = Document(tmp_path/'data.json', {'value': 0})
    old = doc.read()
    original = edits.atomic_json
    def write(path, value, **kwargs):
        if path == doc.path:
            raise OSError('interrupted mirror')
        original(path, value, **kwargs)
    monkeypatch.setattr(edits, 'atomic_json', write)
    with pytest.raises(OSError):
        doc.change(old['revision'], {'value': 1})
    assert doc.read()['value'] == {'value': 1}


async def test_catalog_cannot_overwrite_full_song_and_reads_do_not_block(config, fake_engine, monkeypatch):
    songs = Studio(config, fake_engine).songs
    original = song()
    original['source_map'] = {'evidence': 'x'*10000}
    saved = songs.save({'revision': songs.read()['revision'], 'songs': [original]})
    catalog = await songs.command({'action':'read', 'view':'catalog'})
    assert '_catalog' in catalog['songs'][0] and 'source_map' not in catalog['songs'][0]
    with pytest.raises(StudioError, match='full song'):
        songs.save({'revision': saved['revision'], 'songs': catalog['songs']})
    assert songs.read()['songs'][0]['source_map'] == original['source_map']
    updated = copy.deepcopy(original)
    updated['title'] = 'Changed externally'
    atomic_json(songs.document.path, {'version':1, 'songs':[updated]})
    assert songs.catalog()['songs'][0]['title'] == 'Changed externally'
    read = songs.read
    started = asyncio.Event()
    loop = asyncio.get_running_loop()
    def slow():
        loop.call_soon_threadsafe(started.set)
        time.sleep(.1)
        return read()
    monkeypatch.setattr(songs, 'read', slow)
    task = asyncio.create_task(songs.command({'action':'read'}))
    await started.wait()
    await asyncio.sleep(.01)
    assert not task.done()
    await task


async def test_single_song_read_and_catalog_timing_follow_the_saved_revision(config, fake_engine):
    from studio.timing_timeline import acceptance_snapshot

    songs = Studio(config, fake_engine).songs
    original = song()
    original['unplaced_lyrics'] = [{'text': 'Awaiting a section'}]
    section = original['arrangement']['sections'][0]
    line = {'text':'A reviewed line', 'repair_position':{'start':None, 'end':None}}
    section['lyrics'] = [line]
    section['timing_acceptance'] = {'lyrics':{'basis':'test', 'job_id':'fixture',
                                             'snapshot':acceptance_snapshot(original, section, 'lyrics')}}
    chord = {'chord':'D', 'bar':1, 'beat':1, 'timing_basis':'estimated', 'source_url':'https://example.com'}
    original['arrangement']['sections'][1]['chords'] = [chord]
    original['source_map'] = {'evidence':'source detail', 'sections':[
        {'name':s['name'], 'bar_count':s['bars'], 'chords':copy.deepcopy(s.get('chords', []))}
        for s in original['arrangement']['sections']]}
    original['audio_quality'] = {'chord_measurements':[
        {'index':0, 'status':'needs_review', 'detail':'measurement detail'}, {'index':1, 'status':'verified'}]}
    other = {**copy.deepcopy(original), 'id':'other', 'title':'Other song'}
    songs.save({'revision':songs.read()['revision'], 'songs':[original, other]})
    catalog = await songs.command({'action':'read', 'view':'catalog'})
    summary = catalog['songs'][0]
    intro, verse, *_ = summary['arrangement']['sections']
    assert intro['_timing_accepted'] == ['lyrics']
    assert intro['lyrics'] == [line]
    assert summary['_has_unassigned_lyrics'] and 'unplaced_lyrics' not in summary
    assert 'timing_acceptance' not in intro
    chord_fields = {key: value for key, value in chord.items() if key != 'source_url'}
    assert verse['chords'] == [chord_fields]
    assert summary['source_map']['sections'][1]['chords'] == [chord_fields]
    assert 'evidence' not in summary['source_map']
    assert summary['audio_quality'] == {'chord_measurements':[{'index':0, 'status':'needs_review'}]}

    request = {'action':'read-song', 'song_id':original['id'], 'catalog_revision':catalog['revision']}
    detail = await songs.command(request)
    assert detail == {'song':songs.read()['songs'][0], 'revision':catalog['revision']}

    # An external edit invalidates acceptance and brings back a coherent catalog.
    line['repair_position']['start'] = 1
    original['unplaced_lyrics'] = [{'text': '  '}, {'text': None}]
    atomic_json(songs.document.path, {'version':1, 'songs':[original, other]})
    changed = await songs.command(request)
    assert changed['revision'] != catalog['revision']
    assert changed['catalog']['revision'] == changed['revision']
    assert '_timing_accepted' not in changed['catalog']['songs'][0]['arrangement']['sections'][0]
    assert '_has_unassigned_lyrics' not in changed['catalog']['songs'][0]
    assert changed['catalog']['songs'][1]['_has_unassigned_lyrics']
    assert changed['song']['arrangement']['sections'][0]['lyrics'][0]['repair_position']['start'] == 1
    with pytest.raises(StudioError, match='no longer in the library'):
        await songs.command({**request, 'song_id':'absent'})


async def test_reference_conditional_read_invalidates_on_alignment(config, fake_engine):
    studio = Studio(config, fake_engine)
    value, mapping, _ = fixture(studio)
    transport = studio.songs.reference
    transport.store.import_map(value, mapping)
    payload = {'action':'reference-status', 'song':value}
    first = await transport.command(payload)
    unchanged = await transport.command({**payload, 'if_revision':first['status_revision']})
    assert unchanged['unchanged']
    from studio import reference_alignment as alignment
    alignment.save(transport.store, value, mapping, {'offset_seconds':.2, 'bpm':value['bpm']}, None)
    changed = await transport.command({**payload, 'if_revision':first['status_revision']})
    assert not changed.get('unchanged') and changed['alignment']['offset_seconds'] == .2
    summary = await transport.command({**payload, 'action':'reference-summary'})
    assert not summary['anchors'] and 'section_bases' not in summary['verification']


async def test_display_storage_is_shared_but_authoritative_checks_stay_fresh(config, fake_engine, monkeypatch):
    studio = Studio(config, fake_engine)
    calls = []
    monkeypatch.setattr(studio.storage, 'check', lambda: (calls.append(True), 123)[1])
    await studio._refresh_display_storage()
    for _ in range(5):
        assert studio.snapshot(display=True)['free_bytes'] == 123
    assert len(calls) == 1
    studio.snapshot()
    assert len(calls) == 2


async def test_compact_status_refreshes_appliance_and_reconnects(config, fake_engine):
    from aiohttp.test_utils import TestClient, TestServer
    from studio.web import create_app, STUDIO
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        studio = client.server.app[STUDIO]
        socket = await client.ws_connect('/ws?compact_status=1')
        assert 'appliance' in await socket.receive_json()
        second = await socket.receive_json()
        assert second['status_partial'] and 'appliance' not in second
        studio.appliance.state = {'current': 'new-release'}
        assert (await socket.receive_json())['appliance']['current'] == 'new-release'
        await socket.close()
        socket = await client.ws_connect('/ws?compact_status=1')
        assert 'appliance' in await socket.receive_json()
        await socket.close()


async def test_reference_batch_reads_saved_records_not_catalog_shapes(config, fake_engine):
    studio = Studio(config, fake_engine)
    value, mapping, _ = fixture(studio)
    studio.songs.reference.store.import_map(value, mapping)
    studio.songs.save({'revision':studio.songs.read()['revision'], 'songs':[value]})
    result = await studio.songs.command({'action':'reference-summaries', 'song_ids':[value['id'], 'missing']})
    assert result['summaries'][value['id']]['asset'] == 'retained'
    assert not result['summaries'][value['id']]['anchors']
    assert 'error' in result['summaries']['missing']
