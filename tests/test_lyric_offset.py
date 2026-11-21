from dataclasses import replace
from unittest.mock import AsyncMock

import pytest

from studio.service import Studio
from studio.storage import StudioError
from test_songs import CaptureEngine, song


async def test_legacy_offset_round_trips_but_is_not_used_in_playback(config, monkeypatch):
    studio = Studio(replace(config, mixer_ip='127.0.0.1'), CaptureEngine())
    monkeypatch.setattr(studio, '_click_operation', AsyncMock())
    legacy = {**song(), 'lyric_offset_ms': -300}
    document = {'version': 1, 'songs': [legacy]}
    imported = await studio.songs.command({'action': 'import', 'document': document})
    assert imported['songs'] == [legacy]
    studio.songs.save({'songs': imported['songs'], 'revision': studio.songs.read()['revision']})
    assert studio.songs.read()['songs'] == [legacy]
    assert 'lyric_offset_ms' not in (await studio.songs.command({'action': 'read', 'view': 'catalog'}))['songs'][0]

    prepared = await studio.songs.prepare({'song': song(), 'options': {'voice': False}})
    run = await studio.songs.command({'action': 'start', 'token': prepared['token']})
    assert not run['draft']
    assert run['song']['arrangement'] == legacy['arrangement']
    assert 'lyric_offset_ms' not in run and 'lyric_offset_ms' not in studio.songs.brief()
    await studio.songs.command({'action': 'stop', 'run_id': run['run_id']})
    assert studio.songs.read()['songs'] == [legacy]


async def test_retired_offset_command_leaves_the_library_unchanged(config, fake_engine):
    studio = Studio(config, fake_engine)
    baseline = studio.songs.save({'songs': [song()], 'revision': studio.songs.read()['revision']})
    with pytest.raises(StudioError, match='lyric timing offsets have been retired') as retired:
        await studio.songs.command({'action': 'lyric-offset', 'song_id': song()['id'],
                                   'offset_ms': 100, 'expected_offset_ms': 0})
    assert retired.value.status == 410
    assert studio.songs.read() == baseline
