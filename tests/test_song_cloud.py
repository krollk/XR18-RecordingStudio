import importlib.util
import json
from pathlib import Path
from unittest.mock import AsyncMock
import uuid

import pytest
from aiohttp.test_utils import TestClient, TestServer

from studio.ai_settings import SETTINGS
from studio.song_cloud import CloudAudioJobs
from studio.storage import StudioError, atomic_json
from studio.web import create_app

spec = importlib.util.spec_from_file_location('cloud_runner', Path(__file__).parents[1] / 'scripts/song_cloud_runner.py')
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)
flow_spec = importlib.util.spec_from_file_location('cloud_workflow', Path(__file__).parents[1] / 'scripts/song_cloud_workflow.py')
workflow = importlib.util.module_from_spec(flow_spec)
flow_spec.loader.exec_module(workflow)


async def test_cloud_start_requires_credential_session(config, fake_engine):
    app = create_app(config, fake_engine)
    async with TestClient(TestServer(app)) as client:
        start = AsyncMock()
        app[SETTINGS].cloud_jobs.start = start
        response = await client.post('/api/openai/cloud-start', json={'mode': 'preflight'}, headers={'X-Studio-Client': '1'})
        assert response.status == 401
        start.assert_not_called()


def test_job_status_has_no_credentials_and_recognises_restart(tmp_path):
    jobs = CloudAudioJobs(tmp_path)
    identifier = str(uuid.uuid4())
    folder = jobs.folder(identifier); folder.mkdir(parents=True)
    atomic_json(folder/'job.json', {'id': identifier, 'status': 'running', 'results': []})
    assert jobs.status(identifier)['status'] == 'interrupted'
    for bad in ('../../private', None, 'x'*36):
        with pytest.raises(StudioError): jobs.status(bad)


def test_release_runner_is_selected_for_research_only(tmp_path, monkeypatch):
    from studio import song_cloud
    bundled = tmp_path / 'runner.py'
    monkeypatch.setattr(song_cloud, 'RELEASE_RUNNER', bundled)
    assert song_cloud.runner_path('research') == song_cloud.RUNNER
    bundled.write_text('# staged worker\n')
    assert song_cloud.runner_path('research') == bundled
    assert song_cloud.runner_path('cloud-timing') == song_cloud.RUNNER
    assert song_cloud.runner_path('preflight') == song_cloud.RUNNER


def runner(tmp_path):
    atomic_json(tmp_path/'job.json', {'id': str(uuid.uuid4()), 'status': 'running', 'results': []})
    return worker.Runner('sk-not-real-test-secret', tmp_path)


async def test_background_response_persists_id_usage_without_resubmission(tmp_path, monkeypatch):
    job = runner(tmp_path)
    monkeypatch.setattr(worker.asyncio, 'sleep', AsyncMock())
    job.request = AsyncMock(side_effect=[{'id':'resp_test', 'status':'queued'},
        {'id':'resp_test', 'status':'completed', 'usage':{'total_tokens':17}, 'output':[]}])
    result = await job.response('gpt-6.1-sol', 'inference', 'test')
    assert result['status'] == 'completed'
    assert [call.args[0] for call in job.request.await_args_list] == ['POST','GET']
    saved = json.loads((tmp_path/'job.json').read_text())
    assert saved['results'][0]['response_id'] == 'resp_test'
    assert saved['results'][0]['usage']['total_tokens'] == 17


async def test_ambiguous_create_failure_is_not_retried(tmp_path):
    job = runner(tmp_path)
    job.request = AsyncMock(side_effect=worker.CloudFailure('timeout'))
    assert await job.response('gpt-6-astra', 'inference', 'test') is None
    assert job.request.await_count == 1
    assert job.job['results'][0]['status'] == 'failed'
    assert await job.response('gpt-6-astra', 'inference', 'test') is None
    assert job.request.await_count == 1


async def test_resume_uses_saved_response_id_without_new_post(tmp_path):
    job = runner(tmp_path)
    job.request = AsyncMock(side_effect=[{'id':'resp_saved','status':'queued'}, worker.CloudFailure('connection lost')])
    assert await job.response('gpt-6.1-sol','resume-test','test') is None
    resumed = worker.Runner(job.key,tmp_path)
    resumed.request = AsyncMock(return_value={'id':'resp_saved','status':'completed','output':[],'usage':{'total_tokens':17}})
    assert (await resumed.response('gpt-6.1-sol','resume-test','test'))['status'] == 'completed'
    assert resumed.request.await_args.args == ('GET','/responses/resp_saved')
    assert len(resumed.job['results']) == 1


async def test_changed_resume_prompt_requires_distinct_correction_stage(tmp_path):
    job=runner(tmp_path)
    job.request=AsyncMock(return_value={'id':'resp_done','status':'completed','output':[]})
    await job.response('gpt-6.1-sol','same-stage','original')
    with pytest.raises(worker.CloudFailure,match='Stage inputs changed'):
        await job.response('gpt-6.1-sol','same-stage','different')
    assert job.request.await_count == 1


async def test_both_inference_failures_prevent_audio_or_container_work(tmp_path):
    job = runner(tmp_path)
    job.response = AsyncMock(return_value=None)
    job.request = AsyncMock()
    await job.run()
    assert job.job['status'] == 'failed'
    job.request.assert_not_called()
    assert [call.args[0] for call in job.response.await_args_list] == list(worker.MODELS)


def test_provider_echo_redacts_actual_key(tmp_path):
    job = runner(tmp_path)
    assert job.key not in json.dumps(job.safe({'error': 'Echo ' + job.key}))


def test_audio_probe_rejects_prose_wrong_audio_and_failed_commands():
    measured = {'sha256':'a'*64, 'frames':640000, 'rate':16000, 'channels':1, 'rms':123.0}
    output = {'type':'shell_call_output', 'output':[{'stdout':json.dumps(measured),
              'outcome':{'type':'exit', 'exit_code':0}}]}
    result = {'status':'completed', 'output':[output]}
    assert worker.audio_probe(result, 'a'*64) == measured
    assert worker.audio_probe(result, 'b'*64) is None
    assert worker.audio_probe({'status':'completed','output':[{'type':'message', 'text':json.dumps(measured)}]}, 'a'*64) is None
    output['output'][0]['outcome']['exit_code'] = 1
    assert worker.audio_probe(result, 'a'*64) is None


def test_cloud_input_withholds_old_vocal_times_and_retains_scored_chords():
    original = {'source_map':{'secret_old_times':True}, 'start_seconds':2, 'arrangement':{'sections':[
        {'start_seconds':3, 'lyrics':[{'text':'test', 'start_seconds':4, 'end_seconds':6, 'start_bar':2,'cue_bar':2}],
         'chords':[{'chord':'E','bar':2,'beat':1,'start_seconds':4}]}]}}
    clean = workflow.strip_saved_times(original)
    assert 'source_map' not in clean
    section = clean['arrangement']['sections'][0]
    assert section['lyrics'] == [{'text':'test'}]
    assert section['chords'] == [{'chord':'E','bar':2,'beat':1}]
    assert original['arrangement']['sections'][0]['lyrics'][0]['start_seconds'] == 4

async def test_budget_refuses_unbounded_tools_and_unaffordable_response(tmp_path):
    job=runner(tmp_path)
    job.job['budget']={'id':'test','limit_usd':5,'compute_reserve_usd':.72}
    job.request=AsyncMock()
    with pytest.raises(worker.CloudFailure,match='one Sol tool call'):
        await job.response('gpt-6.1-sol','budget','test',[{'type':'shell'}],max_tool_calls=2)
    job.job['results']=[{'model':'gpt-6.1-sol','stage':'prior','budget_id':'test','cost_guard_usd':1}]
    with pytest.raises(worker.CloudFailure,match='remaining'):
        await job.response('gpt-6.1-sol','budget','test',[{'type':'shell'}],max_tool_calls=1)
    job.request.assert_not_called()

async def test_missing_usage_keeps_full_budget_reservation(tmp_path):
    job=runner(tmp_path)
    job.job['budget']={'id':'test','limit_usd':5,'compute_reserve_usd':.72}
    job.request=AsyncMock(return_value={'id':'resp_no_usage','status':'failed','usage':None,'output':[]})
    await job.response('gpt-6.1-sol','budget','test',[{'type':'shell'}],max_tool_calls=1)
    row=job.job['results'][0]
    assert row['cost_guard_usd']==row['reserved_usd'] and row['cost_guard_usd']>3.6
    payload=job.request.await_args.args[2]
    assert payload['prompt_cache_options']=={'mode':'explicit'}
    with pytest.raises(worker.CloudFailure,match='remaining'):
        await job.response('gpt-6.1-sol','second','test',[{'type':'shell'}],max_tool_calls=1)
