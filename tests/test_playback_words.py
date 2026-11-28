import copy
import json

from studio.playback_words import WordArchives, project_words


def recording(tmp_path):
    sha = 'a' * 64
    section = {'id': 's', 'bars': 2, 'meter': '4/4', 'lyrics': [
        {'text': 'Stay here', 'start_seconds': 1.0, 'line_number': 1},
        {'text': 'Stay here', 'start_seconds': 4.0, 'line_number': 2}]}
    song = {'id': 'song', 'meter': '4/4', 'audio_quality': {'source_manifest': {'audio_sha256': sha}},
            'arrangement': {'sections': [section], 'cues': []}}
    mapping = {'audio_sha256': sha, 'anchors': [
        {'seconds': t, 'section_id': 's', 'bar': i//4+1, 'beat': i%4+1}
        for i, t in enumerate([0, 1, 1.4, 2.1, 3, 4, 5, 6])]}
    job = tmp_path/'song-cloud-jobs'/'job'
    (job/'reference').mkdir(parents=True)
    (job/'reference'/'reference-manifest.json').write_text(json.dumps({'audio_sha256': sha}))
    words = [{'text': 'Stay', 'start': 1, 'end': 1.3}, {'text': 'here', 'start': 1.5, 'end': 2.1},
             {'text': 'Stay', 'start': 4, 'end': 4.8}, {'text': 'here', 'start': 5, 'end': 6}]
    rows = [{'line_number': i+1, 'structural_checks_passed': True,
             'start_seconds': words[2*i]['start'], 'end_seconds': words[2*i+1]['end']} for i in range(2)]
    decisions = [{**row, 'accepted': True, 'text': 'Stay here'} for row in rows]
    evidence = {'output': {'line_alignments': decisions}, 'evidence': [
        {'kind': 'full', 'quality': {'lines': rows}, 'response': {'words': words}},
        {'kind': 'window', 'start': .5, 'end': 7, 'quality': {'lines': rows},
         'response': {'words': [{**w, 'start': w['start']-.5, 'end': w['end']-.5} for w in words]}}]}
    (job/'music-cue-alignment.json').write_text(json.dumps(evidence))
    return song, mapping


def test_reuse_matching_occurrence_on_recorded_beats_without_editing_song(tmp_path):
    song, mapping = recording(tmp_path)
    original = copy.deepcopy(song)
    archive = WordArchives(tmp_path)
    lines = project_words(song, mapping, archive)['sections'][0]['lyrics']
    assert lines[0]['word_timings'][0]['start'] == .25
    assert lines[1]['word_timings'][0]['start'] == 1.25
    assert song == original
    song['arrangement']['sections'][0]['lyrics'][0]['text'] = 'Changed here'
    song['arrangement']['sections'][0]['lyrics'][1]['repair_position'] = {'start': 0, 'end': None}
    assert all('word_timings' not in l for l in project_words(song, mapping, archive)['sections'][0]['lyrics'])


def test_foreign_recording_and_unmapped_audio_do_not_get_word_anchors(tmp_path):
    song, mapping = recording(tmp_path)
    archive = WordArchives(tmp_path)
    mapping['review'] = {'unmapped_ranges': [{'start': 1.1, 'end': 1.2}]}
    lines = project_words(song, mapping, archive)['sections'][0]['lyrics']
    assert 'word_timings' not in lines[0]
    assert lines[1].get('word_timings')
    song['audio_quality']['source_manifest']['audio_sha256'] = 'b' * 64
    assert not any(row.get('word_timings') for row in project_words(song, mapping, archive)['sections'][0]['lyrics'])


def test_research_line_onset_still_matches_on_an_uneven_recording_grid(tmp_path):
    from scripts.song_form_recovery import clock_coordinates
    song, mapping = recording(tmp_path)
    section = song['arrangement']['sections'][0]
    section.update(start_bar=1, start_seconds=0, end_seconds=10, chords=[])
    clock_coordinates(song)
    line = section['lyrics'][0]
    assert line['start_beat'] == 1.8
    assert project_words(song, mapping, WordArchives(tmp_path))['sections'][0]['lyrics'][0]['word_timings'][0]['start'] == .25
    line['start_beat'] = 4
    assert 'word_timings' not in project_words(song, mapping, WordArchives(tmp_path))['sections'][0]['lyrics'][0]


def test_seconds_only_chord_uses_same_recording_beats_as_its_word(tmp_path):
    song, mapping = recording(tmp_path)
    chord = {'chord': 'Dm', 'start_seconds': 1.2, 'bar': None, 'beat': None}
    saved = {'chord': 'G', 'bar': 1, 'beat': 3, 'start_seconds': 1.19}
    song['arrangement']['sections'][0]['chords'] = [chord, saved]
    projected = project_words(song, mapping, WordArchives(tmp_path))['sections'][0]['chords']
    assert projected[0]['bar'] == 1 and projected[0]['beat'] == 2.5
    assert chord['bar'] is None and projected[1] == saved


def test_archived_transcript_region_can_supply_an_exact_occurrence(tmp_path):
    song, mapping = recording(tmp_path)
    folder = tmp_path/'song-cloud-jobs'/'job'
    (folder/'music-cue-alignment.json').unlink()
    (folder/'music-lyric-independent-repair.json').write_text(json.dumps({'regions': [{
        'status': 'completed', 'start': 3.5, 'end': 6, 'response': {'words': [
            {'word': 'Stay', 'start': .5, 'end': 1.2}, {'word': 'here', 'start': 1.5, 'end': 2}]}}]}))
    lines = project_words(song, mapping, WordArchives(tmp_path))['sections'][0]['lyrics']
    assert 'word_timings' not in lines[0]
    assert lines[1]['word_timings'][0]['start_seconds'] == 4


def test_two_saved_lines_cannot_claim_one_archived_occurrence(tmp_path):
    song, mapping = recording(tmp_path)
    lines = song['arrangement']['sections'][0]['lyrics']
    lines.insert(0, {**lines[0], 'start_seconds': 1.09})
    result = project_words(song, mapping, WordArchives(tmp_path))['sections'][0]['lyrics']
    assert [bool(row.get('word_timings')) for row in result] == [False, True, True]


def test_old_full_song_transcript_can_be_reused_without_a_cue_report(tmp_path):
    song, mapping = recording(tmp_path)
    folder = tmp_path/'song-cloud-jobs'/'job'
    (folder/'music-cue-alignment.json').unlink()
    report = {'manifest': {'audio_sha256': mapping['audio_sha256']}, 'lyrics': {'words': [
        {'type': 'word', 'text': 'Stay', 'start': 4, 'end': 4.8},
        {'type': 'word', 'text': 'here', 'start': 5, 'end': 6}]}}
    (folder/'music-playability-evidence.json').write_text(json.dumps(report))
    lines = project_words(song, mapping, WordArchives(tmp_path))['sections'][0]['lyrics']
    assert 'word_timings' not in lines[0]
    assert lines[1]['word_timings'][0]['start'] == 1.25
