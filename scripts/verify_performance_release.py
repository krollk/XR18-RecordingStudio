"""Run on Pi with installed venv: read-only live checks and disposable metadata edits."""
import asyncio
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, '/opt/xr18-studio/current')
from aiohttp import ClientSession
from studio.edits import Document
from studio.storage import atomic_json
from studio.storage import Storage, StudioError
from studio.config import Config
from studio.songs import Songs


async def main():
    async with ClientSession(headers={'X-Studio-Client':'1'}) as client:
        async def get(path):
            async with client.get('http://127.0.0.1:8080/api/'+path) as r:
                r.raise_for_status(); return await r.json()
        async def songs(payload):
            async with client.post('http://127.0.0.1:8080/api/songs',json=payload) as r:
                r.raise_for_status(); return await r.json()
        status=await get('status')
        assert status['state']=='idle' and not status['armed'] and status['engine_online']
        assert status['engine']['capture_queue_capacity_blocks']==128
        full=await songs({'action':'read'})
        catalog=await songs({'action':'read','view':'catalog'})
        assert len(full['songs'])==len(catalog['songs'])
        assert all(s['_catalog'] for s in catalog['songs'])
        assert full['revision']==catalog['revision']
        summaries=await songs({'action':'reference-summaries','song_ids':[s['id'] for s in full['songs']]})
        assert len(summaries['summaries'])==len(full['songs'])
        assert all('error' not in v and not v['anchors'] for v in summaries['summaries'].values())
        song=full['songs'][0]
        reference=await songs({'action':'reference-status','song':song})
        unchanged=await songs({'action':'reference-status','song':song,'if_revision':reference['status_revision']})
        assert unchanged['unchanged']
        for _ in range(2):
            async with client.ws_connect('http://127.0.0.1:8080/ws?compact_status=1') as ws:
                first=await ws.receive_json(timeout=5)
                assert 'appliance' in first
                frames=[await ws.receive_json(timeout=5) for _ in range(3)]
                assert any(f.get('status_partial') and 'appliance' not in f for f in frames)
        sessions=await get('sessions')
        # Metadata paths remain behind the normal API; never print names/content.
        assert isinstance(sessions['sessions'],list)
        assert await songs({'action':'read'})==full
    with tempfile.TemporaryDirectory(prefix='xrsm18-verify-') as folder:
        path=Path(folder)/'document.json'
        d=Document(path,{'value':'before'})
        initial=d.read()
        saved=d.change(initial['revision'],{'value':'after'})
        assert Document(path,{}).read()['value']=={'value':'after'}
        assert d.change(saved['revision'],action='undo')['value']=={'value':'before'}
        atomic_json(path,{'value':'external'})
        assert d.read()['value']=={'value':'external'}
        cfg=Config(drive=Path(folder),require_mount=False,reserve_bytes=0,
                   routing_backup=Path(folder)/'state/routing.json')
        isolated=Songs(SimpleNamespace(config=cfg,storage=Storage(cfg),state='idle',lock=asyncio.Lock()))
        empty=await isolated.command({'action':'read'})
        fixture={'id':'test','title':'Temporary validation','artist':'','recording':'',
                 'bpm':120,'key':'C','meter':'4/4','pulse':'written','arrangement':None}
        saved=await isolated.command({'action':'save','revision':empty['revision'],'songs':[fixture]})
        assert isolated.saved_song('test')['title']==fixture['title']
        compact=await isolated.command({'action':'read','view':'catalog'})
        try:
            await isolated.command({'action':'save','revision':saved['revision'],'songs':compact['songs']})
        except StudioError as error: assert error.status==409
        else: raise AssertionError('Compact records must not be saved')
        assert Document(isolated.document.path,{}).read()['value']['songs'][0]['id']=='test'
        restored=await isolated.command({'action':'undo','revision':saved['revision']})
        assert restored['songs']==[]
    print(json.dumps({'live_api_checks':True,'songs':len(full['songs']),
        'compact_ws_and_reconnect':True,'conditional_reference':True,
        'disposable_save_reopen_undo_external_edit':True,'live_library_unchanged':True,
        'disposable_songs_command_save_undo_and_catalog_rejection':True,
        'native_telemetry_available':True,'state':status['state']}))


asyncio.run(main())
