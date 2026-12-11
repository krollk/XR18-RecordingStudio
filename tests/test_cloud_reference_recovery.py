import copy,importlib.util,json,os,shutil,sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch
import pytest

ROOT=Path(__file__).parents[1]

def module(tmp_path):
    for source,target in [('song_playability_trial.py','playability_trial.py'),('song_cloud_playability.py','cloud_playability.py')]:
        shutil.copy2(ROOT/'scripts'/source,tmp_path/target)
    shutil.copy2(ROOT/'scripts/song_lyric_repair.py',tmp_path/'song_lyric_repair.py')
    shutil.copy2(ROOT/'scripts/song_form_recovery.py',tmp_path/'song_form_recovery.py')
    spec=importlib.util.spec_from_file_location('cloud_reference_recovery',tmp_path/'cloud_playability.py')
    value=importlib.util.module_from_spec(spec)
    fake_lock = {'fcntl':SimpleNamespace()} if os.name != 'posix' else {}
    with patch.dict(sys.modules,fake_lock):
        spec.loader.exec_module(value)
    shutil.copy2(ROOT/'scripts/song_chord_fallback.py',tmp_path/'song_chord_fallback.py')
    value.transport.ROOT=tmp_path/'data';value.transport.ROOT.mkdir()
    return value


async def test_aborted_public_prediction_is_uncharged_and_each_attempt_is_idempotent(tmp_path,monkeypatch):
    worker=module(tmp_path);t=worker.transport
    t.save(t.ROOT/'chords-model.json',{'visibility':'public','latest_version':{'id':'version'}})
    budget={'limit_usd':5,'prior_guard_usd':4.8,'results':[]}
    reply={'id':'fixture','status':'aborted','metrics':None,'error':None}
    request=AsyncMock(return_value=reply);monkeypatch.setattr(t,'request',request)
    for attempt in (0,0,1,1):
        await t.predict(None,budget,'song','chords',{'audio':'fixture'},285,100,attempt=attempt)
    assert [call.args[1] for call in request.await_args_list]==['POST','GET','POST','GET']
    assert len(budget['results'])==2 and t.committed(budget)==4.8
    assert all(r['usage_estimate_usd']==0 and r['cost_guard_usd']==0 for r in budget['results'])
    with pytest.raises(ValueError,match='one bounded retry'):
        await t.predict(None,budget,'song','chords',{},285,100,attempt=2)


async def test_refreshed_upload_reuses_prediction_id_for_the_same_fingerprinted_audio(tmp_path,monkeypatch):
    worker=module(tmp_path);t=worker.transport
    t.save(t.ROOT/'chords-model.json',{'latest_version':{'id':'version'}})
    t.save(t.ROOT/'song'/'measurement-identity.json',{'audio_sha256':'same-recording'})
    budget={'limit_usd':5,'prior_guard_usd':0,'results':[]}
    request=AsyncMock(return_value={'id':'fixture','status':'aborted'})
    monkeypatch.setattr(t,'request',request)
    await t.predict(None,budget,'song','chords',{'audio':'old','vocabulary':'triads'},285,100)
    await t.predict(None,budget,'song','chords',{'audio':'refreshed','vocabulary':'triads'},285,100)
    assert [call.args[1] for call in request.await_args_list]==['POST','GET']
    with pytest.raises(ValueError,match='stage input changed'):
        await t.predict(None,budget,'song','chords',{'audio':'refreshed','vocabulary':'different'},285,100)


async def test_research_can_submit_above_trial_cap_and_reuses_saved_provider_id(tmp_path, monkeypatch):
    transport = module(tmp_path).transport
    path = transport.ROOT / 'budget.json'
    transport.save(path, {'limit_usd': 5, 'prior_guard_usd': 5, 'results': []})
    transport.save(transport.ROOT/'chords-model.json', {'latest_version': {'id': 'version'}})
    request = AsyncMock(return_value={'id':'fixture','status':'aborted'})
    monkeypatch.setattr(transport, 'request', request)
    inputs = {'audio':'fixture'}
    with pytest.raises(ValueError, match='Remaining shared budget'):
        await transport.predict(None, transport.ledger(), 'song', 'chords', inputs, 285, 100)
    await transport.predict(None, transport.ledger(uncapped=True), 'song', 'chords', inputs, 285, 100)
    await transport.predict(None, transport.ledger(), 'song', 'chords', inputs, 285, 100)
    assert [call.args[1] for call in request.await_args_list] == ['POST', 'GET']
    saved = json.loads(path.read_text())
    assert '_uncapped' not in saved
    assert saved['results'][0]['prediction_id'] == 'fixture'


async def test_retries_only_known_prestart_expiry_and_with_enough_time(tmp_path,monkeypatch):
    worker=module(tmp_path);t=worker.transport
    aborted={'status':'aborted','started_at':None}
    success={'status':'succeeded'}
    predict=AsyncMock(side_effect=[aborted,success]);monkeypatch.setattr(t,'predict',predict)
    logs=[];runner=SimpleNamespace(remaining=lambda:160,save=logs.append)
    assert await worker.measure(runner,None,{},'song','structure',{},285)==success
    assert predict.await_count==2 and predict.await_args.kwargs=={'attempt':1}
    predict.reset_mock(side_effect=True);predict.return_value=aborted
    runner.remaining=lambda:60
    await worker.measure(runner,None,{},'song','chords',{},285)
    assert predict.await_count==1
    predict.reset_mock();predict.return_value={'status':'canceled','started_at':'already-running'}
    runner.remaining=lambda:160
    await worker.measure(runner,None,{},'song','chords',{},285)
    assert predict.await_count==1


async def test_verified_retry_wins_over_aborted_primary_even_at_deadline(tmp_path, monkeypatch):
    worker = module(tmp_path)
    transport = worker.transport
    transport.save(transport.ROOT/'beatcheck-model.json', {'latest_version': {'id':'version'}})
    transport.save(transport.ROOT/'song'/'measurement-identity.json', {'audio_sha256':'fixture'})
    budget = {'limit_usd':5, 'prior_guard_usd':0, 'results':[]}
    request = AsyncMock(side_effect=[{'id':'original','status':'aborted'},
                                    {'id':'retry','status':'succeeded','output':'1\t1\n2\t2\n3\t1\n'}])
    monkeypatch.setattr(transport, 'request', request)
    inputs = {'audio':'original upload'}
    for attempt in (0, 1):
        await transport.predict(None,budget,'song','beatcheck',inputs,218,100,attempt=attempt)
    request.reset_mock(side_effect=True)
    runner = SimpleNamespace(remaining=lambda:3, save=lambda _: None)
    recovered = await worker.measure(runner,None,budget,'song','beatcheck',{'audio':None},218)
    assert recovered['id']=='retry' and recovered['selected_attempt']==1
    assert recovered['measurement']=={'beats':[1,2,3],'downbeats':[1,3],'beat_positions':[1,2,1]}
    request.assert_not_awaited()


@pytest.mark.parametrize('text', ['NaN\t1\n2\t2','2\t1\n1\t2','1\t0\n2\t1','1\t1\t0\n2\t2'])
def test_malformed_beat_tsv_is_not_accepted(tmp_path, text):
    worker = module(tmp_path)
    assert worker.transport.beat_tsv(text) is None


def test_plug_in_baby_outro_keeps_both_beat_disagreements_open(tmp_path):
    from studio.song_evidence_review import review_bars

    # Cached Beat This positions and All-In-One boundaries from the pinned Pi job.
    # The waveform supports a missed onset around 206.88 s. Incomplete coverage
    # in the second interval leaves both disputes visible alongside the grid.
    pairs = (
        (204.66, 1), (205.12, 2), (205.56, 3), (206.00, 4),
        (206.58, 1), (207.44, 1), (207.88, 2), (208.32, 1),
        (208.78, 2), (209.24, 1), (209.70, 1), (210.12, 1), (210.62, 1),
    )
    alternate = module(tmp_path).transport.beat_tsv('\n'.join(f'{seconds}\t{position}' for seconds, position in pairs))
    primary = {'downbeats':[204.71, 206.50, 208.30, 210.14, 212.32]}
    report = review_bars(primary, alternate, '4/4')

    assert report['status'] == 'disputed' and report['verified'] is False
    assert report['four_beat_intervals'] == 2
    assert report['disputed_intervals'] == [
        {'start':206.50, 'end':208.30, 'independent_beat_count':3},
        {'start':210.14, 'end':212.32, 'independent_beat_count':2},
    ]
    assert primary['downbeats'] == [204.71, 206.50, 208.30, 210.14, 212.32]


def test_plug_in_baby_outro_keeps_harmony_disputes_and_coverage_separate(tmp_path):
    from studio.song_evidence_review import reconcile_chords

    # Small excerpt from the two saved pitch-label streams on the checked audio.
    # The waveform has pitched content in both disputed spans, with unresolved quality.
    recording = 'ab2a36eebac3b45253c9e597c336c6116cc6fca1c2a044a566588bfdb502fa5f'
    first_gap = 205.4269387755102
    agreed_again = 207.51673469387757
    fade = 216.34031746031746

    def evidence(segments):
        return {'reference_sha256': recording, 'chord_segments':[
            {'start_time':start, 'end_time':end, 'chord':label} for start, end, label in segments]}

    cloud = evidence([(first_gap, agreed_again, 'N'), (agreed_again, fade, 'G:maj'),
                      (fade, 218.01215419501133, 'N')])
    local = evidence([(first_gap, 205.605, 'G:maj'), (205.605, 207.40, 'A5'),
                      (207.40, 218.0, 'G:maj')])
    reconciled = reconcile_chords(cloud, local)
    assert [(row['start_time'],row['end_time'],row['chord'],row['supported'])
            for row in reconciled['chord_segments']] == [
        (first_gap, 205.605, 'X', False), (205.605, 207.40, 'X', False),
        (207.40, agreed_again, 'X', False), (agreed_again, fade, 'G:maj', True),
        (fade, 218.0, 'X', False),
    ]
    assert reconciled['independently_verified'] is False
    gaps = module(tmp_path).chord_gaps(reconciled, 218.021)
    assert gaps[-2:] == [
        {'start_seconds':fade, 'end_seconds':218.0, 'reason':'uncertain harmony'},
        {'start_seconds':218.0, 'end_seconds':218.021, 'reason':'no measurement'},
    ]


async def test_legacy_delivery_requires_unambiguous_receipt(tmp_path, monkeypatch):
    transport = module(tmp_path).transport
    transport.save(transport.ROOT/'beatcheck-model.json', {'latest_version': {'id':'version'}})
    budget = {'limit_usd':5, 'prior_guard_usd':0, 'results':[]}
    url = 'https://replicate.delivery/example/measure.json'
    request = AsyncMock(side_effect=[{'id':'first','status':'aborted'},
                                    {'id':'second','status':'succeeded','output':{'file':url}}])
    monkeypatch.setattr(transport, 'request', request)
    monkeypatch.setattr(transport, 'collect_output', AsyncMock())
    inputs = {'audio':'fixture'}
    await transport.predict(None,budget,'song','beatcheck',inputs,218,100)
    with pytest.raises(ValueError, match='output unavailable'):
        await transport.predict(None,budget,'song','beatcheck',inputs,218,100,attempt=1)
    folder = transport.ROOT/'song'
    transport.save(folder/'beatcheck'/'file-0.json', {'beats':[1,2]})
    assert transport.cached_measurement(budget,'song','beatcheck',inputs)['id']=='second'
    budget['results'][0]['status']='processing'
    assert transport.cached_measurement(budget,'song','beatcheck',inputs) is None
    transport.save(folder/'beatcheck-retry1-artifacts'/'file-0.json', {'beats':[3,4]})
    assert transport.cached_measurement(budget,'song','beatcheck',inputs)['measurement']=={'beats':[3,4]}
    assert transport.cached_measurement(budget,'song','beatcheck',{'audio':'different'}) is None


def test_unaccepted_cloud_cue_is_labelled_and_never_promoted(tmp_path):
    worker=module(tmp_path)
    song={'arrangement':{'sections':[{'lyrics':[{'line_number':1,'text':'Fixture','start_seconds':None}]}]}}
    output={'line_alignments':[{'line_number':1,'text':'Fixture','accepted':False,'start_seconds':8,'end_seconds':9}]}
    report=worker.retain_lyric_measurements(song,output,20)
    row=song['arrangement']['sections'][0]['lyrics'][0]
    assert row['start_seconds']==8 and 'Unaccepted' in row['timing_origin']
    assert report[0]['status']!='audio_estimate' and output['line_alignments'][0]['accepted'] is False

def test_completed_cache_requires_identical_reference_and_source_text(tmp_path):
    worker=module(tmp_path)
    song={'title':'Fixture','arrangement':{'sections':[{'lyrics':[{'line_number':1,'text':'Source lyric'}]}]}}
    manifest={'audio_sha256':'one'}
    first=worker.completed_fingerprint(song,manifest)
    assert worker.completed_fingerprint(song,{'audio_sha256':'two'})!=first
    song['arrangement']['sections'][0]['lyrics'][0]['text']='Edited lyric'
    assert worker.completed_fingerprint(song,manifest)!=first

def test_invalid_chords_cannot_discard_a_valid_measured_section_grid(tmp_path):
    worker = module(tmp_path)
    song = {"id": "fixture", "title": "Fixture", "artist": "Fixture", "recording": "Fixture", "meter": "4/4",
            "arrangement": {"sections": [{"id": "intro", "name": "Intro", "lyrics": [], "chords": []}], "cues": []}}
    structure = {"downbeats": list(range(0, 18, 2))}
    chords = {"chord_segments": [{"chord": "C:maj", "start_time": 2, "end_time": 1}]}
    plan = {"sections": [{"id": "intro", "start_index": 0}]}
    updated, quality = worker.project_playback(song, structure, chords, {}, {"decoded_duration_seconds": 18}, plan)
    section = updated["arrangement"]["sections"][0]
    assert section["bars"] == 9 and not section["chords"]
    assert quality["chord_gaps_need_review"] and any("Chord projection" in issue for issue in quality["issues"])
    assert song["arrangement"]["sections"][0].get("bars") is None


def test_word_intervals_that_need_the_job_index_do_not_discard_the_chord_lane(tmp_path):
    worker = module(tmp_path)
    song = {'id':'fixture', 'title':'Fixture', 'artist':'Fixture', 'recording':'Fixture', 'meter':'4/4',
            'existing_metadata':'', 'arrangement':{'cues':[], 'sections':[{
                'id':'verse', 'name':'Verse', 'lyrics':[{'text':'Come back', 'line_number':1}], 'chords':[]}]}}
    structure = {'downbeats':list(range(0,18,2))}
    chords = {'chord_segments':[{'chord':'C:maj', 'start_time':2, 'end_time':3}]}
    plan = {'sections':[{'id':'verse', 'start_index':0}]}
    manifest = {'decoded_duration_seconds':18, 'audio_sha256':'recording'}
    decision = {'accepted':True, 'line_number':1, 'text':'Come back', 'start_seconds':4, 'end_seconds':5}
    lyrics = {'line_alignments':[decision]}
    baseline, _ = worker.project_playback(song,structure,chords,lyrics,manifest,plan)
    song['existing_metadata'] = 'x'*(256*1024-len(json.dumps(baseline).encode())-4)
    decision['word_timings'] = [{'text':'Come','start_seconds':4,'end_seconds':4.2},
                                {'text':'back','start_seconds':4.5,'end_seconds':5}]
    updated, _ = worker.project_playback(song,structure,chords,lyrics,manifest,plan)
    section = updated['arrangement']['sections'][0]
    assert [c['chord'] for c in section['chords']] == ['C']
    assert section['lyrics'][0]['word_timings'] == decision['word_timings']


def test_reference_cache_never_substitutes_a_different_song_or_audio(tmp_path):
    import hashlib
    worker=module(tmp_path);root=tmp_path/'jobs';prior=root/'first/reference';prior.mkdir(parents=True)
    data=b'fixture audio';(prior/'reference.webm').write_bytes(data)
    q={'audio_reference_url':'https://music.youtube.com/watch?v=wsrvmNtWU4E','title':'Fixture','artist':'Artist'}
    m={'url':'https://www.youtube.com/watch?v=wsrvmNtWU4E','selection':'user_url','requested_title':'Fixture','requested_artist':'Artist','audio_sha256':hashlib.sha256(data).hexdigest()}
    worker.transport.save(prior/'reference-manifest.json',m)
    assert not worker.seed_reference({**q,'artist':'Other'},root/'wrong/reference')
    assert worker.seed_reference(q,root/'matched/reference')
    assert (root/'matched/reference/reference.webm').read_bytes()==data
    (prior/'reference.webm').write_bytes(b'corrupt')
    (root/'matched/reference/reference.webm').write_bytes(b'corrupt')
    assert not worker.seed_reference(q,root/'corrupt/reference')


async def test_chord_queue_failure_preserves_measured_structure_and_lyrics(tmp_path,monkeypatch):
    from test_songs import source_map
    from studio.song_map import to_song
    worker=module(tmp_path);t=worker.transport
    budget={'limit_usd':5,'prior_guard_usd':0,'results':[]}
    monkeypatch.setattr(t,'ledger',lambda:budget)
    for kind in ('structure','chords'):t.save(t.ROOT/(kind+'-model.json'),{})
    slug='a'*24;folder=t.ROOT/slug
    structure={'downbeats':list(range(0,20,2)),'segments':[{'start':0,'end':4,'label':'intro'},{'start':4,'end':20,'label':'verse'}]}
    t.save(folder/'structure/result.json',structure)
    monkeypatch.setattr(t,'upload',AsyncMock(return_value={'urls':{'get':'fixture'}}))
    class Client:
        async def __aenter__(self):return None
        async def __aexit__(self,*args):pass
    monkeypatch.setattr(worker,'client',lambda **kwargs:Client())
    async def measure(runner,session,budget,slug,kind,inputs,duration):
        return {'id':kind,'status':'succeeded'} if kind=='structure' else {'id':kind,'status':'aborted','started_at':None,'error':None}
    monkeypatch.setattr(worker,'measure',measure)
    output={'id':'lyrics','line_alignments':[{'line_number':1,'text':'Fixture','accepted':True,'start_seconds':5,'end_seconds':6}]}
    monkeypatch.setattr('studio.song_cue.align_song',AsyncMock(return_value=output))
    source=source_map();source['song'].update(duration_seconds=20,bpm=120,time_signature='4/4',key='C major')
    source['sections'][0]['lyrics']=[{'line_number':1,'text':'Fixture','start_seconds':None,'end_seconds':None,'start_bar':None,'start_beat':None,'cue_bar':None}]
    song=to_song(source);song['cloud_form_required']=True
    song['arrangement']['sections'][0]['chords']=[{'chord':'C','bar':None,'beat':None}]
    logs=[];runner=SimpleNamespace(job={'results':[],'quality':{}},folder=tmp_path/'job',save=logs.append,remaining=lambda:100)
    manifest={'audio_sha256':'a'*64,'url':'fixture','decoded_duration_seconds':20,'selection':'user_url'}
    quality = await worker.analyse(runner,Path('fixture'),manifest,song)
    assert all(type(s['bars']) is int for s in song['arrangement']['sections']),logs
    assert sum(s['bars'] for s in song['arrangement']['sections'])==10
    assert [r['start_seconds'] for s in song['arrangement']['sections'] for r in s['lyrics']]==[5]
    assert runner.job['quality']['lyrics'][0]['status']=='audio_estimate'
    assert quality['playback_valid'] is True
    assert any('expired in the provider queue' in issue for issue in quality['issues'])
    assert (runner.folder/'music-cloud-measurements.json').exists()


async def test_structure_service_outage_keeps_independent_lyrics_and_chords(tmp_path,monkeypatch):
    from test_songs import source_map
    from studio.song_map import to_song
    worker=module(tmp_path);t=worker.transport
    budget={'limit_usd':5,'prior_guard_usd':0,'results':[]}
    monkeypatch.setattr(t,'ledger',lambda:budget)
    class Unavailable:
        async def __aenter__(self):raise TimeoutError('provider unavailable')
        async def __aexit__(self,*args):pass
    monkeypatch.setattr(worker,'client',lambda **kwargs:Unavailable())
    source=source_map();source['song'].update(duration_seconds=20,bpm=120,time_signature='4/4',key='C major')
    song=to_song(source)
    first=song['arrangement']['sections'][0]
    song['arrangement']['sections']=[{**first,'name':'Intro','bars':None,'start_seconds':0,'lyrics':[]},
                                       {**first,'id':'verse','name':'Verse','bars':None,'start_seconds':4,'lyrics':[]}]
    rows=[{'line_number':1,'text':'Accepted line'}, {'line_number':2,'text':'Unresolved line'}]
    song.update(unplaced_lyrics=rows,cloud_form_required=True,lyric_candidate_requires_audio_match=True)
    output={'id':'lyrics','line_alignments':[{**rows[0],'accepted':True,'start_seconds':5,'end_seconds':6},
                                           {**rows[1],'accepted':False,'start_seconds':7,'end_seconds':None}]}
    monkeypatch.setattr('studio.song_cue.align_song',AsyncMock(return_value=output))
    chords={'id':'local','output':{'chord_segments':[{'start_time':0,'end_time':20,'chord':'C:maj','supported':True}]}}
    fallback=AsyncMock(return_value=chords);canonical_helper=worker.helper
    monkeypatch.setattr(worker,'helper',lambda name:SimpleNamespace(analyse_local=fallback)
                        if name=='song_chord_fallback' else canonical_helper(name))
    logs=[];runner=SimpleNamespace(job={'results':[],'quality':{}},folder=tmp_path/'job',save=logs.append,remaining=lambda:100)
    manifest={'audio_sha256':'a'*64,'url':'fixture','decoded_duration_seconds':20,'selection':'user_url'}
    quality=await worker.analyse(runner,Path('fixture'),manifest,song)
    assert not song['arrangement']['sections'][0]['lyrics']
    assert song['arrangement']['sections'][1]['lyrics'][0]['start_seconds']==5
    assert song['unplaced_lyrics']==[rows[1]]
    assert quality['lyric_candidate_accepted'] is False
    assert quality['chord_analysis']['time_domain_events']==1
    assert quality['playback_valid'] is False
    assert fallback.await_args.args[-1]==[]
    assert (runner.folder/'music-chord-evidence.json').is_file()


async def test_retry_polls_only_transient_reads(tmp_path,monkeypatch):
    worker=module(tmp_path);t=worker.transport
    fetch=AsyncMock(side_effect=[TimeoutError(),t.ProviderHTTPError(503),{'status':'succeeded'}])
    monkeypatch.setattr(t,'request_once',fetch)
    monkeypatch.setattr(t.asyncio,'sleep',AsyncMock())
    assert (await t.request(None,'GET','/predictions/fixture'))['status']=='succeeded'
    assert fetch.await_count==3
    fetch.reset_mock();fetch.side_effect=TimeoutError()
    with pytest.raises(TimeoutError):await t.request(None,'POST','/predictions')
    assert fetch.await_count==1


def test_alternate_downbeats_cannot_hide_a_bad_section_boundary(tmp_path):
    worker=module(tmp_path)
    sections=[{'id':'intro','name':'Intro','start_seconds':0},{'id':'verse','name':'Verse','start_seconds':4.25}]
    song={'arrangement':{'sections':sections},'meter':'4/4'}
    structure, plan=worker.beat_based_form(song,{'downbeats':list(range(0,20,2))},20)
    assert [entry['start_index'] for entry in plan['sections']]==[0,2]
    assert structure['segments']==[]
    sections[1]['start_seconds']=4.65
    with pytest.raises(ValueError,match='differs from the alternate downbeats'):
        worker.beat_based_form(song,{'downbeats':list(range(0,20,2))},20)


async def test_hosted_disagreement_does_not_erase_section_measurement(tmp_path, monkeypatch):
    worker = module(tmp_path)
    manifest = {'audio_sha256':'same-recording', 'decoded_duration_seconds':2}
    local = {'id':'section', 'status':'succeeded', 'output':{
        'reference_sha256':'same-recording', 'chord_segments':[
            {'start_time':0, 'end_time':1, 'chord':'D:maj', 'supported':True},
            {'start_time':1, 'end_time':2, 'chord':'G:min', 'supported':False}]}}
    hosted = {'status':'succeeded', 'output':{'chord_segments':[
        {'start_time':0, 'end_time':2, 'chord':'A:maj'}]}}
    fallback = SimpleNamespace(analyse_local=AsyncMock(return_value=local))
    monkeypatch.setattr(worker, 'helper', lambda name: fallback)
    runner = SimpleNamespace(folder=tmp_path, save=lambda message: None)
    result = await worker.choose_chords(runner, Path('reference'), manifest, [0,1,2], hosted, [0])
    assert result == local
    assert worker.chord_gaps(result['output'], 2) == [
        {'start_seconds':1, 'end_seconds':2, 'reason':'uncertain harmony', 'candidate':'G:min'}]
    audit = json.loads((tmp_path/'music-chord-reconciliation.json').read_text())
    assert audit['first']['chord_segments'][0]['chord'] == 'A:maj'
    assert not audit['output']['chord_segments'][0]['supported']
    fallback.analyse_local.side_effect = ValueError('section worker unavailable')
    assert await worker.choose_chords(runner, Path('reference'), manifest, [], hosted) == hosted


async def test_corrected_cache_remeasures_only_the_chord_lane(tmp_path, monkeypatch):
    worker = module(tmp_path)
    manifest = {'audio_sha256':'a'*64, 'decoded_duration_seconds':18, 'url':'fixture'}
    section = {'id':'intro','name':'Intro','lyrics':[],'chords':[]}
    song = {'id':'cached','title':'Fixture','artist':'Fixture','recording':'Fixture','meter':'4/4',
            'arrangement':{'sections':[section],'cues':[]}}
    structure = {'downbeats':list(range(0,18,2))}
    plan = {'sections':[{'id':'intro','start_index':0}]}
    corrected, _ = worker.project_playback(song, structure, {'chord_segments':[]}, {}, manifest, plan)
    corrected['arrangement']['sections'][0]['lyrics'] = [{'text':'Corrected line','start_seconds':2.5}]
    cache = worker.transport.ROOT/manifest['audio_sha256'][:24]/'cue-verified-playable.json'
    worker.transport.save(cache, {'version':'accuracy-v4','audio_sha256':manifest['audio_sha256'],'song':corrected})
    worker.transport.job_budget = lambda runner: {}
    output = {'provider':'section analyser', 'source_url':None, 'chord_segments':[
        {'chord':'D:maj','supported':True,'start_time':0,'end_time':9},
        {'chord':'G:min','supported':False,'start_time':9,'end_time':18}]}
    local = AsyncMock(return_value={'output':output})
    monkeypatch.setattr(worker,'helper',lambda name:SimpleNamespace(analyse_local=local))
    runner = SimpleNamespace(folder=tmp_path,job={},save=lambda msg:None)
    quality = await worker.analyse(runner, Path('reference'), manifest, song)
    original = corrected['arrangement']['sections'][0]
    result = song['arrangement']['sections'][0]
    assert {k:v for k,v in result.items() if k!='chords'} == {k:v for k,v in original.items() if k!='chords'}
    assert [row['chord'] for row in result['chords']] == ['D', 'Gm']
    assert result['chords'][1]['timing_review']['status'] == 'unresolved'
    assert quality['chord_analysis']['unresolved_intervals'][0]['candidate']=='G:min'
    assert json.loads(cache.read_text())['song']==corrected
    assert local.await_args.args[-1] == [0]


async def test_draft_and_preview_place_uncertain_chords_on_the_same_beats(tmp_path, monkeypatch):
    from studio import chord_measurement, timing_repair
    from studio.song_reference_store import research_beat_anchors
    from studio.timing_timeline import model, research_preview

    worker = module(tmp_path)
    song = {'id':'test', 'title':'Test', 'artist':'Artist', 'recording':'Test', 'meter':'4/4', 'arrangement':{
        'sections':[{'id':sid,'name':sid,'chords':[],'lyrics':[]} for sid in ('intro','verse')], 'cues':[]}}
    plan = {'sections':[{'id':'intro','start_index':0},{'id':'verse','start_index':2}]}
    structure = {'downbeats':list(range(0,18,2)), 'beat_positions':[1,2,3,4]*9,
                 'beats':[bar+t for bar in range(0,18,2) for t in (0,.42,1.05,1.5)]}
    intervals = [{'chord':label,'start_time':a,'end_time':b,'supported':supported}
                 for label,a,b,supported in [('D:maj',0,.42,True),('G:min',.42,1.275,False),
                                             ('D5',1.275,2,True),('X',2,4,False)]]
    output = {'chord_segments':intervals,'beat_check':{}}
    draft, quality = worker.project_playback(song,structure,output,{}, {'decoded_duration_seconds':18},plan)
    intro = draft['arrangement']['sections'][0]
    assert [(c['chord'],c['beat']) for c in intro['chords']] == [('D',1),('Gm',2),('D5',pytest.approx(3.5))]
    assert intro['chords'][1]['duration_beats'] == pytest.approx(1.5)
    assert intro['chords'][1]['timing_review']['status'] == 'unresolved'
    anchors,_ = research_beat_anchors(draft['arrangement']['sections'],quality['beat_anchors'])
    mapping = {'anchors':anchors,'audio_sha256':'reference'}
    monkeypatch.setattr(chord_measurement,'measure_reference',AsyncMock(return_value=output))
    section = await timing_repair.research_chords(Path('ref'),draft,mapping,'intro',tmp_path)
    job = {'id':'test','song':draft,'section_ids':['intro'],'mapping':mapping,
           'sections':[{'section_id':'intro','chords':section}]}
    saved = model(job,'intro',saved_only=True)['chords']
    preview = research_preview(job,'intro')['chords']
    assert [(c['chord'],c['start'],c['end']) for c in saved] == [(c['chord'],c['start'],c['end']) for c in preview]
    assert saved[1]['note'] == preview[1]['note'] == intro['chords'][1]['timing_review']['reasons'][0]


async def test_review_uses_saved_beat_edits_only_for_matching_recording_and_form(tmp_path, monkeypatch):
    from studio.song_cloud import CloudAudioJobs
    from studio.song_playability import place_measured_chords
    from unittest.mock import Mock

    worker = module(tmp_path)
    song = {'id':'song','meter':'4/4','arrangement':{'sections':[{'id':'intro','bars':2,'chords':[]}]}}
    anchors = [{'section_id':'intro','bar':i//4+1,'beat':i%4+1,'seconds':t}
               for i,t in enumerate([.2,.7,1.1,1.7,2.2,2.7,3.2,3.7])]
    services = Mock()
    services.saved_song.return_value = {**song, 'audio_quality':{'source_manifest':{'audio_sha256':'recording'}}}
    services.timing_repair.context.return_value = {'anchors':anchors,'audio_sha256':'recording',
                                                   'review':{'unmapped_ranges':[{'start':2.2,'end':2.7}]}}
    mapping = CloudAudioJobs(tmp_path, services).review_chord_map(song)
    assert services.timing_repair.context.call_args.args[0]['audio_quality']
    (tmp_path/'review-chord-map.json').write_text(json.dumps(mapping))
    manifest = {'audio_sha256':'recording','decoded_duration_seconds':4.2}
    runner = SimpleNamespace(folder=tmp_path)
    assert not worker.matching_review_map(runner, manifest, [['intro',3]])
    assert not worker.matching_review_map(runner, {**manifest,'audio_sha256':'other'}, [['intro',2]])
    intervals = {'provider':'Pi','chord_segments':[
        {'chord':'D:maj','start_time':.7,'end_time':1.4,'supported':False},
        {'chord':'A:maj','start_time':2.2,'end_time':2.7,'supported':False}]}
    local = AsyncMock(return_value={'output':intervals})
    monkeypatch.setattr(worker, 'helper', lambda name:SimpleNamespace(analyse_local=local))
    await worker.analyse_private(runner, Path('reference'), manifest, song)
    assert local.call_args.args[-2:] == ([a['seconds'] for a in anchors]+[4.2],[.2])
    [row] = song['arrangement']['sections'][0]['chords']
    assert (row['bar'], row['beat']) == (1,2)
    assert row['duration_beats'] == pytest.approx(1.5)
    assert row['timing_review']['status'] == 'unresolved'
    sections = [{'id':'intro','bars':2,'chords':[]}]
    place_measured_chords(sections, intervals, 4.2, None, mapping)
    assert sections[0]['chords'] == [row]


async def test_both_entry_points_measure_the_same_audio_window(tmp_path, monkeypatch):
    import hashlib
    import math
    import struct
    import wave
    from studio import chord_measurement, timing_repair
    from studio.song_reference_store import research_beat_anchors

    pytest.importorskip('librosa')
    if shutil.which('ffmpeg') is None:
        pytest.skip('Audio parity needs FFmpeg')
    worker = module(tmp_path)
    monkeypatch.setattr(chord_measurement, 'PYTHON', Path(sys.executable))
    reference = tmp_path/'input.wav'
    rate = 22050
    with wave.open(str(reference), 'wb') as wav:
        wav.setparams((1,2,rate,0,'NONE',''))
        for root in [130.81,146.83,196.,130.81]:
            wav.writeframes(b''.join(struct.pack('<h', int(4500 * sum(
                math.sin(2*math.pi*root*ratio*i/rate) for ratio in (1,1.26,1.5))))
                for i in range(rate*2)))
    manifest = {'audio_sha256':hashlib.sha256(reference.read_bytes()).hexdigest(), 'decoded_duration_seconds':8}
    bars = [0.17,2.16,4.14,6.13,8]
    measured = [None, [2.16,2.6,3.12,3.7], None, None]
    plan = {'sections':[{'id':'intro','start_index':0}, {'id':'verse','start_index':2}]}
    beats, starts = worker.chord_measurement_grid(bars, measured, plan)
    sections = [{'id':'intro','bars':2,'start_seconds':bars[0],'end_seconds':bars[2]},
                {'id':'verse','bars':2,'start_seconds':bars[2],'end_seconds':bars[-1]}]
    anchors, _ = research_beat_anchors(sections, {'boundaries':bars,'bars':measured})
    assert beats == [a['seconds'] for a in anchors] + [8]
    assert starts == [0.17,4.14]
    runner = SimpleNamespace(folder=tmp_path, remaining=lambda:300, save=lambda message:None)
    whole = await worker.choose_chords(runner, reference, manifest, beats, None, starts)
    mapping = {'audio_sha256':manifest['audio_sha256'], 'anchors':anchors}
    excerpt = tmp_path/'section'
    await timing_repair.research_chords(reference, {'meter':'4/4','arrangement':{'sections':sections}},
                                        mapping, 'intro', excerpt)
    raw = json.loads((excerpt/'chords.json').read_text())
    rows = [e for e in whole['output']['chord_segments'] if bars[0]<=e['start_time']<bars[2]]
    assert len(rows) == len(raw['chord_segments']) and any(e['supported'] for e in rows)
    for a, b in zip(rows, raw['chord_segments']):
        assert (a['chord'],a['supported'],a['quality_unresolved']) == (b['chord'],b['supported'],b['quality_unresolved'])
        assert a['start_time'] == pytest.approx(b['start_time']+bars[0], abs=.0002)
        assert a['end_time'] == pytest.approx(b['end_time']+bars[0], abs=.0002)
