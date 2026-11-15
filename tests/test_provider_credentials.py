import json,os
from unittest.mock import AsyncMock
import pytest
from aiohttp.test_utils import TestClient,TestServer
from studio.provider_credentials import ProviderStore
from studio.storage import StudioError
from studio.ai_settings import SETTINGS
from studio.web import create_app

OPENAI='sk-proj-'+('testonly'*8)
REPLICATE='r8_'+('testonly'*6)
ELEVEN='testonly'*8
PHRASE='unit testing passphrase only'
HEADERS={'X-Studio-Client':'1'}

def test_provider_encryption_rotation_and_no_secret_inventory(tmp_path):
    store=ProviderStore(tmp_path,master=b'x'*32)
    first=store.save('replicate',REPLICATE,'First key')
    old=store.path('replicate').read_bytes()
    assert REPLICATE.encode() not in old
    assert REPLICATE not in json.dumps(first)
    store.save('elevenlabs',ELEVEN,'Alignment')
    store.save('replicate',REPLICATE+'new','Replacement')
    assert store.load('replicate')['key']==REPLICATE+'new'
    assert store.load('elevenlabs')['key']==ELEVEN
    assert store.status('replicate')['fingerprint']!=first['fingerprint']
    store.remove('replicate')
    assert not store.configured('replicate') and store.configured('elevenlabs')

def test_provider_tampering_and_recording_drive_rejected(tmp_path):
    store=ProviderStore(tmp_path,master=b'x'*32);store.save('elevenlabs',ELEVEN,'Test')
    data=json.loads(store.path('elevenlabs').read_text());data['ciphertext']='AAAA'
    store.path('elevenlabs').write_text(json.dumps(data))
    with pytest.raises(StudioError):store.load('elevenlabs')
    with pytest.raises(StudioError):ProviderStore(tmp_path,tmp_path,master=b'x'*32).save('replicate',REPLICATE,'Unsafe')

async def test_rotation_requires_unlock_and_passphrase_and_rejects_bad_key(config,fake_engine,monkeypatch):
    check=AsyncMock(return_value={'reachable':True,'message':'Key accepted'})
    monkeypatch.setattr('studio.ai_settings.check_key',check)
    app=create_app(config,fake_engine);manager=app[SETTINGS]
    manager.providers._master=b'x'*32
    manager.store.save(OPENAI,PHRASE);manager.providers.save('replicate',REPLICATE,'Original')
    async with TestClient(TestServer(app)) as client:
        payload={'provider':'replicate','api_key':REPLICATE+'new','label':'Replacement','passphrase':PHRASE}
        response=await client.post('/api/openai/connection-save',json=payload,headers=HEADERS)
        assert response.status==401;check.assert_not_awaited()
        await client.post('/api/openai/unlock',json={'passphrase':PHRASE},headers=HEADERS)
        response=await client.post('/api/openai/connection-save',json={**payload,'passphrase':'wrong long passphrase'},headers=HEADERS)
        assert response.status==401;check.assert_not_awaited()
        check.side_effect=StudioError('Provider rejected replacement',502)
        response=await client.post('/api/openai/connection-save',json=payload,headers=HEADERS)
        assert response.status==502 and manager.providers.load('replicate')['key']==REPLICATE
        check.side_effect=None
        response=await client.post('/api/openai/connection-save',json=payload,headers=HEADERS)
        assert response.status==200
        text=await response.text();assert REPLICATE not in text and PHRASE not in text
        assert manager.providers.load('replicate')['key']==REPLICATE+'new'
        response=await client.post('/api/openai/connections',json={},headers=HEADERS)
        assert response.status==200 and REPLICATE not in await response.text()
        response=await client.post('/api/openai/connection-remove',json={'provider':'replicate','passphrase':PHRASE,'confirm':True},headers=HEADERS)
        assert response.status==200 and not manager.providers.configured('replicate')
        assert manager.store.unlock(PHRASE)==OPENAI
