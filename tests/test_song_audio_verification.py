"""Reject the failure modes observed during real album-audio verification."""
import copy

import pytest

from scripts.verify_song_audio import (
    check_identity, compare_onsets, transcription_anchors, vocal_regions, youtube_id,
)


def segment(start, text='Hold the note'):
    return {'text': text, 'words': [{'word': word, 'start': start+i*.3,
                                   'end': start+(i+1)*.3, 'probability': .9}
                                  for i, word in enumerate(text.split())]}


def example():
    rows = [{'line_number': 1, 'text': 'Hold the note', 'start_seconds': 9}]
    passes = {name: {'segments': [segment(start)]} for name, start in
              [('medium_vocals', 10), ('medium_mix', 10.1), ('small_vocals', 10.2)]}
    anchors = [{'first_word_start': 10.1, 'matched_fraction': 1}]
    return rows, passes, anchors


@pytest.mark.parametrize('change', [
    {'album': 'Live'}, {'artist': 'Another band'}, {'channel_id': 'unofficial'},
    {'duration': 244}, {'is_live': True}, {'duration': float('nan')},
])
def test_rejects_wrong_reference(change):
    info = {'id': '69YERtGeX6A', 'track': 'Caroline', 'artist': 'Status Quo',
            'album': 'Hello', 'channel_id': 'official', 'duration': 259}
    info.update(change)
    with pytest.raises(ValueError, match='metadata mismatch'):
        check_identity(info, video='69YERtGeX6A', title='Caroline', artist='Status Quo',
                       album='Hello!', channel='official', duration=256)


def test_agreement_does_not_claim_all_timings_verified():
    rows, passes, anchors = example()
    result = compare_onsets(rows, passes, anchors, 100)
    assert result['corroborated_onsets'] == 1
    assert result['median_delta_seconds'] == 1.1
    assert result['all_timings_verified'] is False
    changed = copy.deepcopy(rows)
    changed[0]['start_seconds'] = 70  # Existing cue must not pull the measurement towards it.
    other = compare_onsets(changed, passes, anchors, 100)
    assert other['lines'][0]['measured_start_estimate'] == result['lines'][0]['measured_start_estimate']
    assert other['corroborated_onsets'] == 1


def test_zero_duration_and_missing_transcribed_onsets_need_review():
    rows, passes, anchors = example()
    passes['medium_vocals']['segments'][0]['words'][0]['end'] = 10
    assert compare_onsets(rows, passes, anchors, 100)['needs_review'] == [1]
    rows, passes, anchors = example()
    anchors[0]['first_word_start'] = None
    assert compare_onsets(rows, passes, anchors, 100)['needs_review'] == [1]


def test_disagreement_and_missing_lines_never_pass():
    rows, passes, anchors = example()
    passes['small_vocals']['segments'][0] = segment(15)
    assert compare_onsets(rows, passes, anchors, 100)['needs_review'] == [1]
    passes['small_vocals']['segments'] = []
    with pytest.raises(ValueError, match='every lyric line'):
        compare_onsets(rows, passes, anchors, 100)


def test_repeated_chorus_and_instrumental_gap_use_audio_anchors():
    lines = ['Hold the note', 'Wake up now', 'Hold the note']
    transcription = {'segments': [segment(10), segment(13, lines[1]), segment(40)]}
    anchors = transcription_anchors(lines, transcription)
    assert [a['first_word_start'] for a in anchors] == [10, 13, 40]
    regions = vocal_regions(anchors, 60)
    assert [(r['first'], r['last']) for r in regions] == [(0, 1), (2, 2)]
    assert regions[1]['start'] == 37


def test_word_stretched_across_instrumental_break_is_not_an_anchor():
    lines = ['Hold the note', 'Wake up now']
    last = segment(40, lines[1])
    last['words'][0].update(start=20, end=40.3)
    anchors = transcription_anchors(lines, {'segments': [segment(10), last]})
    assert anchors[1]['first_word_start'] is None
    assert anchors[1]['start'] == 40.3
    assert len(vocal_regions(anchors, 60)) == 2


@pytest.mark.parametrize('url', ['http://youtube.com/watch?v=69YERtGeX6A',
                                'https://localhost/watch?v=69YERtGeX6A',
                                'https://youtube.com.evil.example/watch?v=69YERtGeX6A',
                                'https://user:pass@youtube.com/watch?v=69YERtGeX6A'])
def test_rejects_non_public_source_urls(url):
    with pytest.raises(ValueError):
        youtube_id(url)


def test_pipeline_releases_stage_processes_and_preserves_failure(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    from scripts import song_audio_worker as worker
    monkeypatch.setattr(worker.sys, 'argv', ['worker', 'all', str(tmp_path)])
    calls = []
    def run(command):
        calls.append(command)
        failed = command[-2] == 'measure'
        if failed:
            worker.write(tmp_path/'worker-progress.json', {'stage':'failed', 'error':'specific measurement failure'})
        return SimpleNamespace(returncode=9 if failed else 0)
    monkeypatch.setattr(worker.subprocess, 'run', run)
    with pytest.raises(SystemExit) as stopped:
        worker.main()
    assert stopped.value.code == 9
    assert [command[-2] for command in calls] == ['prepare', 'separate', 'measure']
    assert all(command[1:3] == ['-m', 'scripts.song_audio_worker'] for command in calls)
    assert json.loads((tmp_path/'worker-progress.json').read_text())['error'] == 'specific measurement failure'
