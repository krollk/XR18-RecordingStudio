import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('quality', Path(__file__).parents[1]/'scripts/check_replicate_short.py')
quality = importlib.util.module_from_spec(spec); spec.loader.exec_module(quality)


def test_missing_or_disagreeing_lyric_cue_cannot_pass():
    expected = ['one', 'two', 'three', 'four', 'five', 'six']
    info = {'transcript': ' '.join(expected), 'complete_line_ids': list(range(6)),
            'word_line_ids': list(range(6))}
    words = [{'word': w, 'start': 2+i*3, 'end': 3+i*3, 'probability': .9} for i,w in enumerate(expected)]
    assert quality.lyrics(info, words, words)['passed']
    assert not quality.lyrics(info, words, words[:-1])['passed']
    changed = [dict(w) for w in words]; changed[2]['start'] += .6
    assert not quality.lyrics(info, words, changed)['passed']
    changed[2]['start'] = 1
    with pytest.raises(ValueError, match='out of order'): quality.lyrics(info, words, changed)


def test_chord_change_tolerance_and_missing_segments():
    first = {'chord_segments': [{'chord': chord, 'start_time': i*8, 'end_time': (i+1)*8}
                                for i,chord in enumerate(['E','D','A','E','D'])]}
    shifted = {'chord_segments': [{'chord': r['chord'], 'start_time': max(0,r['start_time']-5),
                                   'end_time': r['end_time']-5} for r in first['chord_segments']]}
    shifted['chord_segments'][-1]['end_time'] = 40
    assert quality.chords(first,shifted)['passed']
    shifted['chord_segments'][2]['start_time'] += .5
    assert not quality.chords(first,shifted)['passed']
    with pytest.raises(ValueError, match='Missing'): quality.chords(first,{'chord_segments':[]})


def test_added_context_keeps_same_timing_tolerance():
    words = [{'word': w, 'start': 32+i*3, 'end': 33+i*3, 'probability': .9}
             for i,w in enumerate(['one','two','three','four','five','six'])]
    info = {'transcript':'one two three four five six','complete_line_ids':list(range(6)),
            'word_line_ids':list(range(6)), 'duration_seconds':70}
    assert quality.lyrics(info,words,words)['passed']
    changed=[dict(w) for w in words]; changed[-1]['start'] += .51
    assert not quality.lyrics(info,words,changed)['passed']
