import copy
import wave
from types import SimpleNamespace

import pytest

from studio.edits import EditConflict
from studio.storage import StudioError, atomic_json
from studio.timing_timeline import model, apply, section_grid, at_time, at_position, interval, peaks, lane_accepted, chord_pattern, acceptance_snapshot, research_preview
from test_timing_repair import manager


def ready(tmp_path):
    repair, job, document = manager(tmp_path)
    # A final anchor in a third section closes the reviewed section exactly.
    section = job['song']['arrangement']['sections'][1]
    job['song']['arrangement']['sections'].append({**copy.deepcopy(section), 'id': 'end', 'lyrics': [], 'bars': 1})
    section['chords'] = [{'chord': 'A', 'bar': 1, 'beat': 1, 'duration_beats': 8, 'timing_basis': 'estimated'}]
    updated = document.change(document.read()['revision'], {'version': 1, 'songs': [job['song']]})
    job['mapping']['anchors'].append({'seconds': 8, 'section_id': 'end', 'bar': 1, 'beat': 1})
    job.update(version=2, section_ids=['verse'], revision=updated['revision'], sections=[{
        'section_id': 'verse', 'name': 'Verse', 'rows': job['rows'], 'chords': {
            'events': [], 'unresolved': [{'candidate': 'D:min', 'start_seconds': 5, 'end_seconds': 6, 'reason': 'Conflicting harmonics'}]}}])
    atomic_json(repair.path(job['id'])/'job.json', job)
    return repair, job, document


def test_candidates_preserve_saved_chart_outside_uncertain_passage(tmp_path):
    _, job, _ = ready(tmp_path)
    original = copy.deepcopy(job)
    data = model(job, 'verse')
    assert [(c['chord'], c['start'], c['end']) for c in data['chords']] == [('A', 4, 5), ('Dm', 5, 6), ('A', 6, 8)]
    assert data['lyrics'][0]['start'] == 3.5  # Pickup
    assert data['lyrics'][2]['start'] is None  # Out of mapped recording
    assert job == original


def test_research_preview_starts_empty_and_resolves_research_conflicts(tmp_path):
    _, job, _ = ready(tmp_path)
    job['sections'][0]['chords']['events'] = [
        {'chord': 'F:maj', 'start_seconds': 5.5, 'end_seconds': 7},
        {'chord': 'E', 'start_seconds': 6.5, 'end_seconds': 7.5},
        {'chord': 'B', 'start_seconds': 7.5, 'end_seconds': 99},
    ]
    original = copy.deepcopy(job)
    saved = model(job, 'verse', saved_only=True)
    preview = research_preview(job, 'verse')
    assert [row['chord'] for row in saved['chords']] == ['A']
    assert [(row['chord'], row['start'], row['end']) for row in preview['chords']] == [
        ('Dm', 5, 5.5), ('F', 5.5, 6.5), ('E', 6.5, 7.5)]
    assert [row['chord'] for row in preview['suggestions']] == ['B']
    assert job == original
    job['sections'][0]['chords'] = {'events': [{'chord': 'C', 'start_seconds': 99, 'end_seconds': 100}]}
    assert research_preview(job, 'verse')['chords'] is None


def test_word_proposal_survives_preview_and_save_and_is_cleared_on_manual_edit(tmp_path):
    from studio.timing_repair import proposals
    _, job, _ = ready(tmp_path)
    section = job['song']['arrangement']['sections'][1]
    section['lyrics'][0]['text'] = 'Come back'
    words = [{'text':'Come', 'start_seconds':3.5, 'end_seconds':3.7},
             {'text':'back', 'start_seconds':4.1, 'end_seconds':4.5}]
    job['mapping']['audio_sha256'] = 'recording-fixture'
    decisions = {1: {'accepted':True, 'start_seconds':3.5, 'end_seconds':4.5, 'word_timings':words}}
    job['sections'][0]['rows'] = proposals(job['song'], job['mapping'], 'verse', decisions)
    preview = research_preview(job, 'verse')['lyrics'][0]
    assert preview.get('word_timings') == words
    draft = model(job, 'verse', saved_only=True)['lyrics']
    draft[0].update(preview)
    saved = copy.deepcopy(job['song'])
    apply(job, saved, {'section_id':'verse', 'view':'saved', 'lyrics':draft})
    line = saved['arrangement']['sections'][1]['lyrics'][0]
    assert line['word_timings'] == words
    assert line['word_timing_audio_sha256'] == 'recording-fixture'
    saved_job = {**job, 'song':saved}
    for field, replacement in [('start', 4), ('text', 'Come again')]:
        edited = copy.deepcopy(saved)
        markers = model(saved_job, 'verse', saved_only=True)['lyrics']
        assert markers[0].get('word_timings') == words
        markers[0][field] = replacement
        apply(saved_job, edited, {'section_id':'verse', 'view':'saved', 'lyrics':markers})
        assert not edited['arrangement']['sections'][1]['lyrics'][0].get('word_timings')


async def test_lyric_text_and_insert_survive_save_and_version_undo(tmp_path):
    repair, job, document = ready(tmp_path)
    before = document.read()
    rows = model(job, 'verse', saved_only=True)['lyrics']
    for row in rows:
        row['source_index'] = row['index']
    rows[0]['text'] = 'Changed pickup'
    rows.insert(1, {'source_index': None, 'text': 'New line', 'start': 4.25})
    for index, row in enumerate(rows):
        row['index'] = index
    request = {'action': 'timing-repair-timeline-apply', 'id': job['id'], 'section_id': 'verse',
               'revision': before['revision'], 'view': 'saved', 'lyrics': rows, 'include_timeline': True}
    invalid = {**request, 'lyrics': [dict(row) for row in rows]}
    invalid['lyrics'][1]['source_index'] = 0
    with pytest.raises(StudioError, match='original order'):
        await repair.command(invalid)
    assert document.read() == before
    value = await repair.command(request)
    assert [line['text'] for line in value['timeline']['lyrics'][:2]] == ['Changed pickup', 'New line']
    assert value['timeline']['lyrics'][1]['start'] == 4.25
    assert value['timeline']['lyrics'][-1]['start'] is None
    after = document.read()
    restored = document.change(after['revision'], action='undo')
    assert restored['value'] == before['value']


def test_unmapped_hole_is_never_bridged_even_when_endpoints_are_supported(tmp_path):
    _, job, _ = ready(tmp_path)
    job['mapping']['review'] = {'unmapped_ranges': [{'start': 5.1, 'end': 5.3}]}
    _, _, segments = section_grid(job, 'verse')
    assert at_time(5.2, segments) is None
    assert at_time(5, segments) is None  # The gap's start is not a valid onset.
    assert interval(4.5, 6, segments) is None
    assert model(job, 'verse')['suggestions'][0]['chord'] == 'Dm'
    with pytest.raises(StudioError, match='continuous'):
        apply(job, copy.deepcopy(job['song']), {'section_id': 'verse', 'chords': [{'chord': 'D', 'start': 4.5, 'end': 6}]})


@pytest.mark.parametrize('meter,pulse,pulses', [('3/4','written',3), ('6/8','dotted',2), ('6/8','written',6)])
def test_meter_and_pulse_derive_recording_coordinates(tmp_path, meter, pulse, pulses):
    _, job, _ = ready(tmp_path)
    job['song'].update(meter=meter, pulse=pulse)
    job['mapping']['anchors'] = [{'seconds': i*.7, 'section_id': sid, 'bar': j//pulses+1, 'beat': j%pulses+1}
        for i, (sid,j) in enumerate([(s,j) for s in ['intro','verse'] for j in range(pulses*2)]+[('end',0)])]
    _, count, segments = section_grid(job, 'verse')
    assert count == pulses
    t = at_position(.5/pulses, segments)
    assert t == pytest.approx((2*pulses+.5)*.7)
    assert at_time(t, segments) == pytest.approx(.5/pulses)


@pytest.mark.parametrize('rows', [
    [{'chord': 'D', 'start': None, 'end': 6}],
    [{'chord': 'D', 'start': 5, 'end': 4}],
    [{'chord': 'D', 'start': 3.5, 'end': 5}],
    [{'chord': 'D', 'start': 5, 'end': 20}],
    [{'chord': 'D', 'start': float('nan'), 'end': 6}],
    [{'chord': '?', 'start': 5, 'end': 6}],
    [{'chord': 'D', 'start': 4, 'end': 6}, {'chord': 'F', 'start': 5, 'end': 7}],
])
async def test_invalid_chart_never_mutates_song_or_evidence(tmp_path, rows):
    repair, job, document = ready(tmp_path)
    before = document.read()
    with pytest.raises(StudioError):
        await repair.command({'action': 'timing-repair-timeline-apply', 'id': job['id'], 'revision': before['revision'], 'section_id': 'verse', 'chords': rows})
    assert document.read() == before
    assert repair.read(job['id']) == job


async def test_human_chords_lyrics_apply_and_durable_undo(tmp_path):
    repair, job, document = ready(tmp_path)
    before = document.read()
    data = model(job, 'verse')
    data['chords'][1]['chord'] = 'D7'
    data['lyrics'][1]['start'] = 5.25
    await repair.command({'action': 'timing-repair-timeline-apply', 'id': job['id'], 'revision': before['revision'],
                          'section_id': 'verse', 'chords': data['chords'], 'lyrics': data['lyrics']})
    saved = document.read()['value']['songs'][0]
    verse = saved['arrangement']['sections'][1]
    assert [c['chord'] for c in verse['chords']] == ['A', 'D7', 'A']
    assert verse['lyrics'][1]['repair_position']['start'] == .625
    assert verse['lyrics'][2]['repair_position'] == {'start': None, 'end': None}
    assert [l['text'] for l in verse['lyrics']] == [l['text'] for l in job['song']['arrangement']['sections'][1]['lyrics']]
    assert saved['arrangement']['sections'][0] == job['song']['arrangement']['sections'][0]
    assert repair.read(job['id'])['sections'] == job['sections']
    assert model(repair.read(job['id']), 'verse')['chords'][1]['chord'] == 'D7'
    document.change(document.read()['revision'], action='undo')
    assert document.read()['value'] == before['value']
    with pytest.raises(EditConflict):
        await repair.command({'action': 'timing-repair-timeline-apply', 'id': job['id'], 'revision': document.read()['revision'], 'section_id': 'verse', 'chords': []})


async def test_save_can_return_canonical_timeline_without_waveform_reload(tmp_path):
    repair, job, document = ready(tmp_path)
    data = model(job, 'verse')
    result = await repair.command({'action': 'timing-repair-timeline-apply', 'id': job['id'],
        'revision': job['revision'], 'section_id': 'verse', 'chords': data['chords'],
        'lyrics': data['lyrics'], 'include_timeline': True})
    assert result['library']['revision'] == document.read()['revision']
    assert result['timeline'] == model(repair.read(job['id']), 'verse')
    assert result['timeline']['accepted'] == {'chords': True, 'lyrics': True}
    assert 'peaks' not in result['timeline'] and 'audio' not in result['timeline']


async def test_lane_acceptance_is_independent_and_old_evidence_cannot_overwrite_it(tmp_path):
    repair, job, document = ready(tmp_path)
    before = document.read()
    data = model(job, 'verse')
    data['lyrics'][1]['start'] = 5.25
    await repair.command({'action': 'timing-repair-timeline-apply', 'id': job['id'], 'revision': before['revision'], 'section_id': 'verse', 'lyrics': data['lyrics']})
    saved = document.read()['value']['songs'][0]
    assert saved['arrangement']['sections'][1]['chords'] == job['song']['arrangement']['sections'][1]['chords']
    assert model(repair.read(job['id']), 'verse')['chords'][1]['chord'] == 'Dm'
    with pytest.raises(StudioError, match='already been applied'):
        await repair.command({'action': 'timing-repair-review', 'id': job['id'], 'revision': document.read()['revision'], 'item': 'verse:lyric:1', 'choice': 'accept'})


async def test_stale_mapping_and_playback_lock_block_timeline_writes(tmp_path):
    repair, job, document = ready(tmp_path)
    before = document.read()
    repair.context = lambda song: {'anchors': []}
    with pytest.raises(EditConflict):
        await repair.command({'action': 'timing-repair-timeline', 'id': job['id'], 'revision': before['revision'],
                              'section_id': 'verse', 'view': 'preview'})
    repair.context = lambda song: job['mapping']
    def active(): raise StudioError('Stop playback', 409)
    repair.songs.studio._require_idle = active
    with pytest.raises(StudioError, match='Stop playback'):
        await repair.command({'action': 'timing-repair-timeline-apply', 'id': job['id'], 'revision': before['revision'], 'section_id': 'verse', 'chords': []})
    assert document.read() == before


async def test_waveform_uses_the_listening_audio_and_cached_clip(tmp_path, monkeypatch):
    repair, job, document = ready(tmp_path)
    repair.songs.reference = SimpleNamespace(store=SimpleNamespace(retain=lambda song: tmp_path, asset=lambda song: (tmp_path, {'decoded_duration_seconds': 10})))
    calls = []
    peak_reads = []
    def count_peaks(path):
        peak_reads.append(path)
        return peaks(path)
    async def excerpt(reference, path, start, end):
        calls.append((start,end))
        with wave.open(str(path), 'wb') as out:
            out.setparams((1, 2, 16000, 0, 'NONE', 'none'))
            out.writeframes(b'\x00\x40' * int((end-start)*16000))
    monkeypatch.setattr('studio.timing_repair.excerpt', excerpt)
    monkeypatch.setattr('studio.timing_timeline.peaks', count_peaks)
    payload = {'action': 'timing-repair-timeline', 'id': job['id'], 'revision': document.read()['revision'], 'section_id': 'verse'}
    a = await repair.command(payload)
    b = await repair.command(payload)
    assert a == b and len(calls) == 1
    assert len(peak_reads) == 1
    assert 0 < len(a['peaks']) <= 1800 and set(a['peaks']) == {.5}
    assert a['audio'].startswith('/api/timing-review-audio/')

    context = repair.context
    checked = []
    def check_context(song):
        checked.append(song['id'])
        return context(song)
    monkeypatch.setattr(repair, 'context', check_context)
    opened = await repair.command({
        'action': 'timing-repair-timeline-open', 'include_timeline': True,
        'song_id': job['song']['id'], 'section_id': 'verse', 'revision': payload['revision'],
    })
    assert opened == {'id': job['id'], 'status': 'ready', 'section_ids': ['verse'], 'timeline': a}
    assert checked == [job['song']['id']]
    assert len(peak_reads) == 1 and len(calls) == 1

    clip = next(repair.path(job['id']).glob('review-*.wav'))
    clip.with_suffix('.peaks-v1.json').write_text('{bad cache', encoding='utf-8')
    assert await repair.command(payload) == a
    assert len(peak_reads) == 2 and len(calls) == 1

    replacement = clip.with_suffix('.replacement')
    with wave.open(str(replacement), 'wb') as out:
        out.setparams((1, 2, 16000, 0, 'NONE', 'none'))
        out.writeframes(b'\x00\x20' * 16000)
    replacement.replace(clip)
    assert set((await repair.command(payload))['peaks']) == {.25}
    assert len(peak_reads) == 3 and len(calls) == 1


@pytest.mark.parametrize('lyrics', [[{'index': 0, 'start': 5}]*3, [{'index': 0, 'start': 5}], [{'index': i, 'start': 40} for i in range(3)]])
def test_lyric_identity_and_bounds_are_checked(tmp_path, lyrics):
    _, job, _ = ready(tmp_path)
    with pytest.raises(StudioError): apply(job, copy.deepcopy(job['song']), {'section_id': 'verse', 'lyrics': lyrics})


async def test_open_clean_section_without_research_and_reuse_session(tmp_path):
    repair, job, document = ready(tmp_path)
    # Intro has no warning, no lyrics, and no research job containing it.
    before = document.read()
    payload = {'action': 'timing-repair-timeline-open', 'song_id': job['song']['id'], 'section_id': 'intro', 'revision': before['revision']}
    opened = await repair.command(payload)
    assert opened['manual_timeline'] and opened['status'] == 'ready' and opened['sections'] == []
    assert not repair.tasks
    assert (await repair.command(payload))['id'] == opened['id']
    assert document.read() == before
    # Existing evidence is reused for another section.
    assert (await repair.command({**payload, 'section_id': 'verse'}))['id'] == job['id']


async def test_workbench_index_skips_unchanged_history_and_tracks_new_evidence(tmp_path, monkeypatch):
    from studio import timing_cache

    repair, job, document = ready(tmp_path)
    archived = {**job, 'id': 'b'*32, 'revision': 'old'}
    path = repair.path(archived['id']) / 'job.json'
    path.parent.mkdir()
    atomic_json(path, archived)
    payload = {'action': 'timing-repair-timeline-open', 'song_id': job['song']['id'],
               'section_id': 'verse', 'revision': document.read()['revision']}
    assert (await repair.command(payload))['id'] == job['id']

    reads = []
    read_json = timing_cache.read_json
    def track_reads(path):
        reads.append(path)
        return read_json(path)
    monkeypatch.setattr(timing_cache, 'read_json', track_reads)
    assert (await repair.command(payload))['id'] == job['id']
    assert path not in reads

    atomic_json(path, {**archived, 'revision': payload['revision']})
    assert (await repair.command(payload))['id'] == archived['id']
    assert path in reads
    atomic_json(path, {**archived, 'revision': payload['revision'], 'status': 'cancelled'})
    assert (await repair.command(payload))['id'] == job['id']

    (repair.root / 'job-index-v1.json').write_text('invalid index', encoding='utf-8')
    assert (await repair.command(payload))['id'] == job['id']


@pytest.mark.parametrize('lanes', [('chords',), ('lyrics',), ('chords', 'lyrics')])
async def test_acceptance_discards_unplaced_chords_in_this_section(tmp_path, lanes):
    repair, job, document = ready(tmp_path)
    original = {'chord': 'F', 'bar': None, 'beat': None, 'timing_basis': 'estimated', 'start_seconds': None}
    sections = job['song']['arrangement']['sections']
    sections[1]['chords'].append(original)
    sections[0].setdefault('chords', []).append(copy.deepcopy(original))
    updated = document.change(document.read()['revision'], {'version': 1, 'songs': [job['song']]})
    job['revision'] = updated['revision']; atomic_json(repair.path(job['id'])/'job.json', job)
    data = model(job, 'verse')
    assert data['chords'][-1]['preserved']
    data['chords'][1]['chord'] = 'D7'
    result = await repair.command({'action': 'timing-repair-timeline-apply', 'id': job['id'], 'revision': job['revision'],
        'section_id': 'verse', 'include_timeline': True, **{lane: data[lane] for lane in lanes}})
    saved = document.read()['value']['songs'][0]
    assert saved['arrangement']['sections'][0] == sections[0]
    verse = saved['arrangement']['sections'][1]
    assert [c['chord'] for c in verse['chords']] == (['A', 'D7', 'A'] if 'chords' in lanes else ['A'])
    assert [line['text'] for line in verse['lyrics']] == [line['text'] for line in sections[1]['lyrics']]
    assert result['timeline']['accepted'] == {lane: lane in lanes for lane in ('chords', 'lyrics')}
    assert all(not chord['preserved'] for chord in model(repair.read(job['id']), 'verse')['chords'])
    document.change(result['library']['revision'], action='undo')
    assert document.read()['value']['songs'][0] == job['song']


def test_lyrics_acceptance_keeps_a_previously_approved_chord_with_an_inferred_ending(tmp_path):
    _, job, _ = ready(tmp_path)
    job['sections'] = []
    song = job['song']
    section = song['arrangement']['sections'][1]
    section['chords'] = [
        {'chord': 'A', 'bar': 1, 'beat': 1, 'timing_basis': 'estimated'},
        {'chord': 'F', 'bar': 1, 'beat': 3, 'duration_beats': 12, 'timing_basis': 'estimated'},
    ]
    section['timing_acceptance'] = {'chords': {'snapshot': acceptance_snapshot(song, section, 'chords')}}
    data = model(job, 'verse')
    assert data['chords'][0]['end'] == 5 and data['chords'][1]['preserved']
    apply(job, song, {'section_id': 'verse', 'lyrics': data['lyrics']})
    assert lane_accepted(song, section, 'chords')
    assert [chord['chord'] for chord in section['chords']] == ['A']
    assert model(job, 'verse')['chords'][0]['end'] == 5


def test_preservation_cannot_bypass_validation_for_modified_unmapped_chord(tmp_path):
    _, job, _ = ready(tmp_path)
    job['song']['arrangement']['sections'][1]['chords'].append({'chord': 'F', 'bar': None, 'beat': None, 'timing_basis': 'estimated'})
    data = model(job, 'verse')
    data['chords'][-1]['start'] = 5
    with pytest.raises(StudioError, match='Place F'):
        apply(job, copy.deepcopy(job['song']), {'section_id': 'verse', 'chords': data['chords']})


async def test_timeline_open_rejects_stale_revision_and_missing_reference(tmp_path):
    repair, job, document = ready(tmp_path)
    payload = {'action': 'timing-repair-timeline-open', 'song_id': job['song']['id'], 'section_id': 'intro', 'revision': 'stale'}
    with pytest.raises(EditConflict): await repair.command(payload)
    def missing(song): raise StudioError('Prepare the retained reference timing map first.', 422)
    repair.context = missing
    with pytest.raises(StudioError, match='Prepare the retained'):
        await repair.command({**payload, 'revision': document.read()['revision']})


async def test_acceptance_survives_reopen_new_session_and_unrelated_save(tmp_path):
    repair, job, document = ready(tmp_path)
    data = model(job, 'verse')
    data['chords'][1]['chord'] = 'D7'
    data['lyrics'][1]['start'] = 5.25
    await repair.command({'action': 'timing-repair-timeline-apply', 'id': job['id'], 'revision': job['revision'],
                          'section_id': 'verse', 'chords': data['chords'], 'lyrics': data['lyrics']})
    saved = document.read()['value']['songs'][0]
    verse = saved['arrangement']['sections'][1]
    assert all(lane_accepted(saved, verse, kind) for kind in ('chords', 'lyrics'))
    assert verse['lyrics'][2]['timing_review']['status'] == 'unresolved'  # Owner acceptance is not a measurement.
    assert model(repair.read(job['id']), 'verse')['accepted'] == {'chords': True, 'lyrics': True}
    # A later save makes the old job stale. Reopening must use saved acceptance,
    # without needing that job's history or reviving its previous proposals.
    saved['title'] = 'Renamed after accepting'
    updated = document.change(document.read()['revision'], {'version': 1, 'songs': [saved]})
    opened = await repair.command({'action': 'timing-repair-timeline-open', 'song_id': saved['id'],
                                  'section_id': 'verse', 'revision': updated['revision']})
    reopened = model(repair.read(opened['id']), 'verse')
    assert reopened['accepted'] == {'chords': True, 'lyrics': True}
    assert reopened['chords'][1]['chord'] == 'D7' and reopened['lyrics'][1]['start'] == 5.25
    verse['lyrics'][0]['text'] = 'Edited since acceptance'
    assert not lane_accepted(saved, verse, 'lyrics') and lane_accepted(saved, verse, 'chords')
    verse['bars'] += 1
    assert not lane_accepted(saved, verse, 'chords')


def test_copy_pattern_exports_saved_relative_positions_and_counts_unplaced_rows(tmp_path):
    _, job, _ = ready(tmp_path)
    section = job['song']['arrangement']['sections'][0]
    section['chords'] = [{'chord': 'G', 'bar': 1, 'beat': 1},
                         {'chord': 'D', 'bar': 2, 'beat': 3},
                         {'chord': 'F', 'bar': None, 'beat': None}]
    before = copy.deepcopy(job)
    pattern = chord_pattern(job['song'], section)
    assert pattern['chords'] == [{'chord': 'G', 'from': 0, 'to': 1.5}, {'chord': 'D', 'from': 1.5, 'to': 2}]
    assert pattern['skipped'] == 1
    assert model(job, 'verse')['copy_sources'][0] == pattern
    assert job == before
