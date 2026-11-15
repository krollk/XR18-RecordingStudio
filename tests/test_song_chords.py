import copy
import pytest
from studio.song_map import to_song, validate_shape
from studio.songs import check_record
from studio.storage import StudioError
from test_songs import source_map


def chord(**extra):
    return dict(chord='E', bar=1, beat=1, start_seconds=None, timing_basis='estimated', source_url='https://example.com/chart', duration_beats=None, **extra)


def test_chords_survive_conversion_and_old_maps_still_import():
    value = source_map()
    value['sections'][0]['chords'] = [chord()]
    result = check_record(to_song(value, allow_legacy_lyrics=False))
    assert result['arrangement']['sections'][0]['chords'] == [chord()]
    assert result['source_map'] == value
    without_duration = copy.deepcopy(value)
    del without_duration['sections'][0]['chords'][0]['duration_beats']
    assert check_record(to_song(without_duration))
    with pytest.raises(StudioError):
        to_song(without_duration, allow_legacy_lyrics=False)
    legacy = copy.deepcopy(value)
    del legacy['sections'][0]['chords']
    assert check_record(to_song(legacy))
    with pytest.raises(StudioError):
        to_song(legacy, allow_legacy_lyrics=False)


@pytest.mark.parametrize('update', [{'bar':0}, {'beat':float('nan')}, {'beat':0}, {'chord':''}, {'timing_basis':'audio_verified'}, {'duration_beats':-1}])
def test_invalid_chord_events_do_not_reach_saved_library(update):
    value = source_map()
    value['sections'][0]['chords'] = [chord() | update]
    with pytest.raises(StudioError):
        check_record(to_song(value))
