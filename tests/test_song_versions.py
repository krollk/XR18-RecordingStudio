import copy
import json

import pytest

from studio import reference_alignment as alignment, reference_verification as verification
from studio.edits import EditConflict, digest
from studio.song_book_review import unplaced_rows
from studio.service import Studio
from studio.storage import StudioError, atomic_json, read_json
from studio.timing_health import _timing_inputs, health, signature
from studio.timing_timeline import acceptance_snapshot, lane_accepted, model
from test_song_reference_store import fixture
from test_timing_timeline import ready


def command(songs, action, song, **kwargs):
    return songs.versions.command({'action': 'version-' + action, 'song_id': song['id'], **kwargs})


def restore(songs, song, key, **kwargs):
    preview = command(songs, 'preview', song, version_id=key)
    return command(songs, 'restore', song, version_id=key, revision=preview['revision'], basis=preview['basis'], **kwargs)


def review_song(songs):
    song, _, _ = fixture(songs.studio)
    songs.reference.store.retain(song)
    section = song['arrangement']['sections'][0]
    section['lyrics'] = [{'text': 'Repeated line', 'line_number': 41 + i, 'start_bar': i + 1, 'start_beat': 1,
                         'word_timings': [{'text': 'Repeated', 'start': i, 'end': i + .2}]} for i in range(6)]
    section['lyrics'].insert(2, {'text': 'Repeated line', 'line_number': 23, 'repair_position': {'start': None, 'end': None}})
    section['chords'] = [{'chord': 'D', 'timing_basis': 'estimated'},
                         {'chord': 'D', 'timing_basis': 'estimated', 'bar': 1, 'beat': 1,
                          'timing_review': {'status': 'unresolved', 'reasons': ['Check chord by ear']}}]
    section['timing_acceptance'] = {lane: {'snapshot': acceptance_snapshot(song, section, lane)} for lane in ('lyrics', 'chords')}
    song['unplaced_lyrics'] = [{'text': 'Repeated line', 'line_number': 47}]
    current = songs.save({'songs': [song], 'revision': songs.read()['revision']})
    return current['songs'][0], current['revision']


def test_full_review_respects_pickups_timestamps_and_explicitly_unplaced_repairs():
    song = {'bpm': 120, 'meter': '4/4', 'first_downbeat_seconds': 0,
            'unplaced_lyrics': [{'text': 'Pickup', 'line_number': 47}],
            'arrangement': {'sections': [{'id': 'intro', 'bars': 2}, {
                'id': 'verse', 'bars': 2,
                'lyrics': [{'text': 'Pickup', 'repair_position': {'start': -.5, 'end': None}},
                          {'text': 'Pickup', 'start_seconds': 5, 'repair_position': {'start': None, 'end': None}},
                          {'text': ' '}],
                'chords': [{'chord': 'D', 'start_seconds': 4.5, 'timing_review': {'status': 'unresolved'}},
                           {'chord': 'D', 'bar': 3, 'beat': 1}, {'chord': 'D', 'repair_position': {'start': 0, 'end': .5}}]
            }]}}
    assert list(unplaced_rows(song)) == [(None, 'lyrics', 0), ('verse', 'lyrics', 1), ('verse', 'chords', 1)]


@pytest.mark.parametrize('in_section', [False, True])
def test_duplicate_removes_only_the_selected_unplaced_occurrence(config, fake_engine, in_section):
    songs = Studio(config, fake_engine).songs
    song, revision = review_song(songs)
    section = song['arrangement']['sections'][0]
    rows = section['lyrics']
    request = dict(revision=revision, section_id=section['id'] if in_section else None,
                   index=2 if in_section else 0, lyric=rows[2] if in_section else song['unplaced_lyrics'][0])
    for invalid in [dict(section_id=section['id'], index=0, lyric=rows[0]), dict(lyric={'text': 'stale'})]:
        with pytest.raises(StudioError):
            command(songs, 'lyric-duplicate', song, **(request | invalid))
    saved = command(songs, 'lyric-duplicate', song, **request)['songs'][0]
    actual = saved['arrangement']['sections'][0]
    assert actual['lyrics'] == (rows[:2] + rows[3:] if in_section else rows)
    assert saved.get('unplaced_lyrics') == (song['unplaced_lyrics'] if in_section else None)
    assert actual['chords'] == section['chords']
    assert lane_accepted(saved, actual, 'lyrics')
    with pytest.raises(EditConflict):
        command(songs, 'lyric-duplicate', song, **request)
    recovery = command(songs, 'list', song)['versions'][0]
    assert recovery['kind'] == 'recovery'
    restored = restore(songs, song, recovery['id'])['songs'][0]
    assert restored['arrangement'] == song['arrangement'] and restored['unplaced_lyrics'] == song['unplaced_lyrics']


def test_reviewed_major_atomically_cleans_chart_and_preserves_recoverable_versions(config, fake_engine, monkeypatch):
    songs = Studio(config, fake_engine).songs
    song, revision = review_song(songs)
    with pytest.raises(StudioError, match='checked or unchecked'):
        command(songs, 'major', song, revision=revision, full_audio_review='false')
    original = command(songs, 'major', song, revision=revision)
    assert songs.read()['songs'][0] == song
    assert not command(songs, 'list', song)['versions'][0].get('full_audio_review')
    keys = [[None, 'lyrics', 0], ['intro', 'lyrics', 2], ['intro', 'chords', 0]]
    with pytest.raises(StudioError, match='unplaced entries changed'):
        command(songs, 'major', song, revision=revision, full_audio_review=True, expected_unplaced=keys[:-1])
    request = dict(revision=revision, full_audio_review=True, expected_unplaced=keys)
    def fail_journal(path, value, **kwargs):
        if path == songs.document.journal:
            raise OSError('failed reviewed major')
        atomic_json(path, value, **kwargs)
    with monkeypatch.context() as m:
        m.setattr('studio.edits.atomic_json', fail_journal)
        with pytest.raises(StudioError, match='journal write'):
            command(songs, 'major', song, **request)
        assert songs.read()['songs'][0] == song
        assert command(songs, 'list', song)['versions'][0]['id'] == original['id']
    reviewed = command(songs, 'major', song, **request)
    actual = reviewed['library']['songs'][0]
    section = actual['arrangement']['sections'][0]
    prior = song['arrangement']['sections'][0]
    assert 'unplaced_lyrics' not in actual
    assert section['lyrics'] == prior['lyrics'][:2] + prior['lyrics'][3:]
    assert section['chords'] == prior['chords'][1:]
    assert all(lane_accepted(actual, section, lane) for lane in ('lyrics', 'chords'))
    with pytest.raises(EditConflict):
        command(songs, 'major', song, **request)
    history = command(songs, 'list', song)['versions']
    assert history[0]['id'] == reviewed['id'] and history[0]['full_audio_review']
    assert history[0]['removed'] == {'lyrics': 2, 'chords': 1}
    assert history[1]['kind'] == 'recovery' and history[2]['id'] == original['id']
    clean = command(songs, 'major', song, revision=reviewed['library']['revision'], full_audio_review=True, expected_unplaced=[])
    assert clean['library']['songs'][0] == actual
    preview = command(songs, 'preview', song, version_id=clean['id'])
    assert preview['full_audio_review'] and preview['removed'] == {'lyrics': 0, 'chords': 0}
    restored = restore(songs, song, history[1]['id'])['songs'][0]
    assert restored['arrangement'] == song['arrangement'] and restored['unplaced_lyrics'] == song['unplaced_lyrics']


@pytest.mark.parametrize('lanes', [('chords',), ('lyrics',), ('chords', 'lyrics')])
async def test_lane_acceptance_publishes_one_minor_with_the_right_lanes(tmp_path, lanes):
    repair, job, doc = ready(tmp_path)
    section_id = 'verse'
    timeline = model(job, section_id)
    await repair.command({'action': 'timing-repair-timeline-apply', 'section_id': section_id,
                          'id': job['id'], 'revision': job['revision'], **{k: timeline[k] for k in lanes}})
    index = doc.version_index()
    minors = [e for e in repair.songs.versions._history(index, job['song']['id']) if e['kind'] == 'minor']
    assert len(minors) == 1
    assert minors[0]['lanes'] == list(lanes) and minors[0]['section'] == timeline['name']
    assert minors[0]['song'] == doc.read()['value']['songs'][0]
    for lane in lanes:
        assert lane_accepted(minors[0]['song'], minors[0]['song']['arrangement']['sections'][1], lane)


def test_167_166_167_recovery_restores_approved_positions_and_keeps_newer_work(config, fake_engine):
    studio = Studio(config, fake_engine)
    songs = studio.songs
    song, mapping, _ = fixture(studio)
    song['bpm'] = 167
    section = song['arrangement']['sections'][0]
    section['chords'] = [{'chord': 'D', 'bar': 1, 'beat': 1, 'timing_basis': 'transcription',
                          'repair_position': {'start': 0., 'end': 1.}}]
    section['lyrics'] = [{'text': 'A test line', 'repair_position': {'start': .25, 'end': .5}}]
    section['timing_acceptance'] = {k: {'snapshot': acceptance_snapshot(song, section, k)} for k in ('chords', 'lyrics')}
    values = {'version': 1, 'songs': [song]}
    # Write two old-reader snapshots, and preserve the exact legacy journal.
    studio.storage.root.mkdir()
    legacy = songs.document.change(songs.document.read()['revision'], values)
    source_id = legacy['history'][-1]['id']
    preserved = songs.versions.preserved
    preserved.mkdir()
    atomic_json(preserved / ('c'*64 + '.json'), read_json(songs.document.journal))
    store = songs.reference.store
    store.import_map(song, mapping)
    alignment.save(store, song, mapping, {'bpm': 167, 'offset_seconds': .25}, None)
    checked = verification.status(store, song, mapping)
    verification.check(store, song, mapping, section['id'], True, checked['basis'])

    def set_bpm(bpm, title):
        current = songs.read()
        current['songs'][0].update(bpm=bpm, title=title)
        return songs.save(current)['songs'][0]

    set_bpm(166, song['title'])
    newer = set_bpm(167, 'Newer work')
    new_section = newer['arrangement']['sections'][0]
    assert all(new_section[k][0]['repair_position']['start'] is None for k in ('chords', 'lyrics'))
    history = command(songs, 'list', song)['versions']
    recovery = next(v for v in history if v['kind'] == 'recovery' and v['bpm'] == 167)
    legacy = next(v for v in history if v.get('source') == source_id)
    assert recovery['bpm'] == legacy['bpm'] == 167
    preview = command(songs, 'preview', song, version_id=legacy['id'])
    assert set(preview['reference']) == {'beat_map', 'alignment', 'listening_checks'}
    result = restore(songs, song, recovery['id'])
    restored = result['songs'][0]
    actual = restored['arrangement']['sections'][0]
    for lane in ('chords', 'lyrics'):
        assert lane_accepted(restored, actual, lane)
        assert actual[lane][0]['repair_position'] == section[lane][0]['repair_position']
    assert alignment.load(store, restored, mapping)[0]['offset_seconds'] == .25
    assert verification.status(store, restored, mapping)['sections'] == [section['id']]
    latest = command(songs, 'list', song)['versions']
    assert latest[0]['kind'] == 'restore' and latest[1]['title'] == 'Newer work' and latest[1]['kind'] == 'recovery'
    restarted = Studio(config, fake_engine).songs
    assert restarted.read()['songs'][0] == restored
    assert command(restarted, 'list', song)['versions'] == latest
    restore(restarted, song, latest[1]['id'])
    assert restarted.read()['songs'][0]['title'] == 'Newer work'


def test_archived_reference_restore_is_private_and_covered_by_backup(config, fake_engine):
    studio = Studio(config, fake_engine)
    songs = studio.songs
    song, mapping, _ = fixture(studio)
    sibling = {**copy.deepcopy(song), 'id': 'sibling', 'title': 'Same recording'}
    current = songs.save({'songs': [song, sibling], 'revision': songs.read()['revision']})
    store = songs.reference.store
    store.import_map(song, mapping)
    alignment.save(store, song, mapping, {'bpm': song['bpm'], 'offset_seconds': .2}, None)
    checked = verification.status(store, song, mapping)
    sid = song['arrangement']['sections'][0]['id']
    verification.check(store, song, mapping, sid, True, checked['basis'])
    major = command(songs, 'major', song, revision=current['revision'])
    command(songs, 'major', song, revision=current['revision'])
    assert len(list((songs.versions.root / 'references').glob('*.json'))) == 3
    assert songs.read()['revision'] == current['revision']
    assert songs.read()['history'] == current['history']
    _, revision = alignment.load(store, song, mapping)
    alignment.save(store, song, mapping, {'bpm': song['bpm'], 'offset_seconds': .4}, revision)
    result = restore(songs, song, major['id'])
    restored = result['songs'][0]
    assert result['songs'][1] == sibling
    assert store.map_path(sibling).parent != store.map_path(restored).parent
    assert alignment.load(store, sibling, mapping)[0]['offset_seconds'] == .4
    assert alignment.load(store, restored, mapping)[0]['offset_seconds'] == .2
    assert verification.status(store, restored, mapping)['sections'] == [sid]
    files, _ = studio.backups.inventory()
    assert '..songs.history.json' in files
    for path in [store.map_path(restored), verification.record_path(store, restored),
                 *songs.versions.root.glob('entries/*/*.json'), *songs.versions.root.glob('references/*.json')]:
        assert path.relative_to(studio.storage.root).as_posix() in files


@pytest.mark.parametrize('legacy_stamp', [False, True])
def test_browser_save_preserves_restored_positions_and_approvals(config, fake_engine, legacy_stamp):
    songs = Studio(config, fake_engine).songs
    song, mapping, _ = fixture(songs.studio)
    song['bpm'] = 167
    section = song['arrangement']['sections'][0]
    section['chords'] = [{'chord': 'D', 'bar': 1, 'beat': 2.0, 'duration_beats': 2.0,
                          'timing_basis': 'transcription', 'repair_position': {'start': .25, 'end': .75}}]
    section['lyrics'] = [{'text': 'A fixture line', 'repair_position': {'start': .5, 'end': 1.0}}]
    section['timing_acceptance'] = {lane: {'snapshot': acceptance_snapshot(song, section, lane)}
                                    for lane in ('chords', 'lyrics')}
    if legacy_stamp:
        section['timing_checked_signature'] = digest(_timing_inputs(song, section))
    current = songs.save({'songs': [song], 'revision': songs.read()['revision']})
    songs.reference.store.import_map(song, mapping)
    major = command(songs, 'major', song, revision=current['revision'])
    restored = restore(songs, song, major['id'])
    before = command(songs, 'list', song)['versions']

    def browser_number(text):
        number = float(text)
        return int(number) if number.is_integer() else number

    # JSON.stringify sends whole numbers without a decimal point.
    payload = json.loads(json.dumps(restored), parse_float=browser_number)
    payload['songs'][0]['artist'] = 'Updated artist'
    saved = songs.save(payload)
    assert saved['revision'] != restored['revision']
    actual = saved['songs'][0]
    assert actual['artist'] == 'Updated artist'
    timing = actual['arrangement']['sections'][0]
    previous = restored['songs'][0]['arrangement']['sections'][0]
    assert timing['chords'] == previous['chords']
    assert timing['lyrics'] == previous['lyrics']
    assert section['id'] not in health(actual)['affected_ids']
    if legacy_stamp:
        assert timing['timing_checked_signature'] == signature(actual, timing)
    assert all(lane_accepted(actual, timing, lane) for lane in ('chords', 'lyrics'))
    assert command(songs, 'list', song)['versions'] == before


def test_missing_audio_and_stale_writes_are_rejected_before_restore(config, fake_engine):
    studio = Studio(config, fake_engine)
    songs = studio.songs
    song, mapping, _ = fixture(studio)
    current = songs.save({'songs': [song], 'revision': songs.read()['revision']})
    store = songs.reference.store
    store.import_map(song, mapping)
    major = command(songs, 'major', song, revision=current['revision'])
    audio = store.asset(song)[0]/'reference.webm'
    audio.unlink()
    preview = command(songs, 'preview', song, version_id=major['id'])
    assert preview['audio'] == 'missing'
    with pytest.raises(StudioError, match='song-only'):
        restore(songs, song, major['id'])
    assert len(command(songs, 'list', song)['versions']) == 1
    songs.save({'songs': [{**song, 'title': 'Changed elsewhere'}], 'revision': current['revision']})
    with pytest.raises(EditConflict):
        command(songs, 'restore', song, version_id=major['id'], revision=preview['revision'], basis=preview['basis'], song_only=True)
    with pytest.raises(EditConflict):
        command(songs, 'major', song, revision=preview['revision'])
    restored = restore(songs, song, major['id'], song_only=True)['songs'][0]
    assert restored['title'] == song['title']
    assert not store.map_path(restored).exists()


@pytest.mark.parametrize('break_before_commit', [True, False])
async def test_interrupted_lane_save_never_separates_song_from_minor(tmp_path, monkeypatch, break_before_commit):
    repair, job, doc = ready(tmp_path)
    before = doc.read()
    def write(path, value, **kwargs):
        if path == (doc.journal if break_before_commit else doc.path):
            raise OSError('simulated failed write')
        atomic_json(path, value, **kwargs)
    monkeypatch.setattr('studio.edits.atomic_json', write)
    request = {'action': 'timing-repair-timeline-apply', 'id': job['id'], 'revision': job['revision'],
               'section_id': 'verse', 'chords': model(job, 'verse')['chords']}
    if break_before_commit:
        with pytest.raises(StudioError, match='journal write'):
            await repair.command(request)
        assert doc.read() == before and doc.version_index() == {}
    else:
        await repair.command(request)
        assert doc.read()['revision'] != before['revision']
        entry = next(repair.songs.versions._history(doc.version_index(), job['song']['id']))
        assert entry['song'] == doc.read()['value']['songs'][0] and entry['kind'] == 'minor'


def test_version_archive_survives_undo_pruning(config, fake_engine, monkeypatch):
    songs = Studio(config, fake_engine).songs
    song, _, _ = fixture(songs.studio)
    monkeypatch.setattr(songs.document, 'LIMIT', 2)
    library = songs.save({'songs': [song], 'revision': songs.read()['revision']})
    archived = command(songs, 'major', song, revision=library['revision'])
    for i in range(3):
        library = songs.save({'songs': [{**song, 'title': f'Later edit {i}'}], 'revision': library['revision']})
    assert len(library['history']) == 2
    assert command(songs, 'preview', song, version_id=archived['id'])['title'] == song['title']
    undone = songs.save({'action': 'undo', 'revision': library['revision']})
    assert undone['songs'][0]['title'] == 'Later edit 1'
    assert command(songs, 'preview', song, version_id=archived['id'])['title'] == song['title']
