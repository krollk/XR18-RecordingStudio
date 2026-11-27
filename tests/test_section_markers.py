import copy

import pytest

from studio import reference_alignment as alignment, reference_verification as verification
from studio.edits import EditConflict
from studio.section_markers import project
from studio.service import Studio
from studio.storage import StudioError
from studio.timing_timeline import model
from test_edited_reference import dense
from test_songs import song


def fixture_chart():
    value = song()
    intro, verse, chorus = value['arrangement']['sections'][:3]
    value['arrangement']['sections'] = [intro, verse, chorus]
    intro['bars'], verse['bars'], chorus['bars'] = 31, 8, 4
    base = {'bar': 30, 'beat': 3, 'start_seconds': 0, 'chord': 'Am', 'timing_basis': 'transcription',
            'source_url': 'https://example.org/chart', 'duration_beats': 5}
    intro['chords'] = [base, {**base, 'chord': 'D', 'bar': 31, 'beat': 4, 'duration_beats': None}]
    intro['lyrics'] = [{'text': 'Repeat', 'start_bar': 31, 'start_beat': 2.5},
                      {'text': 'Unplaced', 'start_seconds': 1, 'repair_position': {'start': None, 'end': None}}]
    verse['lyrics'] = [{'text': 'Repeat', 'repair_position': {'start': -.125, 'end': .75}},
                      {'text': 'Verse line', 'start_bar': 32, 'start_beat': 4, 'start_seconds': 0}]
    value['arrangement']['cues'] = [{'id': 'custom', 'section_id': 'intro', 'bar': 31, 'text': 'Hit'}]
    return value


def test_chart_move_preserves_fractional_regions_repeated_text_custom_cues_and_rest():
    value = fixture_chart()
    original = copy.deepcopy(value)
    moved, _, changes, _ = project(value, {}, None, {'verse': 31})
    intro, verse, chorus = moved['arrangement']['sections']
    assert value == original
    assert (intro['bars'], verse['bars']) == (30, 9)
    assert chorus == original['arrangement']['sections'][2]
    assert intro['chords'][0]['repair_position'] == {'start': 29.5, 'end': 30}
    assert [(c['chord'], c['repair_position']) for c in verse['chords']] == [
        ('Am', {'start': 0, 'end': .75}), ('D', {'start': .75, 'end': 1})]
    assert all(c['source_url'] for c in verse['chords'])
    assert [(r['text'], r['repair_position']['start']) for r in verse['lyrics']] == [
        ('Repeat', .375), ('Repeat', .875), ('Verse line', 1.75)]
    assert verse['lyrics'][1]['repair_position']['end'] == 1.75
    assert moved['arrangement']['cues'][0] == {**value['arrangement']['cues'][0], 'section_id': 'verse', 'bar': 1}
    assert any(c['label'] == 'Unplaced' and c['start'] is None for c in changes)
    assert project(value, {}, None, {'verse': 32})[0] == value
    restored = project(moved, {}, None, {'verse': 32})[0]
    assert [c['chord'] for c in restored['arrangement']['sections'][0]['chords']] == ['Am', 'D']
    assert restored['arrangement']['sections'][0]['chords'][0]['duration_beats'] == 5


def test_multiple_boundaries_keep_the_same_clock_for_timestamp_only_and_unknown_rows():
    value = fixture_chart()
    intro, verse, chorus = value['arrangement']['sections']
    chorus.update(bpm=None, meter=None)
    value['first_downbeat_seconds'] = 0
    intro['lyrics'] = [{'text': 'Time only', 'start_seconds': 30.25 * 4 * 60/value['bpm']},
                      {'text': 'Unknown'}]
    intro['chords'] = [{'chord':'E', 'start_seconds':30.5 * 4 * 60/value['bpm'],
                        'duration_beats':1, 'timing_basis':'estimated'}]
    draft, _, _, _ = project(value, {}, None, {'verse':31,'bridge':39})
    moved = draft['arrangement']['sections']
    assert [s['bars'] for s in moved] == [30,8,5]
    assert moved[0]['lyrics'][0]['text'] == 'Unknown'
    assert moved[0]['lyrics'][0]['repair_position']['start'] is None
    assert moved[1]['lyrics'][0]['repair_position']['start'] == pytest.approx(.25)
    assert moved[1]['chords'][0]['repair_position']['start'] == pytest.approx(.5)
    assert moved[1]['chords'][0]['timing_basis'] == 'estimated'
    assert intro['lyrics'][0]['start_seconds'] == moved[1]['lyrics'][0]['start_seconds']


def test_pickup_sustain_and_unplaced_follow_existing_positions():
    value = fixture_chart()
    value['arrangement']['sections'][1]['lyrics'][0]['repair_position'] = {'start': -1.125, 'end': .5}
    moved = project(value, {}, None, {'verse': 31})[0]
    line = next(r for r in moved['arrangement']['sections'][1]['lyrics'] if r.get('repair_position',{}).get('start') == -.125)
    assert line['text'] == 'Repeat'
    for moves in ({'verse': 1}, {'intro': 2}, {'bridge': 39}, {'verse': 40}, {'verse': 31.5}):
        with pytest.raises(StudioError):
            project(value, {}, None, moves)


async def setup_command(studio, song_id):
    send = studio.songs.command
    snapshot = await send({'action': 'reference-marker-snapshot', 'song_id': song_id})
    return send, {'song_id': song_id, 'revision': snapshot['revision'],
                  'status_revision': snapshot['reference']['status_revision']}


async def test_reference_save_reopen_timeline_and_undo(config, fake_engine):
    studio, store, value, _, mapping, saved = dense(config, fake_engine)
    send, ids = await setup_command(studio, value['id'])
    cmd = {**ids, 'moves': {'verse': 2}}
    preview = await send({**cmd, 'action': 'reference-marker-preview'})
    assert studio.songs.saved_song(value['id']) == value
    response = await send({**cmd, 'action': 'reference-marker-save'})
    changed = response['songs'][0]
    assert preview['song']['arrangement'] == changed['arrangement']
    actual = store.status(changed)
    assert [a['seconds'] for a in actual['anchors']] == [a['seconds'] for a in mapping['anchors']]
    assert actual['anchors'][4] == dict(mapping['anchors'][4], bar=1, section_id='verse')
    assert alignment.load(store, changed, actual)[0] == saved
    assert verification.status(store, changed, actual)['sections'] == ['chorus']
    clock = alignment.adjusted(actual, saved, changed['bpm'])
    old_clock = alignment.adjusted(mapping, saved, value['bpm'])
    for chart, grid in [(value, old_clock), (changed, clock)]:
        lane = model({'song': chart, 'mapping': grid, 'section_ids': ['verse']}, 'verse', saved_only=True)
        assert lane['lyrics'][0]['start'] == pytest.approx(old_clock['anchors'][9]['seconds'])
    with pytest.raises(EditConflict):
        await send({**cmd, 'action': 'reference-marker-save'})
    undone = await send({'action': 'undo', 'revision': response['revision']})
    assert undone['songs'][0] == value
    assert store.status(value)['anchors'] == mapping['anchors']
    redone = await send({'action': 'redo', 'revision': undone['revision']})
    assert redone['songs'][0] == changed
    history = await send({'action':'version-list','song_id':value['id']})
    checkpoint = next(v for v in history['versions'] if v.get('reason') == 'Before moving section markers')
    restore = {'song_id':value['id'], 'version_id':checkpoint['id'], 'revision':redone['revision']}
    details = await send({**restore,'action':'version-preview'})
    result = await send({**restore,'action':'version-restore','basis':details['basis']})
    recovered = result['songs'][0]
    assert recovered['arrangement'] == value['arrangement']
    assert store.status(recovered)['anchors'] == mapping['anchors']
    assert alignment.load(store,recovered,mapping)[0] == saved
    assert verification.status(store,recovered,mapping)['sections'] == ['intro','verse','chorus']


async def test_failing_journal_leaves_baseline_and_sidecars(config, fake_engine, monkeypatch):
    studio, store, value, _, raw, saved = dense(config, fake_engine)
    send, ids = await setup_command(studio, value['id'])
    def fail(*args, **kwargs):
        raise OSError('interrupted')
    monkeypatch.setattr(studio.songs.document, 'change', fail)
    with pytest.raises(StudioError, match='journal'):
        await send({**ids, 'action':'reference-marker-save', 'moves':{'verse':2}})
    assert studio.songs.saved_song(value['id']) == value
    assert store.status(value)['anchors'] == raw['anchors']
    assert alignment.load(store,value,raw)[0] == saved


async def test_grid_can_be_prepared_and_calibrated_while_idle(config, fake_engine):
    from test_song_reference_store import fixture
    studio = Studio(config, fake_engine)
    value, raw, _ = fixture(studio)
    studio.songs.reference.store.retain(value)
    studio.songs.save({'songs':[value], 'revision':studio.songs.read()['revision']})
    send, ids = await setup_command(studio,value['id'])
    info = await send({**ids, 'action':'reference-marker-prepare-grid'})
    assert info['anchors'] and 'Estimated BPM' in info['review']['summary']
    current = dict(ids,status_revision=info['status_revision'])
    saved = {'bpm': value['bpm']*1.1,'offset_seconds': .35}
    info = await send({**current, 'action':'reference-marker-calibrate','alignment':saved})
    assert info['alignment']==saved and info['anchors'][0]['seconds']==.35
    assert studio.state=='idle' and not fake_engine.calls
    with pytest.raises(EditConflict):
        await send({**current,'action':'reference-marker-calibrate','alignment':saved})


async def test_missing_beat_blocks_crossing_but_allows_other_boundary(config, fake_engine):
    studio, _, value, _, raw, saved = dense(config, fake_engine)
    partial = copy.deepcopy(raw)
    del partial['anchors'][15]
    with pytest.raises(StudioError,match='Missing reference beats'):
        project(value,partial,saved,{'chorus':4})
    assert project(value,partial,saved,{'verse':2})[0]['arrangement']['sections'][0]['bars']==1


async def test_chart_audition_uses_bounded_unsaved_plan(config, fake_engine):
    studio = Studio(config, fake_engine)
    value = fixture_chart()
    studio.songs.save({'songs':[value],'revision':studio.songs.read()['revision']})
    studio.engine_status['song_audition_ranges']=True
    send, ids = await setup_command(studio,value['id'])
    result = await send({**ids,'action':'reference-marker-audition','moves':{'verse':31},
                         'section_id':'verse','options':{'voice':False}})
    entry=studio.songs.prepared[result['token']]
    assert entry['timeline']['audition_range']==[30,32]
    assert entry['timeline']['stop_at_end'] and entry['timeline']['count_in']==0
    assert entry['timeline']['cues'][0]['section_id']=='verse'
    assert entry['song']['arrangement']['sections'][0]['bars']==30
    assert studio.songs.saved_song(value['id'])==value
