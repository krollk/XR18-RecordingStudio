import copy

import pytest

from studio.edits import EditConflict
from studio.storage import StudioError, atomic_json
from studio.timing_review import overlay
from test_timing_repair import manager


async def test_apply_selected_review_across_sections_and_undo(tmp_path):
    repair, job, document = manager(tmp_path)
    chord_event = {'chord': 'C', 'bar': 1, 'beat': 1, 'duration_beats': 4,
                   'timing_basis': 'estimated', 'repair_position': {'start': 0, 'end': 1}}
    evidence = [
        {'section_id': 'intro', 'name': 'Intro', 'chords': {'events': [chord_event]}},
        {'section_id': 'verse', 'name': 'Verse 1', 'rows': job['rows']},
    ]
    job.update(version=2, sections=evidence)
    atomic_json(repair.path(job['id']) / 'job.json', job)
    before = document.read()

    async def command(action, **extra):
        return await repair.command({'action': f'timing-repair-{action}', 'id': job['id'],
                                     'revision': document.read()['revision'], **extra})

    lyric, chord, deferred, uncertain = 'verse:lyric:0', 'intro:chord:0', 'verse:lyric:1', 'verse:lyric:2'
    for item, choice in [(lyric, 'accept'), (chord, 'accept'), (deferred, 'defer'), (uncertain, 'defer')]:
        await command('review', item=item, choice=choice)
    with pytest.raises(StudioError, match='Uncertain changes'):
        await command('review', item=uncertain, choice='accept')
    assert document.read() == before
    assert repair.read(job['id'])['sections'] == evidence

    await command('apply-selected')
    after = document.read()
    expected = copy.deepcopy(before['value'])
    intro, verse = expected['songs'][0]['arrangement']['sections']
    intro['chords'] = [chord_event]
    proposed = job['rows'][0]
    verse['lyrics'][0].update(
        repair_position=proposed['repair_position'], start_seconds=proposed['start_seconds'],
        end_seconds=proposed['end_seconds'], timing_review={'status': 'proposed', 'accepted': True,
                                                          'reasons': [], 'job_id': job['id']},
    )
    assert after['value'] == expected
    updated = repair.read(job['id'])
    assert set(updated['applied']) == {lyric, chord}
    assert updated['choices'][deferred] == 'defer'
    assert updated['sections'] == evidence
    with pytest.raises(StudioError, match='Accept at least one change'):
        await command('apply-selected')

    await command('review', item=deferred, choice='accept')
    await command('apply-selected')
    assert set(repair.read(job['id'])['applied']) == {lyric, chord, deferred}
    document.change(document.read()['revision'], action='undo')
    assert document.read()['value'] == after['value']
    document.change(document.read()['revision'], action='undo')
    assert document.read()['value'] == before['value']
    with pytest.raises(EditConflict):
        await command('review', item=deferred, choice='defer')


def test_chord_overlay_retains_both_sides_and_unknown():
    unknown = {'chord': 'G', 'bar': None, 'beat': None}
    section = {'bars': 4, 'chords': [{'chord': 'F', 'bar': 1, 'beat': 1, 'duration_beats': 16}, unknown]}
    overlay(section, {'chord': 'C', 'bar': 2, 'beat': 1, 'repair_position': {'start': 1, 'end': 2}}, 4)
    assert [(c['chord'], c.get('repair_position')) for c in section['chords'][:3]] == [
        ('F', {'start': 0, 'end': 1}), ('C', {'start': 1, 'end': 2}), ('F', {'start': 2, 'end': 4}),
    ]
    assert section['chords'][3] == unknown
