import asyncio
import copy
from unittest.mock import AsyncMock

import pytest

from studio.song_audio_profiles import reference_for, score_for_analysis, SYMPATHY
from studio.song_audio_result import build_result
from studio.song_local import LocalAudioJobs
from studio.song_map import to_song
from studio.storage import StudioError
from test_song_agent import artifacts


def test_reference_never_silently_substitutes_a_requested_live_version():
    assert reference_for('Sympathy for the Devil','The Rolling Stones')
    assert reference_for('Sympathy for the Devil','The Rolling Stones','Live at Altamont') is None
    assert reference_for('Another song','The Rolling Stones') is None


def test_another_browser_can_discover_existing_job_without_a_key(tmp_path):
    import json
    jobs=LocalAudioJobs(tmp_path)
    for job_id,status in [('local_ready123','ready'),('local_current123','running'),('local_cache123','cancelled')]:
        jobs.save({'id':job_id,'status':status})
        (jobs.folder(job_id)/'reference.json').write_text(json.dumps(SYMPATHY))
    query={'title':'Sympathy for the Devil','artist':'The Rolling Stones'}
    assert jobs.available(query)['latest_job_id']=='local_current123'
    assert jobs.available({**query,'recording':'Live at Altamont'})['latest_job_id'] is None


def test_score_coda_reading_is_guarded_and_does_not_change_saved_song():
    original={'sources':[{'url':SYMPATHY['evidence'][1]}],
              'arrangement':{'sections':[{'name':'Final chorus','bars':8,'chords':[{'bar':7}]},
                                        {'name':'Coda transition','bars':1,'chords':[]}]}}
    result=score_for_analysis(original,SYMPATHY)
    assert result['arrangement']['sections'][0]['bars']==7
    assert original['arrangement']['sections'][0]['bars']==8
    original['arrangement']['sections'][0]['chords'][0]['bar']=8
    assert score_for_analysis(original,SYMPATHY)['arrangement']['sections'][0]['bars']==8


def fixture_result():
    source, _, manifest=artifacts()
    baseline=to_song(source)
    analysed=copy.deepcopy(baseline)
    section=analysed['arrangement']['sections'][0]
    music={'estimated_bpm':120,'chords':[], 'sections':[{'section_id':section['id'],
        'start_seconds':0,'end_seconds':10,'bar_count':5,'bpm':120}]}
    lyrics={'thresholds':{'calibrated':False}, 'lines':[{
        'line_number':1,
        'measured_start_estimate':1.2,'status':'corroborated_estimate',
        'transcribed_first_word':1.2,'transcription_text_match':1.0,
        'pass_onsets':{'a':1.1,'b':1.2,'c':1.3}}]}
    manifest.update(url=SYMPATHY['url'])
    return baseline,analysed,music,lyrics,manifest


def test_corrected_seconds_remove_stale_playback_coordinates():
    args=fixture_result()
    args[0]['source_map']['sections'][0]['lyrics'][0].update(start_bar=5,start_beat=1)
    source, quality, song, assessment=build_result(*args)
    row=source['sections'][0]['lyrics'][0]
    assert row['start_seconds']==1.2 and row['start_bar'] is None and row['start_beat'] is None
    assert assessment['corroborated_lyrics']==1 and not assessment['all_timings_verified']
    assert args[0]['source_map']['sections'][0]['lyrics'][0]['start_seconds']==1


def test_large_disagreement_cannot_create_an_apparently_verified_cue():
    args=fixture_result()
    args[3]['lines'][0]['pass_onsets']['b']=8
    source,quality,_,assessment=build_result(*args)
    assert source['sections'][0]['lyrics'][0]['start_seconds'] is None
    assert quality['lyric_measurements'][0]['status']=='needs_review'
    assert assessment['corroborated_lyrics']==0


def test_model_label_cannot_replace_independent_transcription_evidence():
    args=fixture_result()
    args[3]['lines'][0]['transcribed_first_word']=None
    _,quality,_,assessment=build_result(*args)
    assert quality['lyric_measurements'][0]['status']=='needs_review'
    assert assessment['corroborated_lyrics']==0


def test_cloud_draft_has_correct_compute_provenance_and_preserves_baseline():
    args=fixture_result()
    before=copy.deepcopy(args[0])
    _,quality,song,_=build_result(*args,execution_location='openai_cloud',api_usage=[{'total_tokens':42}])
    assert quality['execution_location']=='openai_cloud' and quality['paid_api_calls'] is None
    assert quality['api_usage']==[{'total_tokens':42}]
    assert 'cloud audio checked' in song['title']
    assert not any('No paid API calls' in note for note in song['verification_notes'])
    assert args[0]==before


@pytest.mark.asyncio
async def test_local_job_is_idempotent_and_resume_does_not_need_a_key(tmp_path, monkeypatch):
    jobs=LocalAudioJobs(tmp_path)
    monkeypatch.setattr('studio.song_local.WORKER_PYTHON',tmp_path/'python')
    (tmp_path/'python').touch()
    source,_,_=artifacts()
    source['song'].update(title='Sympathy for the Devil',artist='The Rolling Stones')
    pending=asyncio.Event()
    async def run(job_id): await pending.wait()
    monkeypatch.setattr(jobs,'run',run)
    payload={'title':source['song']['title'],'artist':source['song']['artist'],
             'job_id':'local_fixture123','source_map':source}
    first=await jobs.start(payload)
    assert (await jobs.start(payload))['id']==first['id']
    with pytest.raises(StudioError,match='already pending'):
        await jobs.start({**payload,'job_id':'local_fixture456'})
    await jobs.close()


@pytest.mark.asyncio
async def test_corrupt_analysis_checkpoint_cannot_break_studio_startup(tmp_path):
    jobs=LocalAudioJobs(tmp_path)
    path=jobs.folder('local_broken123')
    path.mkdir(parents=True)
    (path/'job.json').write_text('{interrupted')
    await jobs.recover()
    assert not jobs.tasks
    assert (path/'job.json').read_text()=='{interrupted'


@pytest.mark.asyncio
@pytest.mark.parametrize('cached_status',['ready','cancelled'])
async def test_repeat_uses_original_chart_and_rechecks_cached_measurements(tmp_path,monkeypatch,cached_status):
    from studio.storage import atomic_json
    jobs=LocalAudioJobs(tmp_path)
    python=tmp_path/'python'; python.touch()
    monkeypatch.setattr('studio.song_local.WORKER_PYTHON',python)
    source,_,_=artifacts()
    source['song'].update(title='Sympathy for the Devil',artist='The Rolling Stones')
    pending=asyncio.Event()
    async def run(job_id): await pending.wait()
    monkeypatch.setattr(jobs,'run',run)
    payload={'title':source['song']['title'],'artist':source['song']['artist'],
             'source_map':source,'job_id':'local_original123'}
    first=await jobs.start(payload)
    await jobs.close()
    jobs.tasks.clear()
    first['status']=cached_status; jobs.save(first)
    (jobs.folder(first['id'])/'features.npz').write_bytes(b'test-cached-features')
    checked=copy.deepcopy(source)
    checked['sections'][0]['lyrics'][0]['start_seconds']=8
    second=await jobs.start({**payload,'job_id':'local_repeat123','source_map':checked,
                             'baseline_job_id':first['id']})
    assert second['cache_source_job']==first['id']
    import json
    saved=json.loads((jobs.folder(second['id'])/'song.json').read_text())
    assert saved['source_map']['sections'][0]['lyrics'][0]['start_seconds']==1
    assert (jobs.folder(second['id'])/'features.npz').read_bytes()==b'test-cached-features'
    await jobs.close()


@pytest.mark.parametrize('action', ['local-start', 'local-resume'])
async def test_retired_local_work_rejects_same_origin_and_foreign_requests(
        config, fake_engine, monkeypatch, action):
    from aiohttp.test_utils import TestClient, TestServer
    from studio.web import create_app
    from studio.ai_settings import SETTINGS
    app = create_app(config)
    manager = app[SETTINGS].local_jobs
    operation = AsyncMock()
    monkeypatch.setattr(manager, action.removeprefix('local-'), operation)
    path = f'/api/openai/{action}'
    async with TestClient(TestServer(app)) as client:
        headers = {'X-Studio-Client': '1', 'Origin': str(client.make_url('/').origin())}
        async with client.post(path, json={}, headers=headers) as response:
            assert response.status == 410
            assert 'retired' in (await response.json())['error']
        headers['Origin'] = 'https://foreign.invalid'
        async with client.post(path, json={}, headers=headers) as response:
            assert response.status == 403
        operation.assert_not_called()


@pytest.mark.asyncio
async def test_low_memory_stops_only_worker_and_keeps_recoverable_checkpoint(tmp_path,monkeypatch):
    from pathlib import Path
    import signal
    from types import SimpleNamespace
    jobs=LocalAudioJobs(tmp_path)
    job={'id':'local_memory123','status':'queued'}
    jobs.save(job)
    saved=jobs.folder(job['id'])/'completed-chunk.wav'
    saved.write_bytes(b'already measured')
    finished=asyncio.Event()
    process=SimpleNamespace(pid=4321,returncode=None)
    async def wait():
        await finished.wait()
        return process.returncode
    process.wait=wait
    signals=[]
    def killpg(pid,sig):
        signals.append((pid,sig))
        if sig==signal.SIGTERM:
            process.returncode=-15
            finished.set()
    original_read=Path.read_text
    def read(path,*args,**kwargs):
        if str(path)=='/proc/meminfo': return 'MemAvailable: 1024 kB\n'
        return original_read(path,*args,**kwargs)
    monkeypatch.setattr(Path,'read_text',read)
    monkeypatch.setattr(jobs,'idle',AsyncMock(return_value=True))
    monkeypatch.setattr('studio.song_local.os.killpg',killpg)
    monkeypatch.setattr('studio.song_local.asyncio.create_subprocess_exec',AsyncMock(return_value=process))
    await jobs.run(job['id'])
    result=jobs.load(job['id'])
    assert result['status']=='needs_attention' and 'preserve system memory' in result['message']
    assert signals==[(4321,signal.SIGCONT),(4321,signal.SIGTERM)]
    assert saved.read_bytes()==b'already measured'
