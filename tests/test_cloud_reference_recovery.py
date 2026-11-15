import copy,importlib.util,json,os,shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest

pytestmark=pytest.mark.skipif(os.name!='posix',reason='Pi worker uses Unix file locks')
ROOT=Path(__file__).parents[1]

def module(tmp_path):
    for source,target in [('song_playability_trial.py','playability_trial.py'),('song_cloud_playability.py','cloud_playability.py')]:
        shutil.copy2(ROOT/'scripts'/source,tmp_path/target)
    shutil.copy2(ROOT/'scripts/song_lyric_repair.py',tmp_path/'song_lyric_repair.py')
    shutil.copy2(ROOT/'scripts/song_form_recovery.py',tmp_path/'song_form_recovery.py')
    spec=importlib.util.spec_from_file_location('cloud_reference_recovery',tmp_path/'cloud_playability.py')
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value)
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


async def test_retries_only_known_prestart_expiry_and_with_enough_time(tmp_path,monkeypatch):
    worker=module(tmp_path);t=worker.transport
    aborted={'status':'aborted','started_at':None}
    success={'status':'succeeded'}
    predict=AsyncMock(side_effect=[aborted,success]);monkeypatch.setattr(t,'predict',predict)
    logs=[];runner=SimpleNamespace(remaining=lambda:160,save=logs.append)
    assert await worker.measure(runner,None,{},'song','structure',{},285)==success
    assert predict.await_count==2 and predict.await_args.kwargs=={'attempt':1}
    predict.reset_mock(side_effect=True);predict.return_value=aborted
    runner.remaining=lambda:40
    await worker.measure(runner,None,{},'song','chords',{},285)
    assert predict.await_count==1
    predict.reset_mock();predict.return_value={'status':'canceled','started_at':'already-running'}
    runner.remaining=lambda:160
    await worker.measure(runner,None,{},'song','chords',{},285)
    assert predict.await_count==1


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
    with pytest.raises(ValueError,match='expired in the provider queue'):
        await worker.analyse(runner,Path('fixture'),manifest,song)
    assert all(type(s['bars']) is int for s in song['arrangement']['sections']),logs
    assert sum(s['bars'] for s in song['arrangement']['sections'])==10
    assert [r['start_seconds'] for s in song['arrangement']['sections'] for r in s['lyrics']]==[5]
    assert runner.job['quality']['lyrics'][0]['status']=='audio_estimate'
    assert runner.job['quality']['playback_valid'] is False
    assert runner.job['quality']['source_chords']==[[{'chord':'C','bar':None,'beat':None}]]
    assert (runner.folder/'music-cloud-measurements.json').exists()
