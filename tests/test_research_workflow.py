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

def test_complete_metadata_cannot_mask_failed_cloud_analysis_or_review():
    value=song()
    assert not assessment(value)['missing']
    assert completion_issues(value,{})==['cloud playback validation','agent review']
    assert completion_issues(value,{'playback_valid':True,'agent_review':{
        'acceptable_for_estimated_playback':False,'issues':['Boundary conflicts with vocal onset.']}})==['accepted agent review']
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

async def test_research_can_start_with_an_optional_provider_outage(config,monkeypatch):
    from studio.ai_settings import AISettings,Session
    from studio.storage import StudioError
    monkeypatch.setattr('studio.ai_settings.agent_request',AsyncMock(return_value={}))
    models=AsyncMock(return_value={});monkeypatch.setattr('studio.ai_settings.openai_request',models)
    monkeypatch.setattr('studio.ai_settings.music_reachable',AsyncMock(side_effect=StudioError('Cloud service down',503)))
    result=await AISettings(config).research_ready(Session('test',999999999,'https://test'))
    assert result['available'] and 'Replicate music analysis' in result['unavailable_providers']
    assert models.await_args.args[2]=='/models/gpt-6.1-sol'
