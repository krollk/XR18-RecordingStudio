import copy
import json

import pytest

from studio.edits import EditConflict
from studio.service import Studio
from studio.songs import check_record
from studio.storage import StudioError
from test_songs import song


async def test_offset_merges_only_one_field_persists_and_leaves_audio_snapshot_unchanged(config, fake_engine):
    studio = Studio(config, fake_engine)
    original = song()
    saved = studio.songs.save({'songs': [original], 'revision': studio.songs.read()['revision']})
    prepared = await studio.songs.prepare({'song': original, 'options': {'voice': False}})
    snapshot = copy.deepcopy(studio.songs.prepared[prepared['token']])
    studio.songs.session = {'run_id': 'test-run', 'song': copy.deepcopy(original), 'capture': False, 'warnings': []}
    studio.state = 'songs'
    # A different browser edited an unrelated field after our offset controls opened.
    changed = copy.deepcopy(original); changed['title'] = 'Edited elsewhere'
    studio.songs.save({'songs': [changed], 'revision': saved['revision']})
    calls = copy.deepcopy(fake_engine.calls)
    result = await studio.songs.command({'action': 'lyric-offset', 'song_id': original['id'], 'offset_ms': -300, 'expected_offset_ms': 0})
    assert result['songs'] == [{**changed, 'lyric_offset_ms': -300}]
    assert studio.songs.session['song'] == original
    assert studio.songs.brief()['lyric_offset_ms'] == -300
    assert studio.songs.prepared[prepared['token']] == snapshot
    assert fake_engine.calls == calls and studio.state == 'songs'
    restarted = Studio(config, fake_engine)
    assert restarted.songs.read()['songs'] == result['songs']
    imported = await restarted.songs.command({'action': 'import', 'document': json.loads(json.dumps({'version': 1, 'songs': result['songs']}))})
    assert imported['songs'] == result['songs']
    files, _ = studio.backups.inventory()
    assert '.songs.json' in files and '..songs.history.json' in files
    undone = studio.songs.save({'action': 'undo', 'revision': result['revision']})
    assert studio.songs.brief()['lyric_offset_ms'] == 0
    redone = studio.songs.save({'action': 'redo', 'revision': undone['revision']})
    assert redone['songs'] == result['songs'] and studio.songs.brief()['lyric_offset_ms'] == -300
    with pytest.raises(EditConflict):
        await studio.songs.command({'action': 'lyric-offset', 'song_id': original['id'], 'offset_ms': 100, 'expected_offset_ms': 0})
    assert studio.songs.read()['songs'] == result['songs']


@pytest.mark.parametrize('offset', [True, None, '100', 1.5, -10001, 10001])
def test_invalid_offset_rejected_without_data_loss(config, fake_engine, offset):
    studio = Studio(config, fake_engine)
    saved = studio.songs.save({'songs': [song()], 'revision': studio.songs.read()['revision']})
    with pytest.raises(StudioError, match='Lyric offset'):
        check_record({**song(), 'lyric_offset_ms': offset})
    with pytest.raises(StudioError, match='Lyric offset'):
        studio.songs.save_lyric_offset({'song_id': song()['id'], 'offset_ms': offset, 'expected_offset_ms': 0})
    assert studio.songs.read()['songs'] == saved['songs']


def test_legacy_zero_reset_bounds_and_missing_song(config, fake_engine):
    studio = Studio(config, fake_engine)
    studio.songs.save({'songs': [song()], 'revision': studio.songs.read()['revision']})
    assert 'lyric_offset_ms' not in studio.songs.read()['songs'][0]
    previous = 0
    for offset in (-10000, 10000, 0):
        result = studio.songs.save_lyric_offset({'song_id': song()['id'], 'offset_ms': offset, 'expected_offset_ms': previous})
        assert result['songs'][0]['lyric_offset_ms'] == offset
        previous = offset
    with pytest.raises(StudioError, match='Save this song'):
        studio.songs.save_lyric_offset({'song_id': 'missing', 'offset_ms': 0, 'expected_offset_ms': 0})


async def test_start_uses_latest_saved_offset_without_changing_prepared_song(config, monkeypatch):
    from dataclasses import replace
    from unittest.mock import AsyncMock
    from test_songs import CaptureEngine
    studio = Studio(replace(config, mixer_ip='127.0.0.1'), CaptureEngine())
    monkeypatch.setattr(studio, '_click_operation', AsyncMock())
    original = song()
    studio.songs.save({'songs': [original], 'revision': studio.songs.read()['revision']})
    ready = await studio.songs.prepare({'song': original, 'options': {'voice': False}})
    studio.songs.save_lyric_offset({'song_id': original['id'], 'offset_ms': 500, 'expected_offset_ms': 0})
    run = await studio.songs.command({'action': 'start', 'token': ready['token']})
    assert run['lyric_offset_ms'] == 500
    assert run['song'] == original and studio.songs.brief()['lyric_offset_ms'] == 500
    await studio.songs.command({'action': 'stop', 'run_id': run['run_id']})
