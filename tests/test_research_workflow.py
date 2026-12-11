import asyncio
import copy
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from studio.song_research_audit import export_job,redact
from studio.song_research_quality import assessment,completion_issues
from studio.song_cloud import CloudAudioJobs

ROOT=Path(__file__).parents[1]
def module(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/'scripts'/f'{name}.py')
    result=importlib.util.module_from_spec(spec);spec.loader.exec_module(result);return result
music=module('song_music_cloud'); research=module('song_native_research'); worker=module('song_cloud_runner')


def test_full_research_archives_accepted_words_even_when_the_saved_song_is_near_its_size_limit(tmp_path):
    from studio.songs import check_record
    from studio.storage import atomic_json
    from test_songs import song as library_song
    chart = library_song()
    line = {'line_number': 1, 'text': 'Hello there', 'start_seconds': 2.0}
    chart['arrangement']['sections'][0]['lyrics'] = [line]
    chart['existing_metadata'] = ''
    def finish(folder):
        folder.mkdir()
        runner = SimpleNamespace(folder=folder, job={}, save=lambda *_: None)
        research.finish_research(runner, SimpleNamespace(save=atomic_json), copy.deepcopy(chart),
                                 {'source_manifest': {'audio_sha256':'recording'}, 'issues':[]})
        return json.loads((folder/'draft.json').read_bytes())
    baseline = finish(tmp_path/'baseline')
    chart['existing_metadata'] = 'x' * (256*1024-10-len(json.dumps(baseline).encode()))
    words = [{'text':'Hello', 'start_seconds':2, 'end_seconds':2.3},
             {'text':'there', 'start_seconds':2.7, 'end_seconds':3.1}]
    line.update(word_timings=words, word_timing_audio_sha256='recording')
    saved = finish(tmp_path/'fresh')
    index = tmp_path/'fresh'/'music-lyric-words.json'
    assert index.is_file()
    assert json.loads(index.read_bytes()) == {'audio_sha256':'recording', 'lines':[
        {'line_number':1, 'text':'Hello there', 'start_seconds':2.0, 'word_timings':words}]}
    check_record(saved)
    assert not saved['arrangement']['sections'][0]['lyrics'][0].get('word_timings')
    assert saved['existing_metadata'] == chart['existing_metadata']
    archived = index.read_bytes()
    runner = SimpleNamespace(folder=index.parent, job={}, save=lambda *_: None)
    research.finish_research(runner, SimpleNamespace(save=atomic_json), saved, saved['audio_quality'],
                             reuse_word_index=True)
    assert index.read_bytes() == archived


def test_research_history_skips_unreadable_and_partial_archives(tmp_path, monkeypatch):
    from uuid import uuid4

    jobs = CloudAudioJobs(tmp_path)
    def write_job(body):
        folder = jobs.folder(str(uuid4()))
        folder.mkdir(parents=True)
        path = folder / 'job.json'
        path.write_text(json.dumps(dict(body, id=folder.name)), encoding='utf8')
        return path

    report = dict(song_id='saved-song', mode='research', status='incomplete')
    visible = write_job(report)
    archived = write_job(dict(report, created_at='2026-11-26'))
    write_job(report).write_text('{', encoding='utf8')
    original_open = Path.open
    def restricted_open(path, *args, **kwargs):
        if path == archived:
            raise PermissionError(path)
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'open', restricted_open)
    assert jobs.latest('saved-song')['id'] == visible.parent.name
    assert jobs.latest('other-song') is None


async def test_song_review_uses_current_chart_and_latest_owned_log_in_discovery(tmp_path, monkeypatch):
    from uuid import uuid4
    from studio.storage import atomic_json, StudioError
    from test_songs import song as library_song, source_map

    jobs = CloudAudioJobs(tmp_path)
    monkeypatch.setattr('studio.song_cloud.runner_path', lambda mode: SimpleNamespace(
        is_file=lambda: True, stat=lambda: SimpleNamespace(st_uid=0, st_mode=0o644)))
    jobs._run = AsyncMock()
    chart = library_song()
    chart['id'] = 'two / versions'
    query = {k: chart[k] for k in ('title', 'artist', 'recording')}
    def log(owner, created, status):
        identifier = str(uuid4())
        folder = jobs.folder(identifier)
        folder.mkdir(parents=True)
        atomic_json(folder/'job.json', {'id': identifier, 'mode': 'research', 'query': query,
            'status': status, 'message': 'Recheck the final bar', 'created_at': created,
            'song': {**chart, 'id': owner}, 'results': []})
        return identifier
    latest = log(chart['id'], '2026-11-22', 'incomplete')
    log(chart['id'], '2026-11-20', 'ready')
    other = log('same-title-different-song', '2026-11-23', 'running')
    assert jobs.latest(chart['id'])['id'] == latest
    assert jobs.latest('unresearched') is None
    chart['arrangement']['sections'][0].update(bars=7, lyrics=[{'text':'Corrected line', 'start_seconds':4.75}])
    chart['reference_timing'] = {'alignment': {'offset_seconds': 0.875, 'bpm': 158}}
    payload = {**query, 'mode':'research', 'song_id':chart['id'], 'review_reason':'Check my updated entrance',
               'current_song':chart, 'previous_job_id':latest}
    with pytest.raises(StudioError, match='Explain what to review'):
        await jobs.start('test', {**payload, 'review_reason':' '})
    with pytest.raises(StudioError, match='has changed'):
        await jobs.start('test', {**payload, 'previous_job_id':other})
    report = await jobs.start('test', payload)
    await asyncio.gather(*jobs.tasks.values())
    assert report['id'] != latest and report['song_id'] == chart['id']
    assert report['previous_research']['outcome'] == 'Recheck the final bar'
    folder = jobs.folder(report['id'])
    review = jobs.audit(report['id'])['files']['review-input.json']
    outgoing = AsyncMock(return_value={'status':'completed','output':[{'type':'message','content':[
        {'type':'output_text','text':json.dumps(source_map())}]}]})
    monkeypatch.setattr('studio.song_lookup.search_lyrics', AsyncMock(return_value=[]))
    runner = SimpleNamespace(job=report, folder=folder, key='test', review_input=review, save=lambda msg: None)
    await research.discover(runner, SimpleNamespace(native_request=outgoing, save=atomic_json))
    prompt = outgoing.await_args.args[-1]['input']
    assert all(text in prompt for text in [latest, 'Recheck the final bar', 'Check my updated entrance', 'Corrected line', '4.75', '0.875'])
    assert other not in prompt and review['current_song']['arrangement']['sections'][0]['bars'] == 7
    assert jobs.latest(chart['id'])['id'] == report['id']


async def test_review_without_history_is_scoped_and_duplicate_titles_start_new_songs(tmp_path, monkeypatch):
    from test_songs import song as library_song
    jobs = CloudAudioJobs(tmp_path)
    monkeypatch.setattr('studio.song_cloud.runner_path', lambda mode: SimpleNamespace(
        is_file=lambda: True, stat=lambda: SimpleNamespace(st_uid=0, st_mode=0o644)))
    jobs._run = AsyncMock()
    chart = library_song()
    query = {'mode':'research', 'title':chart['title'], 'artist':chart['artist']}
    ids = set()
    for _ in range(2):
        fresh = await jobs.start('test', query)
        await asyncio.gather(*jobs.tasks.values())
        ids.add(fresh['song_id'])
        assert 'previous_job_id' not in fresh
    assert len(ids) == 2
    first = await jobs.start('test', {**query, 'song_id':chart['id'], 'current_song':chart,
                                      'review_reason':'Check the ending'})
    await asyncio.gather(*jobs.tasks.values())
    assert 'previous_job_id' not in first and first['song_id'] == chart['id']
    assert jobs.audit(first['id'])['files']['review-input.json']['current_song'] == chart


async def test_review_can_reuse_a_claimed_private_upload_without_enabling_cloud_audio(tmp_path, monkeypatch):
    from uuid import uuid4
    from studio.storage import atomic_json
    from test_songs import song as library_song
    jobs = CloudAudioJobs(tmp_path)
    monkeypatch.setattr('studio.song_cloud.runner_path', lambda mode: SimpleNamespace(
        is_file=lambda: True, stat=lambda: SimpleNamespace(st_uid=0, st_mode=0o644)))
    jobs._run = AsyncMock()
    chart = library_song()
    upload = 'c' * 32
    prior_id = str(uuid4())
    prior = jobs.folder(prior_id)
    (prior/'reference').mkdir(parents=True)
    query = {k:chart[k] for k in ('title','artist','recording')}
    query.update(upload_id=upload, allow_cloud_audio=False)
    atomic_json(prior/'job.json', {'id':prior_id, 'song':chart, 'query':query, 'mode':'research',
                                  'status':'incomplete', 'results':[], 'message':'Check the opening chord'})
    atomic_json(prior/'reference/reference-manifest.json', {'upload_id':upload})
    (prior/'reference/reference.webm').write_bytes(b'audio fixture')
    request = {**query, 'mode':'research', 'song_id':chart['id'], 'current_song':chart,
               'review_reason':'Check the harmony', 'previous_job_id':prior_id, 'job_id':str(uuid4())}
    report = await jobs.start('', request)
    assert (await jobs.start('', request))['id'] == report['id']
    await asyncio.gather(*jobs.tasks.values())
    jobs._run.assert_awaited_once()
    assert report['query']['allow_cloud_audio'] is False
    assert report['previous_research']['outcome'] == 'Check the opening chord'
    assert (jobs.folder(report['id'])/'reference/reference.webm').read_bytes() == b'audio fixture'
    assert (prior/'reference/reference.webm').is_file()

def test_legacy_lyrics_only_research_is_reported_incomplete(tmp_path):
    # A legacy job could be marked ready after obtaining only unsegmented lyrics.
    rows = [{'text': f'Fixture lyric {n}'} for n in range(1, 35)]
    job = {
        'id': '00000000-0000-4000-8000-000000000001',
        'mode': 'research',
        'status': 'ready',
        'song': {'arrangement': {'sections': [
            {'name': 'Complete lyrics', 'bars': None, 'lyrics': rows, 'chords': []},
        ]}},
    }
    jobs=CloudAudioJobs(tmp_path);folder=jobs.folder(job['id']);folder.mkdir(parents=True)
    (folder/'job.json').write_text(json.dumps(job))
    result=jobs.status(job['id'])
    assert result['status']=='incomplete'
    check=result['quality']['research']
    assert set(check['missing']) == {'BPM', 'musical key', 'time signature', 'song structure',
                                     'section bar counts', 'chord progression'}
    assert check['text_rows'] == len(rows)
    assert result['song'] == job['song']
    assert json.loads((folder/'job.json').read_text())==job

def test_audit_removes_credentials_and_ignores_unrelated_files(tmp_path):
    secret='r8_'+'X'*30
    (tmp_path/'job.json').write_text(json.dumps({'api_key':secret,'nested':{'message':'Bearer '+secret},'password':'private'}))
    (tmp_path/'private.json').write_text('"never export"')
    result=export_job(tmp_path)
    text=json.dumps(result)
    assert secret not in text and 'private.json' not in text
    assert result['files']['job.json']['password']=='[REDACTED]'

def song():
    rows=[{'line_number':1,'text':'Alpha beta','start_seconds':2,'start_bar':4,'start_beat':1},
          {'line_number':2,'text':'Gamma delta','start_seconds':7,'start_bar':5,'start_beat':1}]
    value={'bpm':120,'key':'C major','meter':'4/4','arrangement':{'sections':[{'name':'Verse 1','bars':8,'lyrics':rows,'chords':[{'chord':'C'}]}]}}
    value['source_map']={'sections':copy.deepcopy(value['arrangement']['sections'])}
    return value

def test_named_sections_without_bar_counts_are_not_complete():
    value=song();value['arrangement']['sections'][0]['bars']=None
    assert 'section bar counts' in assessment(value)['missing']

def test_complete_metadata_cannot_mask_failed_playback_and_model_review_is_advisory():
    value=song()
    assert not assessment(value)['missing']
    assert completion_issues(value,{})==['cloud playback validation']
    assert completion_issues(value,{'playback_valid':True,'agent_review':{
        'acceptable_for_estimated_playback':False,'issues':['Boundary conflicts with vocal onset.']}})==[]
    assert completion_issues(value,{'playback_valid':True,'agent_review':{
        'acceptable_for_estimated_playback':True,'issues':['Ending bars are estimated.']}})==[]

def test_partial_lyric_agreement_keeps_playable_map_but_not_ready_status():
    value=song();before=copy.deepcopy(value)
    quality={'playback_valid':True,'lyric_candidate_accepted':False,
        'agent_review':{'acceptable_for_estimated_playback':True,'issues':[]}}
    assert completion_issues(value,quality)==['sufficient lyric/audio agreement']
    assert value==before


def test_zero_length_words_cannot_pass_and_source_chords_survive():
    value=song();chords=copy.deepcopy(value['arrangement']['sections'][0]['chords'])
    output={'words':[{'type':'word','text':t,'start':a,'end':b} for t,a,b in [
        ('Alpha',2.1,2.4),('beta',2.5,3),('Gamma',7,7),('delta',7.5,8)]]}
    rows=music.align(value,output,12)
    assert [r['status'] for r in rows]==['audio_estimate','needs_review']
    assert value['arrangement']['sections'][0]['lyrics'][0]['start_bar'] is None
    assert value['source_map']['sections'][0]['lyrics'][0]['start_seconds']==2.1
    assert value['arrangement']['sections'][0]['lyrics'][1]['start_seconds']==7
    assert value['arrangement']['sections'][0]['chords']==chords

def test_unrecognized_audio_preserves_all_sourced_data():
    value=song();before=copy.deepcopy(value)
    assert all(r['status']=='needs_review' for r in music.align(value,{'words':None},12))
    assert value==before

async def test_deadline_preserves_metadata_and_logs_failure(tmp_path,monkeypatch):
    (tmp_path/'job.json').write_text(json.dumps({'mode':'research','results':[],'budget':{}}))
    runner=worker.Runner('test',tmp_path);runner.deadline=__import__('time').monotonic()+.03
    value=song()
    monkeypatch.setattr(research,'discover',AsyncMock(return_value={'song':value,'assessment':{'status':'source'}}))
    async def slow(*args):await asyncio.sleep(1)
    monkeypatch.setattr(research,'find_audio',slow)
    audio=SimpleNamespace(save=lambda p,v:p.write_text(json.dumps(v)))
    # Exercise deadline handling without the Pi's deployed modules and lock.
    playability=SimpleNamespace(acquire=lambda:SimpleNamespace(close=lambda:None),
        install_budget_guard=lambda *args:None,
        transport=SimpleNamespace(ledger=lambda:{'limit_usd':1},committed=lambda budget:0))
    monkeypatch.setattr(research,'load_playability',lambda:playability)
    await research.run(runner,audio)
    assert runner.job['status']=='incomplete'
    assert runner.job['song']['bpm']==120
    assert 'research deadline' in runner.job['quality']['issues'][0]
    assert runner.job['quality']['source_assessment']=={'status':'source'}
    assert len(runner.job['activity'])>=2


@pytest.mark.parametrize("count", [8, None])
async def test_score_recovery_runs_after_reference_failure(tmp_path, monkeypatch, count):
    from studio.song_map import to_song
    from test_songs import source_map

    query = {"title": "Fixture song", "artist": "Fixture artist", "recording": "Original album release"}
    (tmp_path / "job.json").write_text(json.dumps({"query": query, "results": [], "budget": {},
                                                  "enforce_spend_cap": False}))
    runner = worker.Runner("unused-fixture-key", tmp_path)
    source = source_map()
    original = source["sections"][0]
    original.update(name="Verse 1", start_seconds=0, end_seconds=16, lyrics=[
        {"text": "Fixture cue", "start_seconds": 2, "end_seconds": None, "start_bar": None,
         "start_beat": None, "line_number": 1, "cue_bar": None},
    ])
    draft = to_song(source)
    monkeypatch.setattr(research, "discover", AsyncMock(return_value={"song": draft}))
    monkeypatch.setattr(research, "find_audio", AsyncMock(side_effect=ValueError("Public album audio unavailable.")))
    monkeypatch.setattr(research, "load_playability", lambda: SimpleNamespace(
        acquire=lambda: SimpleNamespace(close=lambda: None), install_budget_guard=lambda *args: None))
    url = "https://publisher.example/score"
    answer = {"sections": [{"name": original["name"], "bar_count": count, "source_url": url if count else None,
                           "location": "Page 2, measures 1–8" if count else None}], "limitation": "Fixture only."}
    request = AsyncMock(return_value={"status": "completed", "output": [
        {"type": "web_search_call", "action": {"sources": [{"url": url}]}},
        {"type": "message", "content": [{"type": "output_text", "text": json.dumps(answer)}]},
    ]})
    audio = SimpleNamespace(save=lambda path, value: path.write_text(json.dumps(value)), native_request=request)
    await research.run(runner, audio)
    request.assert_awaited_once()
    assert request.await_args.args[1] == "music-score-bars-v2"
    assert runner.job["status"] == "incomplete"
    assert runner.job["failure"]["stage"] == "reference retrieval"
    quality = runner.job["quality"]
    assert quality["all_timings_verified"] is False
    assert quality["score_bars"]["status"] == ("source_based" if count else "unresolved")
    assert bool(quality.get("section_boundaries_need_review")) == bool(count)
    assert quality["research"]["total_bars"] == count
    exported = export_job(tmp_path)["files"]["draft.json"]
    retained = exported["arrangement"]["sections"][0]
    assert retained["bars"] == exported["source_map"]["sections"][0]["bar_count"] == count
    assert (retained["start_bar"], retained["end_bar"]) == ((1, count) if count else (None, None))
    assert retained["lyrics"] == original["lyrics"]
    assert retained["start_seconds"] == original["start_seconds"]


def test_score_results_require_search_evidence_and_do_not_overwrite_existing_bars():
    from studio.song_score_bars import apply_score_bars

    value = song()
    original = copy.deepcopy(value)
    url = "https://publisher.example/score"
    answer = {"sections": [{"name": "Verse 1", "bar_count": 7, "source_url": url, "location": "Page 2, bars 1–7"}],
              "limitation": ""}
    with pytest.raises(ValueError, match="source URL"):
        apply_score_bars(value, answer, set())
    with pytest.raises(ValueError, match="existing bar counts"):
        apply_score_bars(value, answer, {url})
    assert value == original


async def test_verified_album_can_continue_when_its_lyric_source_is_missing(monkeypatch):
    reconcile = module("song_reconcile_metadata")
    lyric_search = AsyncMock(return_value=[])
    monkeypatch.setattr(reconcile, "search_lyrics", lyric_search)
    value = song()
    value["arrangement"]["sections"][0]["lyrics"] = []
    value.update(title="Song", artist="Artist", recording="Album (2001)", duration_seconds=219)
    runner = SimpleNamespace(job={"query": {}}, save=lambda message: None)
    manifest = {"artist": "Artist", "title": "Song", "album": "Album", "decoded_duration_seconds": 219}
    await reconcile.run(runner, None, value, manifest)
    assert not value["arrangement"]["sections"][0]["lyrics"]
    assert "Continuing with audio structure" in value["verification_notes"][-1]

async def test_research_can_start_with_an_optional_provider_outage(config,monkeypatch):
    from studio.ai_settings import AISettings
    from studio.storage import StudioError
    models=AsyncMock(return_value={});monkeypatch.setattr('studio.ai_settings.openai_request',models)
    monkeypatch.setattr('studio.ai_settings.music_reachable',AsyncMock(side_effect=StudioError('Cloud service down',503)))
    result=await AISettings(config).research_ready('test')
    assert result['available'] and 'Replicate music analysis' in result['unavailable_providers']
    assert [call.args[2] for call in models.await_args_list]==['/models/gpt-6-luna','/models/gpt-6.1-sol']
