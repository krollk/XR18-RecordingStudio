import copy
from pathlib import Path

import pytest

from studio import song_storage_backup
from studio.edits import digest
from studio.service import Studio
from studio.song_storage import SongStorage, keep_chain
from studio.song_versions import SongVersions
from studio.storage import StudioError, atomic_json, read_json
from test_song_reference_store import fixture
from test_song_versions import command, restore
from test_songs import song


def seed(config, fake_engine):
    studio = Studio(config, fake_engine)
    songs = studio.songs
    saved, mapping, _ = fixture(studio)
    songs.reference.store.retain(saved)
    songs.reference.store.import_map(saved, mapping)
    other = {**song(), 'id': 'no-major', 'title': 'Unreviewed'}
    studio.storage.root.mkdir(exist_ok=True)
    initial = songs.document.read()
    songs.document.change(initial['revision'], {'version': 1, 'songs': [saved, other]})
    current = songs.document.read()
    index = songs.versions.begin(current)
    shared = {'beat_map': read_json(songs.reference.store.map_path(saved))}
    old = songs.versions.stage(index, saved, 'major', reference={'alignment': {'retired': True}})
    supporting = songs.versions.stage(index, saved, 'minor', reference=shared)
    major = songs.versions.stage(index, saved, 'major', reference=shared)
    latest = songs.versions.stage(index, saved, 'minor', reference={})
    other_version = songs.versions.stage(index, other, 'minor', reference={})
    current['value']['songs'][0]['title'] = 'Current edits'
    current = songs.versions.commit(current, index=index)
    redo = copy.deepcopy(current['value'])
    redo['songs'][0]['title'] = 'Redo edits'
    current = songs.document.change(current['revision'], redo)
    songs.document.change(current['revision'], action='undo')
    return studio, saved, other, old, supporting, major, latest, other_version


def test_retains_major_current_undo_and_timing_with_verified_copy(config, fake_engine, tmp_path):
    studio, saved, other, old, supporting, major, latest, other_version = seed(config, fake_engine)
    songs = studio.songs
    original = songs.document.state()
    timing = list(songs.versions.recent_reference_maps(songs.document.read(), saved['id'], include_sidecars=True))
    mirror = songs.document.path.read_bytes()
    maintenance = SongStorage(studio.storage, checkpoint=lambda: None)
    review = maintenance.report()
    assert songs.document.state() == original
    reviewed = {row['id']: row for row in review['songs']}
    assert reviewed[saved['id']]['latest_major'] == major
    assert reviewed[saved['id']]['differs_from_major'] is True
    assert reviewed[other['id']]['latest_major'] is None
    candidates = {row['path'] for row in review['reclaim']}
    assert songs.versions._entry(saved['id'], old).relative_to(studio.storage.root).as_posix() in candidates
    assert songs.versions._blob(digest({'retired': True})).relative_to(studio.storage.root).as_posix() in candidates
    shared_blob = read_json(songs.versions._entry(saved['id'], major))['reference']['beat_map']
    assert songs.versions._blob(shared_blob).relative_to(studio.storage.root).as_posix() not in candidates

    backup = tmp_path / 'verified'
    maintenance.prepare(review, backup)
    assert (backup / 'files' / 'recordings' / '.songs.json').read_bytes() == mirror
    assert 'restored_at' in read_json(backup / 'snapshot.json')
    maintenance.apply(review, backup)

    reopened = Studio(config, fake_engine).songs
    state = reopened.document.state()
    assert {k: v for k, v in state.items() if k != 'song_versions'} == {
        k: v for k, v in original.items() if k != 'song_versions'}
    assert reopened.document.path.read_bytes() == mirror
    assert [e['id'] for e in reopened.versions._history(state['song_versions'], saved['id'])] == [
        latest, major, supporting]
    assert next(reopened.versions._history(state['song_versions'], other['id']))['id'] == other_version
    assert list(reopened.versions.recent_reference_maps(reopened.document.read(), saved['id'], include_sidecars=True)) == timing
    assert command(reopened, 'preview', saved, version_id=major)['audio'] == 'retained'
    assert restore(reopened, saved, major)['songs'][0]['title'] == saved['title']


def test_stale_plan_and_interrupted_apply_recover_original_bytes(config, fake_engine, tmp_path, monkeypatch):
    studio, saved, _, old, *_ = seed(config, fake_engine)
    maintenance = SongStorage(studio.storage, checkpoint=lambda: None)
    review = maintenance.report()
    backup = tmp_path / 'verified'
    maintenance.prepare(review, backup)
    source = studio.songs.versions._entry(saved['id'], old)
    original = source.read_bytes()
    with source.open('ab') as stream:
        stream.write(b' ')
    with pytest.raises(StudioError, match='changed'):
        maintenance.apply(review, backup)
    source.write_bytes(original)

    review = maintenance.report()
    backup = tmp_path / 'verified-new'
    maintenance.prepare(review, backup)
    journal = studio.songs.document.journal.read_bytes()
    remove = Path.unlink
    calls = 0

    def interrupt(path, *args, **kwargs):
        nonlocal calls
        if path.is_relative_to(studio.songs.versions.root) and path.suffix == '.json':
            calls += 1
            if calls == 2:
                raise OSError('interrupted removal')
        return remove(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', interrupt)
    with pytest.raises(OSError, match='interrupted'):
        maintenance.apply(review, backup)
    assert calls >= 2
    assert studio.songs.document.journal.read_bytes() == journal
    assert source.read_bytes() == original
    assert not (backup / 'transaction.json').exists()


def test_refuses_corrupt_shared_blob_before_proposing_cleanup(config, fake_engine):
    studio, saved, _, _, _, major, *_ = seed(config, fake_engine)
    entry = read_json(studio.songs.versions._entry(saved['id'], major))
    atomic_json(studio.songs.versions._blob(entry['reference']['beat_map']), {})
    with pytest.raises(StudioError, match='fingerprint'):
        SongStorage(studio.storage).report()


def test_out_of_window_major_never_becomes_a_new_recovery_input():
    limit = SongVersions.TIMING_LOOKBACK
    major = ('major', {'reference': {'beat_map': 'major-map'}})
    prefix = [(str(i), {'reference': {}}) for i in range(limit)]
    obsolete = ('old', {'reference': {'beat_map': 'outside-window'}})
    assert keep_chain([*prefix, obsolete, major], major) == [*prefix, major]
    assert keep_chain([*prefix[:2], major, *prefix[2:], obsolete], major) == [*prefix[:2], major]


def test_recovery_after_process_stops_mid_publish(config, fake_engine, tmp_path, monkeypatch):
    studio, saved, _, old, *_ = seed(config, fake_engine)
    maintenance = SongStorage(studio.storage, checkpoint=lambda: None)
    review = maintenance.report()
    backup = tmp_path / 'verified'
    maintenance.prepare(review, backup)
    source = studio.songs.versions._entry(saved['id'], old)
    original = source.read_bytes()
    unlink = Path.unlink

    def stop_after_removal(path, *args, **kwargs):
        unlink(path, *args, **kwargs)
        if path == source:
            raise SystemExit('simulated termination')

    with monkeypatch.context() as patch:
        patch.setattr(Path, 'unlink', stop_after_removal)
        with pytest.raises(SystemExit, match='simulated termination'):
            maintenance.apply(review, backup)
    assert not source.exists()
    assert read_json(backup / 'transaction.json')['phase'] == 'in-progress'
    fresh = maintenance.report()
    with pytest.raises(StudioError, match='interrupted'):
        maintenance.prepare(fresh, tmp_path / 'second-backup')
    maintenance.rollback(review, backup)
    assert source.read_bytes() == original
    assert not (backup / 'transaction.json').exists()


def test_report_flags_a_recording_whose_bytes_no_longer_match(config, fake_engine):
    studio, saved, *_ = seed(config, fake_engine)
    reference = studio.songs.reference.store.asset(saved)[0] / 'reference.webm'
    reference.write_bytes(b'x' * reference.stat().st_size)
    result = SongStorage(studio.storage).report()
    row = next(row for row in result['songs'] if row['id'] == saved['id'])
    assert 'reference recording' in row['current_missing']
    assert 'reference recording' in row['major_missing']


def test_first_backup_syncs_directory_entry_at_mount_root(config, fake_engine, tmp_path, monkeypatch):
    studio, *_ = seed(config, fake_engine)
    maintenance = SongStorage(studio.storage, checkpoint=lambda: None)
    synced = []
    monkeypatch.setattr(song_storage_backup, 'sync_dir', synced.append)
    maintenance.prepare(maintenance.report(), tmp_path / 'song-archive' / 'verified')
    assert tmp_path in synced
