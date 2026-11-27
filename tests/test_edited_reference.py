import copy
import math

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


async def test_legacy_map_preserves_prefix_then_estimates_and_undoes(config, fake_engine, monkeypatch):
    monkeypatch.setattr('studio.reference_recovery.before_save', lambda *args: None)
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
        patches.setattr('studio.reference_recovery.before_save', lambda *args: None)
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


def anchors_for(mapping, section_id):
    return [anchor for anchor in mapping['anchors'] if anchor['section_id'] == section_id]


async def test_resize_keeps_later_sections_and_previews_recovery(config, fake_engine, monkeypatch):
    from studio.timing_timeline import acceptance_snapshot, apply, lane_accepted, model

    studio, store, song, saved, original, adjust = dense(config, fake_engine)
    chorus = song['arrangement']['sections'][2]
    chorus['timing_acceptance'] = {'chords': {'snapshot': acceptance_snapshot(song, chorus, 'chords')}}
    saved = studio.songs.save({'songs': [song], 'revision': saved['revision']})
    draft = copy.deepcopy(song)
    draft['arrangement']['sections'][1]['bars'] = 1
    draft['arrangement']['sections'][1]['lyrics'][0]['text'] = 'Updated verse'
    proposed = copy.deepcopy(draft)
    library = studio.songs.save({'songs': [draft], 'revision': saved['revision']})
    edited = library['songs'][0]
    pending = store.status(edited)
    assert pending['review']['edited_grid']['sections'] == {'verse': 'pending'}
    assert anchors_for(pending, 'chorus') == anchors_for(original, 'chorus')
    assert edited['arrangement']['sections'][2]['lyrics'] == chorus['lyrics']
    assert lane_accepted(edited, edited['arrangement']['sections'][2], 'chords')
    assert timing_health.health(edited)['affected_ids'] == ['verse']
    job = {'song': edited, 'mapping': pending, 'section_ids': ['verse', 'chorus']}
    assert model(job, 'chorus')['lyrics'][0]['start'] is not None
    with pytest.raises(StudioError, match='beat map rebuilt'):
        model(job, 'verse')
    confirmation = await studio.songs.command({'action': 'save-recover', 'song': proposed, 'original': song})
    assert confirmation['saved'] is True

    status = await studio.songs.command({'action': 'reference-status', 'song_id': song['id']})
    request = {'song_id': song['id'], 'section_id': 'verse', 'revision': library['revision'],
               'status_revision': status['status_revision']}
    preview = await studio.songs.command(request | {'action': 'reference-recovery-preview'})
    assert preview['can_apply'] and preview['preserved_section_ids'] == ['intro', 'chorus']
    assert preview['spans'][0]['state'] == 'provisional'
    assert preview['spans'][0]['before_beats'] == 1
    assert preview['spans'][0]['after_beats'] == 4
    assert store.status(edited) == pending
    assert studio.songs.read()['revision'] == library['revision']

    apply_request = request | {'action': 'reference-recovery-apply', 'basis': preview['basis']}
    with pytest.raises(EditConflict):
        await studio.songs.command(apply_request | {'revision': 'stale'})
    with pytest.raises(StudioError, match='Preview the recovery again'):
        await studio.songs.command(apply_request | {'basis': 'stale'})
    with monkeypatch.context() as patches:
        def interrupted(*args, **kwargs):
            raise OSError('interrupted journal publication')
        patches.setattr(studio.songs.versions, 'commit', interrupted)
        with pytest.raises(OSError, match='interrupted'):
            await studio.songs.command(apply_request)
        assert studio.songs.read()['songs'][0] == edited
        assert store.status(edited) == pending

    recovered = (await studio.songs.command(apply_request))['songs'][0]
    repaired = store.status(recovered)
    assert repaired['review']['edited_grid']['sections'] == {'verse': 'provisional'}
    assert anchors_for(repaired, 'chorus') == anchors_for(original, 'chorus')
    assert alignment.load(store, recovered, repaired)[0] == adjust
    assert recovered['arrangement']['sections'][1]['lyrics'][0]['text'] == 'Updated verse'
    job = {'id': 'recovered-timeline', 'song': recovered, 'mapping': repaired, 'section_ids': ['verse']}
    unchanged = copy.deepcopy(recovered['arrangement']['sections'][1]['chords'])
    apply(job, recovered, {'section_id': 'verse', 'lyrics': model(job, 'verse')['lyrics']})
    assert recovered['arrangement']['sections'][1]['chords'] == unchanged
    assert store.status(edited) == pending
    history = await studio.songs.command({'action': 'version-list', 'song_id': song['id']})
    assert any(row.get('reason') == 'Before reference timing recovery' for row in history['versions'])


async def test_preview_uses_saved_reference_revision_after_browser_round_trip(config, fake_engine):
    studio, store, song, saved, _, _ = dense(config, fake_engine)
    draft = copy.deepcopy(song)
    draft['duration_seconds'] = 30.0
    draft['arrangement']['sections'][1]['bars'] = 1
    library = studio.songs.save({'songs': [draft], 'revision': saved['revision']})
    edited = library['songs'][0]
    editor = await studio.songs.command({
        'action': 'reference-status', 'song': {**edited, 'duration_seconds': 30},
    })
    request = {'song_id': song['id'], 'section_id': 'verse', 'revision': library['revision']}
    status_request = {'action': 'reference-status', 'song_id': song['id']}
    reference = await studio.songs.command(status_request)
    assert editor['status_revision'] != reference['status_revision']
    assert editor['anchors'] == reference['anchors']

    preview_request = request | {'action': 'reference-recovery-preview'}
    preview = await studio.songs.command(preview_request)
    assert preview['can_apply']
    assert preview['status_revision'] == reference['status_revision']
    # Older browsers still send the editor's token when requesting a preview.
    assert await studio.songs.command(preview_request | {'status_revision': editor['status_revision']}) == preview
    with pytest.raises(EditConflict):
        await studio.songs.command(preview_request | {'revision': 'stale'})

    mapping = store.status(edited)
    saved_alignment, alignment_revision = alignment.load(store, edited, mapping)
    alignment.save(store, edited, mapping, {**saved_alignment, 'offset_seconds': 0.75}, alignment_revision)
    with pytest.raises(StudioError, match='The reference changed. Preview recovery again.'):
        await studio.songs.command(request | {'action': 'reference-recovery-apply',
            'status_revision': preview['status_revision'], 'basis': preview['basis']})
    assert studio.songs.read() == library
    assert store.status(edited) == mapping

    refreshed = await studio.songs.command(preview_request)
    assert refreshed['can_apply']
    assert refreshed['basis'] != preview['basis']
    assert refreshed['status_revision'] == (await studio.songs.command(status_request))['status_revision']


@pytest.mark.parametrize('known_start', [True, False])
async def test_recovery_resolves_downbeats_from_audio_model_and_keeps_unassigned_bars(config, fake_engine, known_start):
    from studio.song_reference_store import structure

    studio = Studio(config, fake_engine)
    song, mapping, _ = fixture(studio)
    song['arrangement'] = {
        'sections': [{'id': sid, 'name': sid.title(), 'bars': length, 'meter': '4/4', 'lyrics': []}
                     for sid, length in [('intro', 2), ('verse', 1), ('chorus', 2), ('outro', 2)]],
        'cues': [],
    }
    boundaries = [i * 2.0 for i in range(9)]
    song['arrangement']['sections'][1]['lyrics'] = [{'text': 'Verse', 'repair_position': {'start': .25, 'end': .5}}]
    song['arrangement']['sections'][2]['lyrics'] = [{'text': 'Chorus', 'start_bar': 4, 'start_beat': 1}]
    song['arrangement']['sections'][2]['chords'] = [{'chord': 'Am', 'timing_basis': 'transcription',
        'bar': 1, 'beat': 2, 'repair_position': {'start': .25, 'end': .75}}]
    song['arrangement']['cues'] = [{'id': 'change', 'section_id': 'chorus', 'text': 'Chorus', 'bar': 1}]
    measured = [[start + beat * .5 for beat in range(4)] for start in boundaries[:-1]]
    song['audio_quality'].update(beat_anchors={'boundaries': boundaries, 'bars': measured},
        section_plan={'sections': [{'id': sid, 'start_index': i * 2}
                                  for i, sid in enumerate(('intro', 'verse', 'chorus', 'outro'))]})
    saved = studio.songs.save({'songs': [song], 'revision': studio.songs.read()['revision']})
    song = saved['songs'][0]
    store = studio.songs.reference.store
    retained = [
        {'section_id': sid, 'bar': bar + 1, 'beat': beat + 1, 'seconds': measured[start+bar][beat]}
        for sid, start in [('intro', 0), ('outro', 6)] for bar in range(2) for beat in range(4)
    ]
    known = [{'section_id': 'verse', 'bar': 1, 'beat': 1, 'seconds': 4.0}] if known_start else []
    map_before = store.import_map(song, mapping | {'structure_sha256': structure(song),
        'anchors': retained[:8] + known + retained[8:], 'review': {
            'unmapped_ranges': [{'start': math.nextafter(4.0 if known_start else 3.5, math.inf),
                                 'end': 12.0, 'reason': 'Pending timing'}],
            'edited_grid': {'state': 'pending', 'section_id': 'verse',
                            'boundary_seconds': 4.0 if known_start else None, 'origin_seconds': 0,
                            'calibration': None, 'sections': {'verse': 'pending', 'chorus': 'pending'}},
        }})
    identity = {'song_id': song['id'], 'section_id': 'verse', 'revision': saved['revision']}
    preview = await studio.songs.command(identity | {'action': 'reference-recovery-preview'})
    span = preview['spans'][0]
    assert preview['can_apply']
    assert span['state'] == 'provisional' and span['start_basis'] == 'audio-model'
    assert span['section_downbeats'] == {'verse': 4.0, 'chorus': 8.0}
    assert span['unassigned_bars'] == 1
    assert span['after_beats'] == 12
    assert studio.songs.read()['revision'] == saved['revision']
    assert store.status(song) == map_before
    direct = await studio.songs.command(identity | {'action': 'reference-recovery-preview', 'continuous_bars': True})
    assert direct['gap_repair']['downbeats'] == [6.0]
    assert direct['spans'][0]['after_beats'] == 16

    override = await studio.songs.command(identity | {
        'action': 'reference-recovery-preview', 'downbeats': {'verse': 4.25},
    })
    assert override['spans'][0]['start_basis'] == 'manual'
    assert 'section_downbeats' not in override['spans'][0]

    result = await studio.songs.command(identity | {
        'action': 'reference-recovery-apply', 'status_revision': preview['status_revision'], 'basis': preview['basis'],
    })
    recovered = store.status(result['songs'][0])
    assert [a['seconds'] for a in recovered['anchors'] if a['section_id'] == 'verse'] == measured[2]
    assert [a['seconds'] for a in recovered['anchors'] if a['section_id'] == 'chorus'] == measured[4] + measured[5]
    assert [a for a in recovered['anchors'] if a['section_id'] in ('intro', 'outro')] == retained
    assert recovered['review']['unmapped_ranges'] == [
        {'start': 6, 'end': 8, 'reason': 'Detected bars outside the saved section lengths.'}
    ]

    # Reopen the saved, fully populated sections after an older recovery left a gap.
    request = identity | {'revision': result['revision'], 'continuous_bars': True, 'section_id': 'chorus'}
    status = await studio.songs.command({'action': 'reference-status', 'song_id': song['id']})
    assert [(g['previous'], g['following']) for g in status['section_gaps']] == [('verse', 'chorus')]
    repair = await studio.songs.command(request | {'action': 'reference-recovery-preview'})
    assert repair['can_apply'] and repair['gap_repair'] == direct['gap_repair']
    assert repair['gap_repair']['from_bars'] == 1 and repair['gap_repair']['to_bars'] == 2
    assert repair['gap_repair']['following_bar'] == 5
    assert studio.songs.read()['revision'] == result['revision']
    if not known_start:
        request['gap_split'] = 0
        alternate = await studio.songs.command(request | {'action': 'reference-recovery-preview'})
        assert alternate['basis'] != repair['basis']
        assert alternate['gap_repair']['following_seconds'] == 6.0
        assert alternate['gap_repair']['following_to_bars'] == 3
        repair = alternate
    apply = request | {'action': 'reference-recovery-apply', 'status_revision': repair['status_revision'],
                       'basis': repair['basis']}
    with pytest.raises(StudioError, match='Preview the recovery again'):
        await studio.songs.command(apply | {'basis': 'old preview'})
    fixed = (await studio.songs.command(apply))['songs'][0]
    fixed_map = store.status(fixed)
    assert not fixed_map['review']['unmapped_ranges']
    assert [a['seconds'] for a in fixed_map['anchors']] == [t for bar in measured for t in bar]
    shift = 0 if known_start else 1
    assert fixed['arrangement']['cues'][0]['bar'] == 1 + shift
    chorus = fixed['arrangement']['sections'][2]
    assert chorus['start_bar'] == 4 and chorus['lyrics'][0]['start_bar'] == 4 + shift
    assert chorus['chords'][0]['bar'] == 1 + shift
    assert chorus['chords'][0]['repair_position'] == {'start': .25 + shift, 'end': .75 + shift}
    assert [a['seconds'] for a in fixed_map['anchors'] if a['section_id'] == 'chorus' and a['bar'] == 1 + shift] == measured[4]
    with pytest.raises(EditConflict):
        await studio.songs.command(apply)


def test_recorded_grid_requires_matching_audio_and_observed_bars():
    from studio.reference_beats import load

    manifest = {'audio_sha256': 'retained', 'decoded_duration_seconds': 8.0}
    boundaries = [0, 2, 4, 6, 8]
    measured = [[start + beat * .5 for beat in range(4)] for start in boundaries[:-1]]
    quality = {'source_manifest': {'audio_sha256': 'different recording'},
               'beat_anchors': {'boundaries': boundaries, 'bars': measured}}
    song = {'meter': '4/4', 'audio_quality': quality}
    rows = [{'id': 'split-one', 'bars': 1}, {'id': 'split-two', 'bars': 1}]
    assert load(song, manifest) is None

    quality['source_manifest']['audio_sha256'] = 'retained'
    grid = load(song, manifest)
    # The split IDs have no imported landmarks. The last preserved beat is measured.
    result = grid.span(song, rows, None, 6.0, math.nextafter(1.5, math.inf), 8.0)
    assert result.downbeats == {'split-one': 2, 'split-two': 4}
    assert result.beats == measured[1] + measured[2]

    measured[2] = None
    assert load(song, manifest).span(song, rows, 2.0, 6.0, 1.5, 8.0) is None


def test_gap_requires_consistent_pulses_across_both_boundaries():
    from studio.reference_beats import RecordedGrid
    bars = [[0, .5, 1, 1.5], [2, 2.5, 3, 3.5], [4, 4.5, 5, 5.5]]
    grid = RecordedGrid([0, 2, 4, 6], bars, {})
    gap = {'start': 2, 'end': 4}
    assert grid.continuous_bars(gap, bars[0], bars[2]) == [bars[1]]
    assert grid.continuous_bars(gap, bars[0], [4, 4.25, 5, 5.5]) is None
    bars[1][2] = 2.65
    assert grid.continuous_bars(gap, bars[0], bars[2]) is None


@pytest.mark.parametrize('save_duplicate_first', [False, True])
def test_duplicate_and_trim_reuses_beats_in_both_save_sequences(config, fake_engine, save_duplicate_first):
    studio, store, song, saved, original, adjust = dense(config, fake_engine)
    draft = copy.deepcopy(song)
    verse = draft['arrangement']['sections'][1]
    duplicate = {**copy.deepcopy(verse), 'id': 'verse-second-half', 'name': 'Verse extension'}
    draft['arrangement']['sections'].insert(2, duplicate)
    if save_duplicate_first:
        saved = studio.songs.save({'songs': [draft], 'revision': saved['revision']})
        draft = saved['songs'][0]
        verse, duplicate = draft['arrangement']['sections'][1:3]
    verse['bars'] = duplicate['bars'] = 1
    verse['lyrics'] = []
    duplicate['lyrics'] = [{'text': 'Move this lyric to the extension', 'start_seconds': 6.5}]
    edited = studio.songs.save({'songs': [draft], 'revision': saved['revision']})['songs'][0]
    mapping = store.status(edited)
    assert mapping['review']['edited_grid']['sections'] == {'verse': 'reused', 'verse-second-half': 'reused'}
    assert [row['seconds'] for row in mapping['anchors']] == [row['seconds'] for row in original['anchors']]
    assert anchors_for(mapping, 'chorus') == anchors_for(original, 'chorus')
    assert edited['arrangement']['sections'][1]['lyrics'] == []
    assert edited['arrangement']['sections'][2]['lyrics'][0]['text'] == 'Move this lyric to the extension'
    assert alignment.load(store, edited, mapping)[0] == adjust


async def test_recover_legacy_tail_uses_archive_and_restores_only_unchanged_lanes(config, fake_engine, monkeypatch):
    studio, store, song, saved, original, adjust = dense(config, fake_engine)
    draft = copy.deepcopy(song)
    draft['arrangement']['sections'][1]['bars'] = 1
    with monkeypatch.context() as patches:
        patches.setattr('studio.reference_recovery.before_save', lambda *args: None)
        saved = studio.songs.save({'songs': [draft], 'revision': saved['revision']})
    edited = saved['songs'][0]
    assert not anchors_for(store.status(edited), 'chorus')
    status = await studio.songs.command({'action': 'reference-status', 'song_id': song['id']})
    request = {'song_id': song['id'], 'section_id': 'verse', 'revision': saved['revision'],
               'status_revision': status['status_revision']}
    preview = await studio.songs.command(request | {'action': 'reference-recovery-preview'})
    assert preview['can_apply']
    recovered = (await studio.songs.command(request | {
        'action': 'reference-recovery-apply', 'basis': preview['basis']}))['songs'][0]
    assert anchors_for(store.status(recovered), 'chorus') == anchors_for(original, 'chorus')
    assert recovered['arrangement']['sections'][2]['lyrics'] == song['arrangement']['sections'][2]['lyrics']
    assert recovered['arrangement']['sections'][1]['timing_invalidated_lanes'] == ['lyrics', 'chords']


async def test_new_ending_estimates_the_next_downbeat_and_allows_an_override(config, fake_engine):
    studio, store, song, saved, original, adjust = dense(config, fake_engine)
    draft = copy.deepcopy(song)
    draft['arrangement']['sections'].append({'id': 'new-ending', 'name': 'Ending', 'bars': 1})
    saved = studio.songs.save({'songs': [draft], 'revision': saved['revision']})
    status = await studio.songs.command({'action': 'reference-status', 'song_id': song['id']})
    request = {'song_id': song['id'], 'section_id': 'new-ending', 'revision': saved['revision'],
               'status_revision': status['status_revision'], 'action': 'reference-recovery-preview'}
    auto = await studio.songs.command(request)
    span = auto['spans'][0]
    assert auto['can_apply'] and span['state'] == 'provisional'
    assert span['start_basis'] == 'previous-beat' and not span['fit_to_recording_end']
    assert span['start_seconds'] == pytest.approx(.2 + 12 / 1.01 + adjust['offset_seconds'])
    rejected = await studio.songs.command(request | {'downbeats': {'new-ending': 3}})
    assert not rejected['can_apply']
    downbeat = {'new-ending': 13}
    estimate = await studio.songs.command(request | {'downbeats': downbeat})
    assert estimate['can_apply'] and estimate['spans'][0]['start_seconds'] == pytest.approx(13)
    recovered = (await studio.songs.command(request | {
        'action': 'reference-recovery-apply', 'basis': estimate['basis'], 'downbeats': downbeat}))['songs'][0]
    result = store.status(recovered)
    assert result['anchors'][:len(original['anchors'])] == original['anchors']
    assert len(anchors_for(result, 'new-ending')) == 4


@pytest.mark.parametrize('use_manual', [False, True])
async def test_tail_recovery_fits_remaining_bars_to_calibrated_recording_end(config, fake_engine, use_manual):
    studio, store, song, saved, original, adjust = dense(config, fake_engine)
    draft = copy.deepcopy(song)
    draft['arrangement']['sections'][-1]['bars'] = 12
    draft['arrangement']['sections'].append({'id': 'noise', 'name': 'Noise', 'bars': 3})
    library = studio.songs.save({'songs': [draft], 'revision': saved['revision']})
    edited = library['songs'][0]
    pending = store.status(edited)
    status = await studio.songs.command({'action': 'reference-status', 'song_id': edited['id']})
    saved_start = anchors_for(alignment.adjusted(original, adjust, song['bpm']), 'chorus')[0]['seconds']
    start = saved_start + .2 if use_manual else saved_start
    request = {'song_id': edited['id'], 'section_id': 'chorus', 'revision': library['revision'],
               'status_revision': status['status_revision'], 'downbeats': {'chorus': start} if use_manual else {}}
    preview = await studio.songs.command(request | {'action': 'reference-recovery-preview'})
    span = preview['spans'][0]
    assert preview['can_apply'] and preview['preserved_section_ids'] == ['intro', 'verse']
    assert span['state'] == 'provisional' and span['fit_to_recording_end']
    assert span['start_basis'] == ('manual' if use_manual else 'saved')
    assert span['after_beats'] == 60
    assert span['start_seconds'] == pytest.approx(start)
    assert span['end_seconds'] == pytest.approx(30)
    assert store.status(edited) == pending
    assert studio.songs.read()['revision'] == library['revision']
    impossible = await studio.songs.command(request | {
        'action': 'reference-recovery-preview', 'downbeats': {'chorus': 29.5},
    })
    assert not impossible['can_apply'] and impossible['spans'][0]['does_not_fit']

    recovered = (await studio.songs.command(request | {
        'action': 'reference-recovery-apply', 'basis': preview['basis'],
    }))['songs'][0]
    mapping = store.status(recovered)
    assert mapping['anchors'][:16] == original['anchors'][:16]
    assert alignment.load(store, recovered, mapping)[0] == adjust
    physical = alignment.adjusted(mapping, adjust, song['bpm'])
    assert anchors_for(physical, 'chorus')[0]['seconds'] == pytest.approx(start)
    noise = anchors_for(physical, 'noise')
    assert len(noise) == 12
    assert noise[0]['seconds'] == pytest.approx(start + (30 - start) * 48 / 60)
    last, previous = noise[-1]['seconds'], noise[-2]['seconds']
    assert last + (last - previous) == pytest.approx(30)
    assert recovered['arrangement'] == edited['arrangement']
