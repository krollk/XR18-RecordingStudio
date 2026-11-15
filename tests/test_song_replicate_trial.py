import importlib.util
import json
from pathlib import Path
from unittest.mock import AsyncMock
import asyncio

import pytest

spec = importlib.util.spec_from_file_location('trial', Path(__file__).parents[1]/'scripts/song_replicate_trial.py')
trial = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trial)


def ledger():
    return {'status': 'ready', 'budget': {'id': 'sympathy-5usd-20261112',
            'limit_usd': 5, 'compute_reserve_usd': .72},
            'results': [{'stage': 'previous', 'cost_guard_usd': .092178}]}


def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(trial, 'FOLDER', tmp_path)
    monkeypatch.setattr(trial, 'JOB', tmp_path/'job.json')
    trial.save(trial.JOB, ledger())
    trial.save(tmp_path/'chords-model.json', {'visibility': 'public', 'latest_version': {'id': 'version'}})
    return {'model': 'chords', 'stage': 'short-chords', 'hardware': 'gpu-t4',
            'deadline_seconds': 300, 'input': {'audio': 'https://example.test/audio'}}


def test_both_budget_limits_include_prior_charges():
    job = ledger()
    trial.reservation(job, .1)
    job['results'].append({'provider': 'replicate', 'cost_guard_usd': 1.95})
    with pytest.raises(ValueError, match='trial allocation'):
        trial.reservation(job, .1)
    job['results'][0]['cost_guard_usd'] = 3
    with pytest.raises(ValueError, match='Existing'):
        trial.reservation(job, .01)


@pytest.mark.asyncio
async def test_ambiguous_post_retains_reservation_and_never_replays(tmp_path, monkeypatch):
    config = setup(tmp_path, monkeypatch)
    api = AsyncMock(side_effect=TimeoutError)
    monkeypatch.setattr(trial, 'request', api)
    with pytest.raises(TimeoutError): await trial.predict(None, config)
    assert api.call_args.kwargs['deadline'] == 300
    job = json.loads(trial.JOB.read_text())
    assert job['results'][-1]['cost_guard_usd'] == pytest.approx(.091)
    with pytest.raises(ValueError, match='Uncertain'): await trial.predict(None, config)
    assert api.await_count == 1


@pytest.mark.asyncio
async def test_success_records_usage_and_is_cached(tmp_path, monkeypatch):
    config = setup(tmp_path, monkeypatch)
    api = AsyncMock(return_value={'id': 'prediction123', 'status': 'succeeded',
        'metrics': {'predict_time': 20}, 'output': {'chord_segments': []}})
    monkeypatch.setattr(trial, 'request', api)
    await trial.predict(None, config)
    await trial.predict(None, config)
    assert api.await_count == 1
    row = json.loads(trial.JOB.read_text())['results'][-1]
    assert row['usage_priced_usd'] == pytest.approx(.0045)
    assert row['cost_guard_usd'] > row['usage_priced_usd']
    config['input']['audio'] = 'https://example.test/different'
    with pytest.raises(ValueError, match='inputs changed'): await trial.predict(None, config)


@pytest.mark.asyncio
async def test_failure_without_usage_retains_reserve(tmp_path, monkeypatch):
    config = setup(tmp_path, monkeypatch)
    monkeypatch.setattr(trial, 'request', AsyncMock(return_value={'id': 'p123', 'status': 'failed'}))
    await trial.predict(None, config)
    row = json.loads(trial.JOB.read_text())['results'][-1]
    assert row['cost_guard_usd'] == row['reserved_usd']
    assert 'usage_priced_usd' not in row


@pytest.mark.asyncio
async def test_unpriced_hardware_is_rejected_before_submission(tmp_path, monkeypatch):
    config = setup(tmp_path, monkeypatch)
    config['hardware'] = 'cpu-small'
    api = AsyncMock(); monkeypatch.setattr(trial, 'request', api)
    with pytest.raises(ValueError, match='Hardware'): await trial.predict(None, config)
    api.assert_not_awaited()


@pytest.mark.asyncio
async def test_fixed_audio_price_uses_duration_not_runtime(tmp_path, monkeypatch):
    config = setup(tmp_path, monkeypatch)
    trial.save(tmp_path/'scribe-model.json', {'visibility':'public','latest_version':{'id':'v'}})
    config.update(model='scribe',hardware='audio-minutes',audio_seconds=70)
    api=AsyncMock(return_value={'id':'p123','status':'succeeded','metrics':{'predict_time':120}})
    monkeypatch.setattr(trial,'request',api)
    await trial.predict(None,config)
    assert api.call_args.args[2]=='/models/elevenlabs/scribe-v2/predictions'
    row=json.loads(trial.JOB.read_text())['results'][-1]
    assert row['usage_priced_usd']==pytest.approx(.007334)
    assert row['cost_guard_usd']>row['usage_priced_usd']


@pytest.mark.asyncio
async def test_aborted_queue_never_replays_and_retains_reserve(tmp_path, monkeypatch):
    config=setup(tmp_path,monkeypatch)
    api=AsyncMock(return_value={'id':'p123','status':'aborted','metrics':None})
    monkeypatch.setattr(trial,'request',api)
    await trial.predict(None,config)
    await trial.predict(None,config)
    assert api.await_count==1
    row=json.loads(trial.JOB.read_text())['results'][-1]
    assert row['cost_guard_usd']==row['reserved_usd']


@pytest.mark.asyncio
async def test_parallel_completions_preserve_every_reservation_and_result(tmp_path, monkeypatch):
    first=setup(tmp_path,monkeypatch)
    second={**first,'stage':'second-chords'}
    count=0;started=asyncio.Event()
    async def response(*args,**kwargs):
        nonlocal count
        count+=1;identity=count
        if count==2:started.set()
        await started.wait()
        return {'id':'p'+str(identity),'status':'succeeded','metrics':{'predict_time':identity*10}}
    monkeypatch.setattr(trial,'request',response)
    await asyncio.gather(trial.predict(None,first),trial.predict(None,second))
    rows=json.loads(trial.JOB.read_text())['results']
    assert len(rows)==3
    assert {r['prediction_id'] for r in rows[1:]}=={'p1','p2'}
    assert all(r['status']=='succeeded' and r['usage_priced_usd']>0 for r in rows[1:])
