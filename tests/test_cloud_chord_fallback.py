import copy,importlib.util
from pathlib import Path
import pytest

def load(name):
    path=Path(__file__).parents[1]/'scripts'/name
    spec=importlib.util.spec_from_file_location(path.stem,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

def test_audio_identity_coverage_and_agreement_are_required():
    module=load('song_chord_fallback.py');manifest={'audio_sha256':'reference','decoded_duration_seconds':4}
    good={'version':module.VERSION,'reference_sha256':'reference','audio_sha256':'pcm','duration_seconds':4,
          'chord_segments':[{'start_time':0,'end_time':2,'chord':'C:maj','supported':True},{'start_time':2,'end_time':4,'chord':'G:maj','supported':True}],
          'quality':{'feature_agreement_fraction':.8}}
    assert module.validate(good,manifest,'pcm') is good
    for field,value in [('reference_sha256','other'),('duration_seconds',5),('audio_sha256','other')]:
        with pytest.raises(ValueError):module.validate({**good,field:value},manifest,'pcm')
    for change in ('gap','tail','agreement'):
        bad=copy.deepcopy(good)
        if change=='gap':bad['chord_segments'][1]['start_time']=2.5
        elif change=='tail':bad['chord_segments'][-1]['end_time']=3
        else:bad['chord_segments'][0].pop('supported')
        with pytest.raises(ValueError):module.validate(bad,manifest,'pcm')

def test_overlapping_repeat_cannot_count_as_two_verified_occurrences():
    module=load('song_lyric_repair.py')
    output={'line_alignments':[{'line_number':n,'start_seconds':t,'accepted':True} for n,t in [(1,10),(2,10),(3,15)]]}
    assert module.conflicts(output)=={1,2}


async def test_worker_upgrade_reuses_measured_audio_and_blocks_uncertain_cloud_receipt(tmp_path):
    import json
    from types import SimpleNamespace

    module = load('song_chord_fallback.py')
    manifest = {'audio_sha256':'ab'*32, 'decoded_duration_seconds':2}
    receipt_dir = tmp_path / manifest['audio_sha256'][:24] / 'cloud-chroma-v3'
    receipt_dir.mkdir(parents=True)
    state = {'status':'completed', 'audio_sha256':'pcm', 'response_id':'existing'}
    result = {'version':'cloud-chroma-v3', 'reference_sha256':manifest['audio_sha256'],
              'audio_sha256':'pcm', 'duration_seconds':2, 'chord_segments':[
                  {'start_time':0, 'end_time':2, 'chord':'C:maj', 'supported':True}]}
    (receipt_dir/'state.json').write_text(json.dumps(state))
    (receipt_dir/'result.json').write_text(json.dumps(result))
    runner = SimpleNamespace(save=lambda message: None)
    transport = SimpleNamespace(ROOT=tmp_path)
    cached = await module.analyse(runner,transport,None,manifest,[])
    assert cached == {'id':'existing', 'status':'succeeded', 'output':result}
    (receipt_dir/'state.json').write_text(json.dumps(dict(state,status='failed_or_uncertain')))
    with pytest.raises(ValueError, match='duplicate paid submission blocked'):
        await module.analyse(runner,transport,None,manifest,[])

def test_separate_sung_occurrences_are_not_merged():
    module=load('song_lyric_repair.py')
    rows=[{'line_number':i,'text':text,'start_seconds':t} for i,text,t in [(1,'There is music tonight',10),(2,'Music tonight',10.8),(3,'Music tonight',18)]]
    assert [[r['line_number'] for r in g] for g in module.occurrence_groups(rows,{1})]==[[1,2]]
    rows[1]['start_seconds']=9.98
    assert [[r['line_number'] for r in g] for g in module.occurrence_groups(rows,{1})]==[[1,2]]

def test_seconds_map_to_the_same_clock_used_for_playback():
    module=load('song_form_recovery.py')
    song={'arrangement':{'sections':[{'bars':4,'start_bar':1,'start_seconds':0,'end_seconds':8.4,
        'lyrics':[{'start_seconds':3.2}],'chords':[{'start_seconds':0},{'start_seconds':3.2}]}]}}
    module.clock_coordinates(song)
    s=song['arrangement']['sections'][0];r=s['lyrics'][0];c=s['chords'][1]
    assert (r['start_bar']-1+(r['start_beat']-1)/4)*2.1==pytest.approx(3.2)
    assert (c['bar']-1+(c['beat']-1)/4)*2.1==pytest.approx(3.2)


def test_chord_and_lyric_start_on_the_next_sections_first_beat():
    module = load("song_form_recovery.py")
    boundary = 31.78
    intro = {"bars": 18, "start_bar": 1, "start_seconds": 0, "end_seconds": boundary,
             "lyrics": [], "chords": []}
    lyric = {"start_seconds": boundary}
    chord = {"start_seconds": boundary, "end_seconds": 33}
    verse = {"bars": 17, "start_bar": 19, "start_seconds": boundary, "end_seconds": 61.76,
             "lyrics": [lyric], "chords": [chord]}
    module.clock_coordinates({"arrangement": {"sections": [intro, verse]}})
    assert (chord["bar"], chord["beat"]) == (1, 1)
    assert (lyric["start_bar"], lyric["start_beat"]) == (19, 1)
    assert chord["duration_beats"] > 0


def test_missing_downbeat_requires_supporting_beats():
    from studio.song_playability import grid_from
    structure={'downbeats':[0,2,4,8,10,12,14,16],
               'beats':[i*.5 for i in range(36)]}
    grid,quality=grid_from(structure,18,'4/4')
    assert grid==list(range(0,19,2))
    assert quality['recovered_downbeats_seconds']==[6]
    assert quality['measured_bar_intervals']==6
    with pytest.raises(ValueError):grid_from({**structure,'beats':[]},18,'4/4')
    with pytest.raises(ValueError):grid_from({**structure,'downbeats':[0,2,4,7.5,10,12,14,16]},18,'4/4')


def test_independent_transcript_recovers_unique_phrase_but_not_repeats():
    module=load('song_lyric_repair.py')
    output={'line_alignments':[{'line_number':1,'text':'a sung phrase','accepted':False}]}
    region={'status':'completed','start':20,'end':30,'response':{'words':[
        {'word':w,'start':i+1,'end':i+1.5} for i,w in enumerate(['a','sung','phrase'])]}}
    recovered=module.transcript_recovery(output,[region])['line_alignments'][0]
    assert recovered['accepted'] and recovered['start_seconds']==21
    assert recovered['end_seconds'] is None and not recovered['ending_measured']
    assert not output['line_alignments'][0]['accepted']
    assert not module.transcript_recovery(output,[region,{**region,'start':40,'end':50}])['line_alignments'][0]['accepted']


def test_labelled_slow_ending_preserves_observed_bars():
    from studio.song_playability import grid_from
    downbeats=[0,2,4,6,8,10,12,16,20]
    structure={'downbeats':downbeats,'beats':[], 'beat_positions':[]}
    for a,b in zip(downbeats,downbeats[1:]):
        structure['beats'].extend(a+(b-a)*i/4 for i in range(4))
        structure['beat_positions'].extend([1,2,3,4])
    grid,quality=grid_from(structure,24,'4/4')
    assert grid==downbeats+[24]
    assert quality['recovered_downbeats_seconds']==[]
    assert quality['estimated_tail_bars']==1


async def test_cached_provider_output_survives_expired_delivery_url(tmp_path,monkeypatch):
    import sys,json
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    if sys.platform=='win32':monkeypatch.setitem(sys.modules,'fcntl',SimpleNamespace())
    module=load('song_playability_trial.py')
    (tmp_path/'result-0.json').write_text(json.dumps({'downbeats':[1,2,3]}))
    session=MagicMock()
    session.__aenter__.return_value.get.side_effect=AssertionError('Cached output must not be downloaded again')
    monkeypatch.setattr(module.aiohttp,'ClientSession',lambda **kwargs:session)
    await module.collect_output('https://replicate.delivery/expired.json',tmp_path)
    assert json.loads((tmp_path/'result-0.json').read_text())=={'downbeats':[1,2,3]}
