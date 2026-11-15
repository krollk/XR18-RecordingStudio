import pytest
from scripts.song_audio_separation import windows


@pytest.mark.parametrize('frames', [1,299,300,301,997])
def test_checkpoint_cores_cover_each_frame_once_with_bounded_context(frames):
    plan=windows(frames,rate=10,core=30,context=4)
    assert [frame for w in plan for frame in range(w['start'],w['end'])] == list(range(frames))
    for w in plan:
        assert 0<=w['left']<=w['start']<w['end']<=w['right']<=frames
        assert w['start']-w['left']<=40 and w['right']-w['end']<=40
        assert w['right']-w['left']<=380


@pytest.mark.parametrize('frames', [0,-1])
def test_empty_or_negative_audio_is_rejected(frames):
    with pytest.raises(ValueError): windows(frames)
