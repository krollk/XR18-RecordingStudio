import pytest
from scripts.song_audio_ctc import encode_lines

LABELS=('-', '|', *'ABCDEFGHIJKLMNOPQRSTUVWXYZ', "'")

def test_acoustic_tokens_preserve_repeated_lines_and_word_offsets():
    tokens,ranges=encode_lines(['Hold the note', 'Hold the note'],LABELS)
    chars=''.join(LABELS[t] for t in tokens)
    assert chars=='HOLD|THE|NOTE|HOLD|THE|NOTE'
    assert ranges==[(0,13,4),(14,27,4)]


def test_empty_acoustic_text_is_not_a_timing_measurement():
    with pytest.raises(ValueError,match='Empty'):
        encode_lines(['...'],LABELS)
