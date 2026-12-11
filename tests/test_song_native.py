import importlib.util
import json
from pathlib import Path
from unittest.mock import AsyncMock
import pytest

def module(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).parents[1]/'scripts'/f'{name}.py')
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value

native = module('song_native_audio')
worker = module('song_cloud_runner')
research = module('song_native_research')

def runner(folder):
    (folder/'job.json').write_text(json.dumps({'results':[], 'budget':{
        'id':'test', 'limit_usd':5, 'compute_reserve_usd':.72}}))
    return worker.Runner('test-key-not-secret', folder)

async def test_native_ambiguous_post_keeps_budget_and_is_not_replayed(tmp_path):
    job = runner(tmp_path)
    job.request = AsyncMock(side_effect=ValueError('timeout'))
    with pytest.raises(ValueError, match='timeout'):
        await native.native_request(job,'audio','gpt-audio-1.5',4.114,'/chat/completions',{})
    assert job.job['results'][0]['cost_guard_usd'] == 4.114
    with pytest.raises(ValueError, match='automatically repeated'):
        await native.native_request(job,'audio','gpt-audio-1.5',4.114,'/chat/completions',{})
    with pytest.raises(ValueError, match='Remaining budget'):
        await native.native_request(job,'next','gpt-audio-1.5',4.114,'/chat/completions',{})
    assert job.request.await_count == 1

async def test_native_cached_success_and_usage_accounting(tmp_path):
    job = runner(tmp_path)
    response = {'usage':{'prompt_tokens':1200, 'completion_tokens':100,
        'prompt_tokens_details':{'audio_tokens':1000}}}
    job.request = AsyncMock(return_value=response)
    await native.native_request(job,'audio','gpt-audio-1.5',4.114,'/chat/completions',{})
    assert job.job['results'][0]['usage_priced_usd'] == pytest.approx(.0335)
    assert await native.native_request(job,'audio','gpt-audio-1.5',4.114,'/chat/completions',{}) == response
    assert job.request.await_count == 1

def test_shifted_crops_cannot_pass_with_inconsistent_or_missing_timings():
    rows = [{'text':f'phrase {i}', 'chord':c, 'start':i*3+8,'end':i*3+10}
            for i,c in enumerate(['E','D','A'])]
    a = dict(lyrics=rows,chords=rows,offset_seconds=30,duration_seconds=40)
    b = dict(lyrics=[{**r,'start':r['start']-5} for r in rows],
             chords=[{**r,'start':r['start']-5} for r in rows],offset_seconds=35,duration_seconds=40)
    assert native.compare(a,b)['consistency_passed']
    b['chords'][1]['start'] += 2
    assert not native.compare(a,b)['consistency_passed']
    b['chords'] = []
    assert not native.compare(a,b)['consistency_passed']

async def test_research_requires_discovery_but_not_legacy_agent(config, monkeypatch):
    from studio.ai_settings import AISettings
    from studio.storage import StudioError
    models = AsyncMock(side_effect=StudioError('Audio model unavailable', 502))
    monkeypatch.setattr('studio.ai_settings.openai_request', models)
    monkeypatch.setattr('studio.ai_settings.music_reachable', AsyncMock(return_value=True))
    manager = AISettings(config)
    result = await manager.research_ready('test-key')
    assert result == {'available':False,'message':'Audio model unavailable'}
    assert not (await manager.research_ready('test-key'))['available']
    assert models.await_count == 2

async def test_single_workflow_keeps_partial_research_when_cloud_lyrics_fail(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    from test_cloud_reference_recovery import module as installed_playability
    from test_songs import source_map
    from studio.song_map import to_song
    job = runner(tmp_path)
    job.job['id']='fixture-job'
    job.job['query'] = {'title':'Fixture','artist':'Artist','recording':'Original album release'}
    song = to_song(source_map())
    # The controller now owns a shared ledger. Keep this failure-path fixture
    # isolated from the production ledger and all source-provider calls.
    worker=installed_playability(tmp_path)
    worker.transport.save(worker.transport.ROOT/'budget.json',{'limit_usd':5,'prior_guard_usd':0,'results':[]})
    monkeypatch.setattr(worker,'acquire',lambda:SimpleNamespace(close=lambda:None))
    monkeypatch.setattr(research,'load_playability',lambda:worker)
    monkeypatch.setitem(sys.modules,'studio.song_reconcile_metadata',SimpleNamespace(run=AsyncMock()))
    monkeypatch.setattr(research,'discover',AsyncMock(return_value={'song':song}))
    monkeypatch.setattr(research,'find_audio',AsyncMock(return_value=(tmp_path/'reference.webm',{'decoded_duration_seconds':120})))
    monkeypatch.setattr(research,'cloud_lyrics',AsyncMock(side_effect=ValueError('Cloud lyric service unavailable.')))
    audio = SimpleNamespace(save=native.save,listen=AsyncMock(),transcribe=AsyncMock(),
                            native_request=AsyncMock(return_value={'status':'failed'}))
    await research.run(job,audio)
    assert job.job['status']=='incomplete'
    assert job.job['quality']['all_timings_verified'] is False
    assert 'Cloud lyric service unavailable.' in job.job['quality']['issues']
    audio.listen.assert_not_called()
    audio.transcribe.assert_not_called()
    assert (tmp_path/'draft.json').exists()


async def test_private_audio_never_reaches_discovery_or_cloud(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from test_cloud_reference_recovery import module as installed_playability
    job = runner(tmp_path)
    job.job.update(id='fixture-job',mode='research',enforce_spend_cap=False,
                   query={'title':'Fixture','artist':'Artist','recording':'Supplied audio file',
                          'upload_id':'a'*32,'allow_cloud_audio':False})
    manifest = {'audio_sha256':'a'*64,'decoded_duration_seconds':20,'selection':'user_file'}
    playback = installed_playability(tmp_path)
    monkeypatch.setattr(playback,'acquire',lambda:SimpleNamespace(close=lambda:None))
    monkeypatch.setattr(playback,'analyse_private',AsyncMock(return_value={'methods':['Pi harmony']}))
    monkeypatch.setattr(research,'load_playability',lambda:playback)
    monkeypatch.setattr(research,'uploaded_reference',lambda current:(tmp_path/'reference.webm',manifest))
    monkeypatch.setattr(research,'discover',AsyncMock(side_effect=AssertionError('Private metadata went to the cloud')))
    monkeypatch.setattr(research,'cloud_lyrics',AsyncMock(side_effect=AssertionError('Private audio went to the cloud')))
    await research.run(job,SimpleNamespace(save=native.save,native_request=AsyncMock()))
    research.discover.assert_not_awaited()
    research.cloud_lyrics.assert_not_awaited()
    playback.analyse_private.assert_awaited_once()
    assert job.job['status']=='incomplete'
    assert job.job['quality']['routines']['bars']['status']=='unavailable'


async def test_resume_uses_saved_crosscheck_without_paid_work(tmp_path, monkeypatch):
    import hashlib
    from types import SimpleNamespace
    from test_cloud_reference_recovery import module as installed_playability
    from test_songs import source_map
    from studio.song_map import to_song

    job = runner(tmp_path)
    reference = tmp_path/'reference/reference.webm'
    reference.parent.mkdir()
    reference.write_bytes(b'exact recording')
    sha = hashlib.sha256(reference.read_bytes()).hexdigest()
    manifest = {'audio_sha256':sha,'url':'fixture','decoded_duration_seconds':4}
    song = to_song(source_map())
    song['meter']='4/4'
    sections=song['arrangement']['sections']
    sections[0]['bars']=8
    job.job.update(id='fixture-job',mode='research',enforce_spend_cap=False,
        query={'title':'Fixture','artist':'Artist','recording':'Original album release'},song=song,
        quality={'playback_valid':True,'source_manifest':manifest,'chord_gaps_need_review':True,
                 'independent_bar_check':{'status':'unavailable'},'issues':['Cloud beatcheck was aborted.']})
    playback = installed_playability(tmp_path)
    monkeypatch.setattr(playback,'acquire',lambda:SimpleNamespace(close=lambda:None))
    monkeypatch.setattr(research,'load_playability',lambda:playback)
    monkeypatch.setattr(research,'discover',AsyncMock(side_effect=AssertionError('Resume called discovery')))
    monkeypatch.setattr(playback.transport,'cached_measurement',lambda *args: {
        'id':'retry','selected_attempt':1,'measurement':{'beats':[i*.5 for i in range(8)],'downbeats':[0,2,4]}})
    native.save(tmp_path/'music-playability-evidence.json',{'manifest':manifest,'structure':{'downbeats':[0,2,4]}})
    outgoing=AsyncMock(side_effect=AssertionError('Resume called a provider'))
    await research.run(job,SimpleNamespace(save=native.save,native_request=outgoing))
    outgoing.assert_not_awaited()
    research.discover.assert_not_awaited()
    assert job.job['status']=='incomplete' and sections[0]['bars']==8
    assert job.job['quality']['independent_bar_check']['status']=='model_agreement'
    assert job.job['quality']['independent_bar_check']['cached_recovery']

def test_unmatched_lyrics_keep_text_and_matched_rows_clear_stale_playback_coordinates():
    song = {'arrangement':{'sections':[{'lyrics':[
        {'id':'one','text':'Test words','start_seconds':20,'start_bar':5,'start_beat':1},
        {'id':'two','text':'Missing words','start_seconds':30,'start_bar':7,'start_beat':1}]}]}}
    result=research.apply_lyric_evidence(song,{'words':[{'word':'Test','start':2,'end':2.4},
        {'word':'words','start':2.5,'end':3}]},{'lyrics':[{'text':'Test words','start':2.1}]},10)
    rows=song['arrangement']['sections'][0]['lyrics']
    assert rows[0]['start_seconds']==2 and rows[0]['start_bar'] is None
    assert rows[1]['text']=='Missing words' and rows[1]['start_seconds']==30
    assert [r['status'] for r in result]==['audio_estimate','needs_review']

async def test_new_research_keeps_legacy_pilot_separate(tmp_path,monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from studio.song_cloud import CloudAudioJobs
    jobs=CloudAudioJobs(tmp_path)
    old='e4f174a5-32d1-41ad-b376-a8e353b4db1e'
    folder=jobs.folder(old); folder.mkdir(parents=True)
    budget={'id':'sympathy-5usd-20261112','limit_usd':5,'compute_reserve_usd':.72}
    (folder/'job.json').write_text(json.dumps({'id':old,'mode':'cloud-timing','status':'failed','results':[],'budget':budget}))
    (jobs.root/'budget-sympathy-5usd-20261112.json').write_text(json.dumps({'job_id':old,'limit_usd':5}))
    monkeypatch.setattr('studio.song_cloud.RUNNER',SimpleNamespace(is_file=lambda:True,stat=lambda:SimpleNamespace(st_uid=0,st_mode=0o644)))
    jobs._run=AsyncMock()
    result=await jobs.start('test-key',{'mode':'research','job_id':'00000000-0000-0000-0000-000000000001',
        'title':'Sympathy for the Devil','artist':'The Rolling Stones','recording':''})
    await asyncio.gather(*jobs.tasks.values())
    assert result['id']=='00000000-0000-0000-0000-000000000001' and result['mode']=='research'
    assert result['enforce_spend_cap'] is False
    assert 'previous_job_id' not in result and 'use_saved_research' not in result
    assert json.loads((folder/'job.json').read_text())['budget'] == budget


async def test_uncapped_native_research_keeps_usage_and_uncertain_submission_guards(tmp_path):
    job = runner(tmp_path)
    job.job['enforce_spend_cap'] = False
    response = {'usage':{'input_tokens':100, 'output_tokens':100}, 'output':[]}
    job.request = AsyncMock(side_effect=[ValueError('timeout'), response])
    with pytest.raises(ValueError, match='timeout'):
        await native.native_request(job,'discovery','gpt-6-luna',6,'/responses',{})
    with pytest.raises(ValueError, match='automatically repeated'):
        await native.native_request(job,'discovery','gpt-6-luna',6,'/responses',{})
    assert await native.native_request(job,'new-discovery','gpt-6-luna',6,'/responses',{}) == response
    assert job.job['results'][-1]['usage_priced_usd'] > 0
    assert job.request.await_count == 2
