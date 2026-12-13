import asyncio
import copy
import json
import os
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from studio import provider_credentials, timing_repair
from studio.edits import Document, EditConflict
from studio.storage import StudioError, atomic_json
from studio.song_reference_store import ReferenceStore
from studio.song_versions import SongVersions
from studio.timing_repair import TimingRepair, proposals
from test_songs import song


def example():
    s = song()
    s['arrangement']['sections'] = s['arrangement']['sections'][:2]
    for sec in s['arrangement']['sections']: sec['bars'] = 2
    s['arrangement']['sections'][1]['lyrics'] = [{'text':'Repeat'}, {'text':'Repeat'}, {'text':'Too late'}]
    m = {'anchors':[{'seconds':i*.5,'section_id':'intro' if i<8 else 'verse','bar':(i%8)//4+1,'beat':i%4+1} for i in range(16)]}
    d = {1:{'accepted':True,'start_seconds':3.5,'end_seconds':4.5},
         2:{'accepted':True,'start_seconds':5,'end_seconds':6},
         3:{'accepted':True,'start_seconds':20}}
    return s,m,d


def test_fixed_structure_pickup_repeats_and_out_of_reference():
    s,m,d=example(); before=copy.deepcopy(s)
    rows=proposals(s,m,'verse',d)
    assert s==before
    assert [r['status'] for r in rows]==['proposed','proposed','unresolved']
    assert rows[0]['repair_position']=={'start':-.25,'end':.25}
    assert rows[1]['repair_position']['start']==.5
    assert rows[0]['index']!=rows[1]['index']


def test_oversized_section_save_keeps_existing_words_and_leaves_new_words_in_the_review_job():
    from studio.timing_review import apply_selected
    from studio.songs import check_record
    s, m, decisions = example()
    m['audio_sha256'] = 'album'
    original = {'text':'Before', 'start_seconds':1.0, 'word_timing_audio_sha256':'album',
                'word_timings':[{'text':'Before','start_seconds':1.0,'end_seconds':1.3}]}
    s['arrangement']['sections'][0]['lyrics'] = [original]
    check_record(s)
    s['metadata_padding'] = ''
    job = {'id':'fixture', 'mapping':m, 'sections':[{'section_id':'verse', 'rows':proposals(s,m,'verse',decisions)}],
           'choices':{'verse:lyric:1':'accept'}}
    baseline = copy.deepcopy(s)
    apply_selected(job, baseline)
    s['metadata_padding'] = 'x' * (256*1024 - len(json.dumps(baseline).encode()) - 4)
    words = [{'text':'Repeat', 'start_seconds':5, 'end_seconds':6}]
    decisions[2]['word_timings'] = words
    job['sections'][0]['rows'] = proposals(s,m,'verse',decisions)
    apply_selected(job, s)
    check_record(s)
    assert s['arrangement']['sections'][0]['lyrics'][0] == original
    accepted = s['arrangement']['sections'][1]['lyrics'][1]
    assert accepted['start_seconds'] == 5 and not accepted.get('word_timings')
    assert job['sections'][0]['rows'][1]['word_timings'] == words


@pytest.mark.parametrize('status', [200, 429])
async def test_lyric_repair_uses_provider_limits_without_a_subscription_check(tmp_path, monkeypatch, status):
    key = 'fixture-elevenlabs-key'
    subscription = AsyncMock(return_value={'allowance': {
        'tier': 'starter', 'character_count': 1600, 'character_limit': 2000,
    }})
    monkeypatch.setattr(provider_credentials, 'check_key', subscription)
    monkeypatch.setattr(provider_credentials, 'runtime_token', lambda provider: key)
    bounds = [(1, 5), (.9, 5.1)]
    calls = []

    async def excerpt(reference, path, start, end):
        path.write_bytes(b'fixture WAV')

    @asynccontextmanager
    async def post(url, *, data, allow_redirects):
        assert url == 'https://api.elevenlabs.io/v1/forced-alignment'
        assert allow_redirects is False
        start, _ = bounds[len(calls)]
        calls.append(url)

        async def chunks(_size):
            yield json.dumps({'words': [
                {'text': 'Fixture', 'start': 2 - start, 'end': 2.35 - start},
            ]}).encode()

        yield SimpleNamespace(status=status, content=SimpleNamespace(iter_chunked=chunks))

    @asynccontextmanager
    async def session(*, headers, timeout, trust_env):
        assert headers == {'xi-api-key': key}
        yield SimpleNamespace(post=post)

    monkeypatch.setattr(timing_repair, 'excerpt', excerpt)
    monkeypatch.setattr(timing_repair.aiohttp, 'ClientSession', session)
    rows = [{'text': 'Fixture', 'line_number': 1}]
    if status == 200:
        decisions = await timing_repair.research(tmp_path / 'source.webm', rows, bounds, tmp_path / 'result')
        assert decisions[1]['accepted']
        assert decisions[1]['start_seconds'] == pytest.approx(2)
        assert decisions[1].get('word_timings') == [
            {'text': 'Fixture', 'start_seconds': 2, 'end_seconds': 2.35}]
        assert len(calls) == 2
    else:
        with pytest.raises(StudioError, match='ElevenLabs forced alignment returned HTTP 429'):
            await timing_repair.research(tmp_path / 'source.webm', rows, bounds, tmp_path / 'result')
        assert len(calls) == 1
    subscription.assert_not_awaited()


def test_unmapped_range_and_unstable_result_are_unresolved():
    s,m,d=example();m['review']={'unmapped_ranges':[{'start':4.8,'end':5.2}]}
    d[1]['accepted']=False
    assert all(r['status']=='unresolved' for r in proposals(s,m,'verse',d))


def test_pickup_repeated_in_previous_section_is_flagged_only_at_the_same_onset():
    s, m, d = example()
    previous = s['arrangement']['sections'][0]
    previous['lyrics'] = [{'text': 'Repeat!', 'start_seconds': 3.5}]
    rows = proposals(s, m, 'verse', d)
    assert rows[0]['status'] == 'unresolved'
    assert any(previous['name'] in reason for reason in rows[0]['reasons'])
    assert rows[1]['status'] == 'proposed'
    previous['lyrics'][0]['repair_position'] = {'start': None, 'end': None}
    assert proposals(s, m, 'verse', d)[0]['status'] == 'proposed'


def manager(tmp_path):
    s,m,d=example()
    document=Document(tmp_path/'songs.json',{'version':1,'songs':[s]})
    studio=SimpleNamespace(lock=asyncio.Lock(),_require_idle=lambda:None,capture_protected=False,
        config=SimpleNamespace(routing_backup=tmp_path/'state'/'routing.json'),
        storage=SimpleNamespace(check=lambda required=0:None, safe=lambda path:path, root=tmp_path,
                                config=SimpleNamespace(reserve_bytes=0)))
    songs=SimpleNamespace(studio=studio, document=document, read=document.read,
                          check_library_drive=studio.storage.check)
    songs.reference=SimpleNamespace(store=ReferenceStore(studio.storage, tmp_path/'state'))
    songs.versions=SongVersions(songs)
    repair=TimingRepair(songs);repair.context=lambda song:m
    job={'id':'a'*32,'status':'ready','song':s,'mapping':m,'revision':document.read()['revision'],'section_id':'verse','rows':proposals(s,m,'verse',d)}
    repair.path(job['id']).mkdir(parents=True);atomic_json(repair.path(job['id'])/'job.json',job)
    return repair,job,document


async def test_accept_only_timing_durable_undo_and_stale_rejection(tmp_path):
    repair,job,document=manager(tmp_path);before=document.read()
    await repair.command({'action':'timing-repair-apply','id':job['id'],'revision':before['revision']})
    after=document.read();saved=after['value']['songs'][0]
    for old,new in zip(job['song']['arrangement']['sections'],saved['arrangement']['sections']):
        assert {k:v for k,v in old.items() if k!='lyrics'}=={k:v for k,v in new.items() if k!='lyrics'}
        assert [r['text'] for r in old['lyrics']]==[r['text'] for r in new['lyrics']]
    assert saved['arrangement']['sections'][1]['lyrics'][2]['repair_position']['start'] is None
    reopened=Document(document.path,{})
    reopened.change(after['revision'],action='undo')
    assert reopened.read()['value']==before['value']
    with pytest.raises(EditConflict):
        await repair.command({'action':'timing-repair-apply','id':job['id'],'revision':reopened.read()['revision']})


async def test_cancel_and_map_change_preserve_baseline(tmp_path):
    repair,job,document=manager(tmp_path);before=document.read()
    repair.context=lambda s:{'anchors':[]}
    with pytest.raises(EditConflict):
        await repair.command({'action':'timing-repair-apply','id':job['id'],'revision':before['revision']})
    await repair.command({'action':'timing-repair-cancel','id':job['id']})
    assert repair.read(job['id'])['status']=='cancelled'
    assert document.read()==before


async def test_failure_and_running_cancellation_never_write_song(tmp_path, monkeypatch):
    repair,job,document=manager(tmp_path);before=document.read()
    class Missing:
        def retain(self, song): raise RuntimeError('missing reference')
    repair.songs.reference=SimpleNamespace(store=Missing())
    await repair.run(job)
    assert repair.read(job['id'])['status']=='failed'
    assert document.read()==before
    async def waiting(job): await asyncio.Event().wait()
    job['status']='running';atomic_json(repair.path(job['id'])/'job.json',job)
    repair.tasks[job['id']]=asyncio.create_task(waiting(job))
    await repair.command({'action':'timing-repair-cancel','id':job['id']})
    assert repair.read(job['id'])['status']=='cancelled'
    assert document.read()==before


def test_missing_anchor_is_not_interpolated():
    s,m,d=example();m['anchors']=[a for a in m['anchors'] if a['seconds']!=5]
    assert proposals(s,m,'verse',d)[1]['status']=='unresolved'


async def test_start_research_review_and_concurrent_edit(tmp_path, monkeypatch):
    repair,old,document=manager(tmp_path);before=document.read()
    class Reference:
        def retain(self, song): return tmp_path
        def asset(self, song): return tmp_path,{'decoded_duration_seconds':30}
    repair.songs.reference=SimpleNamespace(store=Reference())
    async def measured(reference, rows, bounds, folder):
        assert [r['text'] for r in rows]==['Repeat','Repeat','Too late']
        assert len(bounds)==2
        return example()[2]
    monkeypatch.setattr('studio.timing_repair.research',measured)
    started=await repair.command({'action':'timing-repair-start','song_id':old['song']['id'],
                                 'section_id':'verse','revision':before['revision']})
    await repair.tasks[started['id']]
    assert repair.read(started['id'])['status']=='ready'
    assert document.read()==before
    changed=copy.deepcopy(before['value']);changed['songs'][0]['title']='Edited elsewhere'
    document.change(before['revision'],changed)
    with pytest.raises(EditConflict):
        await repair.command({'action':'timing-repair-apply','id':started['id'],'revision':document.read()['revision']})
    assert document.read()['value']==changed


async def test_combined_review_uses_saved_sections_and_flags_overlapping_proposals(tmp_path, monkeypatch):
    repair, _, document = manager(tmp_path)
    before = document.read()
    s = before['value']['songs'][0]
    intro, verse = s['arrangement']['sections']
    intro['bars'] = 1
    intro['lyrics'] = [{'text': 'Shared lyric'}]
    verse['lyrics'] = [{'text': 'Shared lyric'}, {'text': 'Moved here by the user'}]
    added = {**intro, 'id': 'new-ending', 'name': 'New ending', 'lyrics': [{'text':'Outside the review'}]}
    s['arrangement']['sections'].append(added)
    saved = document.change(before['revision'], before['value'])
    anchors = [
        {'seconds': i * .5, 'section_id': sid, 'bar': j // 4 + 1, 'beat': j % 4 + 1}
        for sid, first, count in [('intro', 0, 4), ('verse', 4, 8), ('new-ending', 12, 4)]
        for j, i in enumerate(range(first, first + count))
    ]
    repair.context = lambda song: {'anchors': anchors}
    repair.songs.reference = SimpleNamespace(store=SimpleNamespace(
        retain=lambda song: tmp_path, asset=lambda song: (tmp_path, {'decoded_duration_seconds': 12})))
    supplied = []

    async def measured(reference, rows, bounds, folder):
        supplied.append([row['text'] for row in rows])
        return {index: {'accepted': True, 'start_seconds': onset}
                for index, onset in enumerate([1.5, 3][:len(rows)], 1)}

    async def chords(*args):
        return {'events': [], 'unresolved': []}

    monkeypatch.setattr('studio.timing_repair.research', measured)
    monkeypatch.setattr('studio.timing_repair.research_chords', chords)
    started = await repair.command({'action': 'timing-repair-start', 'song_id': s['id'],
                                    'revision': saved['revision'], 'section_ids': ['intro', 'verse']})
    await repair.tasks[started['id']]
    job = repair.read(started['id'])
    assert supplied == [['Shared lyric'], ['Shared lyric', 'Moved here by the user']]
    first, second = job['sections']
    assert first['rows'][0]['status'] == second['rows'][0]['status'] == 'unresolved'
    assert all('matching proposal' in section['rows'][0]['reasons'][0] for section in (first, second))
    assert second['rows'][1]['status'] == 'proposed'
    assert document.read() == saved
    request = {'id': started['id'], 'revision': saved['revision']}
    await repair.command({**request, 'action':'timing-repair-review', 'item':'verse:lyric:1', 'choice':'accept'})
    await repair.command({**request, 'action':'timing-repair-apply-selected'})
    sections = document.read()['value']['songs'][0]['arrangement']['sections']
    assert sections[0] == intro and sections[2] == added
    assert sections[1]['bars'] == verse['bars']
    assert [row['text'] for row in sections[1]['lyrics']] == [row['text'] for row in verse['lyrics']]
    assert sections[1]['lyrics'][1]['repair_position']['start'] == .5


async def test_inspect_reopens_latest_job_containing_requested_section(tmp_path):
    repair, original, document = manager(tmp_path)
    for suffix, section_ids, mtime in [('b', ['intro', 'verse'], 100), ('c', ['intro'], 200)]:
        identifier = suffix * 32
        path = repair.path(identifier) / 'job.json'
        path.parent.mkdir()
        atomic_json(path, {**original, 'id': identifier, 'version': 2, 'section_ids': section_ids})
        os.utime(path, (mtime, mtime))
    request = {'action': 'timing-repair-inspect', 'song': document.read()['value']['songs'][0]}
    assert (await repair.command(request))['latest']['section_ids'] == ['intro']
    assert (await repair.command({**request, 'section_id': 'verse'}))['latest']['section_ids'] == ['intro', 'verse']


async def test_timing_review_requires_a_matching_map_after_adding_a_section(tmp_path):
    _, _, document = manager(tmp_path)
    current = document.read()
    s = current['value']['songs'][0]
    s['arrangement']['sections'].append({**s['arrangement']['sections'][0], 'id': 'added'})
    current = document.change(current['revision'], current['value'])
    store = SimpleNamespace(status=lambda song: {'timing': 'missing', 'asset': 'retained'})
    studio = SimpleNamespace(lock=asyncio.Lock(), _require_idle=lambda: None,
                             config=SimpleNamespace(routing_backup=tmp_path/'routing.json'))
    repair = TimingRepair(SimpleNamespace(studio=studio, document=document, reference=SimpleNamespace(store=store)))
    with pytest.raises(Exception, match='Prepare the retained reference timing map'):
        await repair.command({'action':'timing-repair-start', 'song_id':s['id'],
                              'revision':current['revision'], 'section_ids':['added']})
    assert not repair.tasks
    assert document.read() == current


def test_detects_edits_and_suppresses_obsolete_highlighting_without_moving_content():
    from studio.timing_health import invalidate,health,signature
    s,_,_=example();section=s['arrangement']['sections'][1]
    section['lyrics'][0].update(start_seconds=4,start_bar=3,start_beat=1)
    section['timing_checked_signature']=signature(s,section)
    old=copy.deepcopy(s);s['arrangement']['sections'][0]['bars']=3
    invalidate(old,s)
    assert section['timing_invalidated']
    assert section['lyrics'][0]['text']==old['arrangement']['sections'][1]['lyrics'][0]['text']
    assert section['lyrics'][0]['start_seconds']==4
    assert section['lyrics'][0]['repair_position']['start'] is None
    assert 'verse' in health(s)['affected_ids']
    renamed=copy.deepcopy(old);renamed['title']='New title';invalidate(old,renamed)
    assert renamed['arrangement']==old['arrangement']


async def test_batch_accept_preserves_structure_and_undoes_chord_research(tmp_path):
    repair,job,document=manager(tmp_path);before=document.read()
    job.update(version=2,sections=[{'section_id':'verse','name':'Verse 1','rows':job['rows'],
        'chords':{'events':[{'chord':'C','bar':1,'beat':1,'start_seconds':4,'timing_basis':'estimated','source_url':None,'repair_position':{'start':0,'end':1}}],'unresolved':[]}}])
    atomic_json(repair.path(job['id'])/'job.json',job)
    with pytest.raises(Exception, match='Whole-batch acceptance is disabled'):
        await repair.command({'action':'timing-repair-apply','id':job['id'],'revision':before['revision']})
    job['choices']={'verse:chord:0':'accept'}
    atomic_json(repair.path(job['id'])/'job.json',job)
    await repair.command({'action':'timing-repair-apply-selected','id':job['id'],'revision':before['revision']})
    after=document.read();song=after['value']['songs'][0]
    assert [(s['id'],s['bars'],[r['text'] for r in s['lyrics']]) for s in song['arrangement']['sections']]==[(s['id'],s['bars'],[r['text'] for r in s['lyrics']]) for s in job['song']['arrangement']['sections']]
    assert song['arrangement']['sections'][1]['chords'][0]['chord']=='C'
    document.change(after['revision'],action='undo')
    assert document.read()['value']==before['value']
