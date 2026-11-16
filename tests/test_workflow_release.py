import asyncio
import copy
from pathlib import Path
import os
import threading

import pytest
from studio import backups, edits
from studio.backups import Backups
from studio.edits import Document, EditConflict
from studio.service import Studio
from studio.storage import Storage, StudioError, atomic_json, read_json, track_filename
from studio.shows import Shows
from test_service import record, PAYLOAD


def test_document_revisions_history_external_edit_and_restart(tmp_path):
    path=tmp_path/'notes.json'
    document=Document(path, {'notes':''})
    first=document.read()
    assert not list(tmp_path.iterdir())
    document.change(first['revision'], {'notes':'A'})
    second=document.read()
    with pytest.raises(EditConflict): document.change(first['revision'], {'notes':'stale'})
    document.change(second['revision'], action='undo')
    undone=document.read()
    assert undone['value']==first['value'] and undone['revision']!=first['revision']
    document.change(undone['revision'],action='redo')
    assert Document(path,{}).read()['value']=={'notes':'A'}
    atomic_json(path, {'notes':''})  # An external edit back to an earlier value.
    external=document.read()
    assert external['revision']!=document.state()['base_hash']
    assert external['value']=={'notes':''}
    document.change(external['revision'],{'notes':'branch'})
    assert not document.read()['can_redo']
    for i in range(55): document.change(document.read()['revision'],{'notes':str(i)})
    assert len(document.read()['history'])==50


def test_journal_survives_interrupted_mirror(tmp_path,monkeypatch):
    path=tmp_path/'notes.json'
    doc=Document(path,{})
    atomic=edits.atomic_json
    def fail(target,value,**kwargs):
        if target==path: raise OSError('power loss')
        atomic(target,value,**kwargs)
    monkeypatch.setattr(edits,'atomic_json',fail)
    with pytest.raises(OSError):doc.change(doc.read()['revision'],{'saved':True})
    assert Document(path,{}).read()['value']=={'saved':True}


async def test_annotation_conflict_undo_while_playing_and_generation_guard(config,fake_engine):
    studio=Studio(config,fake_engine)
    await record(studio)
    take=studio.take_detail(**studio.loaded)
    request={**studio.loaded,'generation':take['generation'],'annotations':{**take['annotations'],'markers':[{'name':'Snare','seconds':0,'end_seconds':.09}]}}
    await studio.command('play',{})
    first=await studio.command('annotations',request)
    engine_calls=list(fake_engine.calls)
    with pytest.raises(EditConflict):await studio.command('annotations',request)
    undone=await studio.command('annotations',{**request,'action':'undo','revision':first['revision']})
    assert undone['markers']==[] and fake_engine.calls==engine_calls
    restored=await studio.command('annotations',{**request,'action':'redo','revision':undone['revision']})
    assert restored['markers'][0]['name']=='Snare'
    with pytest.raises(EditConflict):await studio.command('annotations',{**request,'generation':'old','revision':restored['revision']})
    results=await asyncio.gather(*(studio.command('annotations',{**request,'annotations':{**restored,'notes':str(i)}}) for i in range(2)),return_exceptions=True)
    assert sum(isinstance(x,EditConflict) for x in results)==1


async def test_shows_revision_checklist_no_audio_and_stale_targets(config,fake_engine):
    studio=Studio(config,fake_engine)
    await record(studio)
    manifest=studio.take_detail(**studio.loaded)
    view=await studio.command('shows',{})
    target={**studio.loaded,'generation':manifest['generation'],'start':0,'end':.09}
    shows=[{'name':'Friday show','items':[{'name':'Snare','target':target,'status':'pending'}]}]
    view=await studio.command('shows',{'action':'save','shows':shows,'revision':view['revision']})
    before=list(fake_engine.calls)
    values=copy.deepcopy(view['shows']);values[0]['items'][0]['status']='checked'
    changed=await studio.command('shows',{'action':'save','shows':values,'revision':view['revision']})
    assert before==fake_engine.calls
    with pytest.raises(EditConflict):await studio.command('shows',{'action':'save','shows':values,'revision':view['revision']})
    result=await studio.command('show-section',{'target':target})
    assert result['loop']['start']==0 and fake_engine.calls==before and studio.state=='idle'
    await studio.command('rename',{**studio.loaded,'name':'Snare take'})
    latest=await studio.command('shows',{})
    assert latest['shows'][0]['items'][0]['target']['take']=='Snare take'
    target=latest['shows'][0]['items'][0]['target']
    await studio.command('arm',{**PAYLOAD,'mode':'overwrite','take':'Snare take'})
    await studio.command('start',{});await studio.command('stop',{})
    with pytest.raises(StudioError,match='replaced'):await studio.command('show-section',{'target':target})
    assert Shows(studio.storage).read()['shows'][0]['items'][0]['status']=='checked'


@pytest.fixture
def backup(config,tmp_path,monkeypatch):
    mount=tmp_path/'backup-drive';mount.mkdir()
    b=Backups(Storage(config),tmp_path/'state')
    monkeypatch.setattr(b,'destination',lambda path=None,binding=True:(mount,mount.stat().st_dev,{'source':'TEST','fstype':'ext4'}))
    b.configure(str(mount),True)
    return b,mount


async def test_backup_create_readback_restore_and_corruption(config,fake_engine,backup):
    studio=Studio(config,fake_engine);await record(studio)
    take=studio.take_detail(**studio.loaded)
    await studio.command('annotations',{**studio.loaded,'generation':take['generation'],'annotations':{**take['annotations'],'notes':'Preserve me','markers':[{'name':'Section','seconds':0,'end_seconds':.09}]}})
    b,mount=backup
    b.job={'state':'running'}
    result=b.run('create',{})
    assert result['state']=='complete'
    key=result['result']['snapshot'];snapshots=b.list()
    assert snapshots[0]['id']==key and len(snapshots[0]['takes'])==1
    b.verify(key)
    before=studio.storage.manifest(**studio.loaded)
    restored=b.restore(key,'Band','take-0001','Band')
    assert restored['take']=='take-0002'
    after=studio.take_detail('Band','take-0002')
    assert after['annotations']['notes']=='Preserve me' and after['annotations']['can_undo']
    assert after['frames']==take['frames']
    assert studio.storage.manifest('Band','take-0001')==before
    folder=mount/b.DIRECTORY/key
    manifest=read_json(folder/'snapshot.json')
    name=next(n for n in manifest['files'] if n.endswith('.wav'))
    path=folder/'files'/name
    raw=path.read_bytes();path.write_bytes(raw[:-1]+bytes([raw[-1]^255]))
    with pytest.raises(StudioError,match='verification'):b.verify(key)
    with pytest.raises(StudioError,match='damaged'):b.restore(key,'Band','take-0001','Band')
    assert studio.storage.next_take('Band')=='take-0003'


async def test_backup_covers_mix_history_and_room_documents_without_applying_levels(config,fake_engine,backup):
    from test_mix_audition import payload
    studio=Studio(config,fake_engine);await record(studio)
    take=studio.take_detail(**studio.loaded);p=payload(take);p['mix']['master_db']=-8
    await studio.command('mix',p)
    b,mount=backup
    room=Document(b.state_dir/'room-control'/'console-main.json',{'groups':[]})
    room.path.parent.mkdir(parents=True)
    room.change(room.read()['revision'],{'groups':[{'name':'Drums'}]})
    result=b.run('create',{});assert result['state']=='complete'
    key=result['result']['snapshot'];b.verify(key)
    manifest=read_json(mount/b.DIRECTORY/key/'snapshot.json')
    assert '.room-control/console-main.json' in manifest['files']
    assert '.room-control/.console-main.history.json' in manifest['files']
    before=list(fake_engine.calls);saved_room=room.read()
    restored=b.restore(key,'Band','take-0001','Band')
    after=studio.take_detail('Band',restored['take'])
    assert after['mix']['master_db']==-8 and after['mix_history']['can_undo']
    assert room.read()==saved_room and fake_engine.calls==before


async def test_backup_cancel_full_drive_source_change_and_failed_readback(config,fake_engine,backup,monkeypatch):
    studio=Studio(config,fake_engine);await record(studio)
    b,mount=backup
    original=b.copy_file
    def change_source(source,target):
        result=original(source,target)
        source.touch()
        return result
    monkeypatch.setattr(b,'copy_file',change_source)
    with pytest.raises(StudioError,match='changed'):b.create()
    assert b.list()==[]
    monkeypatch.setattr(b,'copy_file',original)
    b.cancel.set()
    with pytest.raises(InterruptedError):b.create()
    assert b.list()==[]
    b.cancel.clear()
    monkeypatch.setattr(backups.shutil,'disk_usage',lambda p:type('Usage',(),{'free':0})())
    with pytest.raises(StudioError,match='space'):b.create()
    assert b.list()==[]


def test_backup_disabled_by_default_mount_identity_and_saved_offline_notice(config,tmp_path,monkeypatch):
    b=Backups(Storage(config),tmp_path/'settings')
    assert b.settings['enabled'] is False
    b.configure('/mnt/missing-backup',False)
    assert not b.refresh()['available']
    restarted=Backups(Storage(config),tmp_path/'settings')
    assert restarted.settings['path']=='/mnt/missing-backup' and not restarted.refresh()['available']
    def inspect(path):
        return {'target':str(path),'device':1 if str(path)=='/mnt/backup' else 2,'uuid':'UUID','fstype':'ext4','source':'/dev/sdb1','options':'rw'}
    b.inspect=inspect
    monkeypatch.setattr(backups,'physical_device',lambda d:str(d))
    monkeypatch.setattr(backups.os,'access',lambda *a:True)
    monkeypatch.setattr(backups.shutil,'disk_usage',lambda p:type('Usage',(),{'free':10**12})())
    b.configure('/mnt/backup',True)
    assert b.refresh()['available']
    b.inspect=lambda path:{**inspect(path),'uuid':'different'}
    assert not b.refresh()['available']
    b.inspect=lambda path:{**inspect(path),'device':2}
    with pytest.raises(StudioError,match='separate'):b.configure('/mnt/backup',True)
    b.inspect=lambda path:{**inspect(path),'target':'/'}
    with pytest.raises(StudioError,match='unmounted'):b.configure('/mnt/backup',True)


async def test_backup_job_serializes_transport_and_can_cancel(config,fake_engine,backup,monkeypatch):
    studio=Studio(config,fake_engine);await record(studio)
    b,_=backup;studio.backups=b
    entered=threading.Event()
    def work():
        entered.set()
        b.cancel.wait(5)
        b.cancelled()
    monkeypatch.setattr(b,'create',work)
    await studio.command('backup',{'action':'create'})
    await asyncio.to_thread(entered.wait,2)
    assert studio.state=='backing-up'
    for command,payload in [('arm',PAYLOAD),('play',{}),('stop',{}),('appliance',{'action':'shutdown','confirmed':True})]:
        with pytest.raises(StudioError):await studio.command(command,payload)
    await studio.command('backup-cancel',{})
    await studio.backup_task
    assert studio.state=='idle' and b.job['state']=='cancelled'


async def test_http_conflicts_leave_saved_data_and_return_explicit_code(config,fake_engine):
    from aiohttp.test_utils import TestClient, TestServer
    from studio.web import create_app, STUDIO
    async with TestClient(TestServer(create_app(config,fake_engine))) as client:
        studio=client.server.app[STUDIO];await record(studio)
        detail=await (await client.get('/api/takes/Band/take-0001')).json()
        payload={**studio.loaded,'generation':detail['generation'],'annotations':{**detail['annotations'],'notes':'Browser A'}}
        headers={'X-Studio-Client':'1'}
        a=await client.post('/api/annotations',json=payload,headers=headers)
        assert a.status==200
        payload['annotations']['notes']='Browser B draft'
        b=await client.post('/api/annotations',json=payload,headers=headers)
        assert b.status==409 and (await b.json())['code']=='edit_conflict'
        latest=await (await client.get('/api/takes/Band/take-0001')).json()
        assert latest['annotations']['notes']=='Browser A'
        revision=(await (await client.post('/api/library',json={},headers=headers)).json())['revision']
        payload={'revision':revision,'playlists':[{'name':'Set','entries':[]}]}
        assert (await client.post('/api/playlists',json=payload,headers=headers)).status==200
        assert (await client.post('/api/playlists',json=payload,headers=headers)).status==409


async def test_backup_readback_failure_interruption_and_symlink_escape(config,fake_engine,backup,monkeypatch,tmp_path):
    studio=Studio(config,fake_engine);await record(studio)
    b,mount=backup
    original=b.hash_file
    monkeypatch.setattr(b,'hash_file',lambda path:'0'*64)
    result=b.run('create',{})
    assert result['state']=='failed' and b.list()==[]
    monkeypatch.setattr(b,'hash_file',original)
    b.job={'state':'running'};atomic_json(b.job_path,b.job)
    assert Backups(studio.storage,b.state_dir).job['state']=='interrupted'
    path=studio.storage.generation(**studio.loaded)/'annotations.json'
    outside=tmp_path/'external.json';outside.write_text('{}')
    path.symlink_to(outside)
    with pytest.raises(StudioError): b.create()
    assert b.list()==[] and outside.read_text()=='{}'


def test_mount_anchor_does_not_follow_replaced_mountpoint(backup,tmp_path):
    b,mount=backup
    with b.mounted() as pinned:
        mount.rename(tmp_path/'detached')
        mount.mkdir()
        (pinned/'test.txt').write_text('anchored')
        assert not (mount/'test.txt').exists()
        assert (tmp_path/'detached'/'test.txt').read_text()=='anchored'
