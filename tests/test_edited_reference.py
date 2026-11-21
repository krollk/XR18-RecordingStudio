import copy

import pytest

from studio import reference_alignment as alignment, reference_verification as verification, timing_health
from studio import reference_song_save
from studio.edits import EditConflict
from studio.reference_song_save import estimate
from studio.service import Studio
from studio.storage import StudioError
from test_song_reference_store import fixture


def dense(config, fake_engine):
    studio = Studio(config, fake_engine)
    song, mapping, _ = fixture(studio)
    template = copy.deepcopy(song['arrangement']['sections'][1])
    song['arrangement']['sections'] = [
        {**copy.deepcopy(template), 'id': sid, 'name': sid.title(), 'bars': 2,
         'lyrics': [{'text': sid, 'start_seconds': seconds, 'repair_position': {'start': .25, 'end': .5}}],
         'chords': [{'chord': 'A', 'bar': 1, 'beat': 1, 'start_seconds': seconds, 'duration_beats': 2,
                     'timing_basis': 'transcription', 'repair_position': {'start': 0, 'end': .5}}]}
        for sid, seconds in [('intro', .7), ('verse', 4.7), ('chorus', 8.7)]
    ]
    song['arrangement']['cues'] = []
    for section in song['arrangement']['sections']:
        section['timing_checked_signature'] = timing_health._signature(timing_health._timing_inputs(song, section, legacy=True))
    saved = studio.songs.save({'songs': [song], 'revision': studio.songs.read()['revision']})
    from studio.song_reference_store import structure

    mapping['structure_sha256'] = structure(song)
    mapping['anchors'] = [
        {'seconds': round(.2 + (i * 8 + j) * .5, 3), 'section_id': s['id'], 'bar': 1 + j // 4, 'beat': 1 + j % 4}
        for i, s in enumerate(song['arrangement']['sections']) for j in range(8)
    ]
    store = studio.songs.reference.store
    raw = store.import_map(song, mapping)
    adjust = {'offset_seconds': .621, 'bpm': song['bpm'] * 1.01}
    alignment.save(store, song, raw, adjust, None)
    checks = verification.status(store, song, raw)
    for section in song['arrangement']['sections']:
        verification.check(store, song, raw, section['id'], True, checks['basis'])
    return studio, store, song, saved, raw, adjust


async def test_middle_structure_and_lyric_edit_preserves_prefix_then_estimates_and_undoes(config, fake_engine):
    studio, store, song, saved, original, adjust = dense(config, fake_engine)
    before_map = store.map_path(song).read_bytes()
    before_align = store.map_path(song).with_suffix('.alignment.json').read_bytes()
    before_adjusted = alignment.adjusted(original, adjust, song['bpm'])
    draft = copy.deepcopy(song)
    sections = draft['arrangement']['sections']
    sections[1]['bars'] = 1
    sections[1]['lyrics'][0]['text'] = 'Updated verse'
    library = studio.songs.save({'songs': [draft], 'revision': saved['revision']})
    edited = library['songs'][0]
    intro, verse, chorus = edited['arrangement']['sections']
    assert intro['lyrics'] == song['arrangement']['sections'][0]['lyrics']
    assert intro['chords'] == song['arrangement']['sections'][0]['chords']
    assert timing_health.health(edited)['affected_ids'] == ['verse', 'chorus']
    assert verse['timing_invalidated_lanes'] == chorus['timing_invalidated_lanes'] == ['lyrics', 'chords']
    pending = store.status(edited)
    assert pending['review']['edited_grid']['state'] == 'pending'
    assert pending['anchors'] == original['anchors'][:9]
    assert alignment.load(store, edited, pending)[0] == adjust
    assert verification.status(store, edited, pending)['sections'] == ['intro']
    status = await studio.songs.command({'action': 'reference-status', 'song_id': song['id']})
    request = {'action': 'reference-estimate-edited-grid', 'song_id': song['id'],
               'revision': library['revision'], 'status_revision': status['status_revision']}
    with pytest.raises(EditConflict):
        await studio.songs.command(request | {'revision': 'stale'})
    with pytest.raises(StudioError, match='reference changed'):
        await studio.songs.command(request | {'status_revision': 'stale'})
    with pytest.raises(StudioError, match='no complete compatible beat map'):
        await studio.songs.command(request | {'reuse_only': True})
    assert store.status(edited) == pending
    calculated = await studio.songs.command(request)
    assert calculated['review']['edited_grid']['state'] == 'provisional'
    assert calculated['anchors'][:9] == before_adjusted['anchors'][:9]
    estimated = store.status(edited)
    assert estimated['anchors'][12]['section_id'] == 'chorus'
    assert estimated['anchors'][12]['seconds'] == pytest.approx(4.2 + 4 * 60 / song['bpm'])
    assert alignment.load(store, edited, estimated)[0] == adjust
    assert verification.status(store, edited, estimated)['sections'] == ['intro']
    assert studio.songs.read()['revision'] == library['revision']
    assert store.map_path(song).read_bytes() == before_map
    assert store.map_path(song).with_suffix('.alignment.json').read_bytes() == before_align
    result = studio.songs.save({'action': 'undo', 'revision': library['revision']})
    restored = result['songs'][0]
    raw = store.status(restored)
    assert raw['anchors'] == original['anchors']
    assert alignment.load(store, restored, raw)[0] == adjust
    assert verification.status(store, restored, raw)['sections'] == ['intro', 'verse', 'chorus']


def test_lyrics_only_keeps_other_sections_and_the_chord_lane(config, fake_engine):
    studio, store, song, saved, mapping, adjust = dense(config, fake_engine)
    from studio.timing_timeline import acceptance_snapshot, lane_accepted

    song['arrangement']['sections'][1]['timing_acceptance'] = {'chords': {
        'snapshot': acceptance_snapshot(song, song['arrangement']['sections'][1], 'chords')}}
    saved = studio.songs.save({'songs': [song], 'revision': saved['revision']})
    draft = copy.deepcopy(song)
    draft['arrangement']['sections'][1]['lyrics'][0]['text'] = 'New line'
    edited = studio.songs.save({'songs': [draft], 'revision': saved['revision']})['songs'][0]
    assert timing_health.health(edited)['affected_ids'] == ['verse']
    verse = edited['arrangement']['sections'][1]
    assert verse['timing_invalidated_lanes'] == ['lyrics']
    assert verse['chords'] == song['arrangement']['sections'][1]['chords']
    assert lane_accepted(edited, verse, 'chords')
    assert alignment.load(store, edited, mapping)[0] == adjust
    assert store.status(edited)['anchors'] == mapping['anchors']


def test_unknown_boundary_requires_waveform_selection(config, fake_engine):
    studio, store, song, saved, mapping, _ = dense(config, fake_engine)
    draft = copy.deepcopy(song)
    del draft['arrangement']['sections'][0]
    edited = studio.songs.save({'songs': [draft], 'revision': saved['revision']})['songs'][0]
    pending = store.status(edited)
    assert pending['timing'] == 'missing' and pending['anchors'] == []
    assert pending['review']['edited_grid']['boundary_seconds'] is None
    with pytest.raises(StudioError, match='first downbeat'):
        estimate(store, edited, None)
    result = estimate(store, edited, 4)
    assert result['anchors'][0] == {'section_id': 'verse', 'seconds': 4, 'bar': 1, 'beat': 1}
    assert result['review']['edited_grid']['state'] == 'provisional'
    assert store.status(song)['anchors'] == mapping['anchors']


def test_balanced_bar_edit_reuses_all_saved_beats_and_recovers_chord_candidates(config, fake_engine):
    from studio.timing_timeline import model

    studio, store, song, saved, original, adjust = dense(config, fake_engine)
    draft = copy.deepcopy(song)
    draft['arrangement']['sections'][1]['bars'] = 3
    draft['arrangement']['sections'][1]['chords'][0]['start_seconds'] = 5.2
    draft['arrangement']['sections'][2]['bars'] = 1
    edited = studio.songs.save({'songs': [draft], 'revision': saved['revision']})['songs'][0]
    mapping = store.status(edited)
    assert mapping['review']['edited_grid']['state'] == 'reused'
    assert mapping['anchors'][:8] == original['anchors'][:8]
    assert [row['seconds'] for row in mapping['anchors']] == [row['seconds'] for row in original['anchors']]
    assert mapping['anchors'][20] == {'section_id': 'chorus', 'bar': 1, 'beat': 1, 'seconds': 10.2}
    assert alignment.load(store, edited, mapping)[0] == adjust
    assert verification.status(store, edited, mapping)['sections'] == ['intro']
    chart = {'song': edited, 'mapping': alignment.adjusted(mapping, adjust, edited['bpm']), 'section_ids': ['verse']}
    assert model(chart, 'verse')['chords'][0]['start'] == pytest.approx(5.2)
    assert model(chart, 'verse')['chords'][0]['preserved'] is False


async def test_rebuild_recovers_a_previously_truncated_map_without_saving_lanes(config, fake_engine, monkeypatch):
    from studio.timing_timeline import apply

    studio, store, song, saved, original, adjust = dense(config, fake_engine)
    draft = copy.deepcopy(song)
    draft['arrangement']['sections'][1]['bars'] = 3
    draft['arrangement']['sections'][2]['bars'] = 1
    with monkeypatch.context() as patches:
        patches.setattr(reference_song_save, 'reassign_balanced_grid', lambda *args: None)
        library = studio.songs.save({'songs': [draft], 'revision': saved['revision']})
    edited = library['songs'][0]
    pending = await studio.songs.command({'action': 'reference-status', 'song_id': song['id']})
    assert pending['review']['edited_grid']['state'] == 'pending'
    before = copy.deepcopy(edited)
    with pytest.raises(StudioError, match='reference beat map rebuilt'):
        apply({'song': edited, 'mapping': pending, 'section_ids': ['verse']}, edited,
              {'section_id': 'verse', 'chords': []})
    assert edited == before

    rebuilt = await studio.songs.command({
        'action': 'reference-estimate-edited-grid', 'song_id': edited['id'],
        'revision': library['revision'], 'status_revision': pending['status_revision'], 'reuse_only': True,
    })
    assert rebuilt['review']['edited_grid']['state'] == 'reused'
    assert rebuilt['anchors'] == alignment.adjusted(store.status(edited), adjust, edited['bpm'])['anchors']
    assert [row['seconds'] for row in store.status(edited)['anchors']] == [row['seconds'] for row in original['anchors']]
    assert rebuilt['saved_alignment'] == adjust
    assert studio.songs.read()['songs'][0] == before
