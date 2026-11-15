import asyncio
import copy
from types import SimpleNamespace
import pytest
from studio.edits import Document, EditConflict
from studio.storage import atomic_json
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


def test_unmapped_range_and_unstable_result_are_unresolved():
    s,m,d=example();m['review']={'unmapped_ranges':[{'start':4.8,'end':5.2}]}
    d[1]['accepted']=False
    assert all(r['status']=='unresolved' for r in proposals(s,m,'verse',d))


def manager(tmp_path):
    s,m,d=example()
    document=Document(tmp_path/'songs.json',{'version':1,'songs':[s]})
    studio=SimpleNamespace(lock=asyncio.Lock(),_require_idle=lambda:None,
        config=SimpleNamespace(routing_backup=tmp_path/'state'/'routing.json'),storage=SimpleNamespace(check=lambda:None))
    songs=SimpleNamespace(studio=studio,document=document,read=document.read)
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
