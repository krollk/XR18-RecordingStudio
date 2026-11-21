import pytest
from studio.song_evidence_review import reconcile_chords
from studio.song_evidence_review import review_bars
from studio.song_evidence_review import inferred_meter


def test_meter_requires_sustained_ordered_four_beat_evidence():
    assert inferred_meter({'beat_positions':[1,2,3,4]*12})=='4/4'
    assert inferred_meter({'beat_positions':[1,2,3]*16}) is None
    assert inferred_meter({'beat_positions':[1,3,2,4]*12}) is None
    assert inferred_meter({'beat_positions':[1,2,3,4]}) is None


def test_bar_disagreement_is_not_silently_recounted():
    structure={'downbeats':[0,2,6]}
    report=review_bars(structure,{'beats':[i*.5 for i in range(12)]})
    assert report['status']=='disputed' and not report['verified']
    assert report['disputed_intervals']==[{'start':2,'end':6,'independent_beat_count':8}]
    assert structure['downbeats']==[0,2,6]


@pytest.mark.parametrize('meter,count', [('3/4',3),('6/8',2),('6/8',6),('4/4',4)])
def test_meter_and_phase_are_independent_evidence(meter,count):
    structure={'downbeats':[0,2,4,6]}
    alternate={'beats':[2*i/count for i in range(3*count)],'downbeats':[0,2,4,6]}
    assert review_bars(structure,alternate,meter)['status']=='model_agreement'
    alternate['downbeats']=[.4,2.4,4.4,6.4]
    report=review_bars(structure,alternate,meter)
    assert report['status']=='disputed'
    assert report['disputed_intervals']==[]
    assert report['downbeat_phase']['disputed_seconds']==[2,4,6]


def test_power_chord_survives_playback_mapping():
    from studio.song_playability import chord_symbol
    assert chord_symbol('C5')=='C5'
    assert chord_symbol('X') is None


def evidence(label,supported=True,sha='same'):
    return {'reference_sha256':sha,'chord_segments':[{'start_time':0,'end_time':2,
            'chord':label,'supported':supported}]}


def test_missing_third_is_not_promoted_to_major():
    row=reconcile_chords(evidence('C:maj'),evidence('C5'))['chord_segments'][0]
    assert row['chord']=='C5' and row['quality_unresolved']


def test_disagreement_and_unsupported_spans_stay_explicit():
    for other in (evidence('C:min'),evidence('C:maj',False),evidence('G5')):
        row=reconcile_chords(evidence('C:maj'),other)['chord_segments'][0]
        assert row['chord']=='X' and not row['supported']


def test_matching_chords_remain_estimates_and_identity_is_required():
    row=reconcile_chords(evidence('C:min'),evidence('C:min'))['chord_segments'][0]
    assert row['chord']=='C:min' and not row['independently_verified']
    with pytest.raises(ValueError):reconcile_chords(evidence('C:maj'),evidence('C:maj',sha='other'))
