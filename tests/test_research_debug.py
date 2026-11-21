import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from studio.ai_settings import SETTINGS
from studio.song_lookup import EFFORTS, MODES, LookupFailure, lookup_song, trace_entry
from studio.web import create_app
from test_openai_settings import KEY, HEADERS, save_payload
from test_songs import source_map

QUERY = {"title": "Song", "artist": "Artist", "recording": "Studio"}

async def test_request_deadline_is_reported_as_timeout_not_connectivity(monkeypatch):
    from studio.song_lookup import openai_request
    from studio.storage import StudioError
    class TimedOutSession:
        async def __aenter__(self): raise TimeoutError()
        async def __aexit__(self, *args): pass
    monkeypatch.setattr('studio.song_lookup.aiohttp.ClientSession', lambda **kwargs: TimedOutSession())
    with pytest.raises(StudioError, match='did not finish within three minutes'):
        await openai_request(KEY, 'POST', '/responses', {})

def test_debug_redacts_escaped_secrets_and_preserves_normal_raw_format():
    entries = []
    body = '{"error":"' + ''.join('\\u%04x' % ord(c) for c in KEY) + '","authorization":"other secret"}'
    trace_entry(entries, KEY, "response", body)
    assert json.loads(entries[0]['body']) == {'error': '[REDACTED]', 'authorization': '[REDACTED]'}
    clean = '{ "message" : "unchanged raw formatting" }'
    trace_entry(entries, KEY, "response", clean)
    assert entries[1]['body'] == clean

def completed():
    return {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(source_map())}]}]}

@pytest.mark.parametrize("model,effort,mode", [(model, effort, mode) for model, efforts in EFFORTS.items() for effort in efforts for mode in MODES])
async def test_supported_model_effort_and_mode_payloads(model, effort, mode):
    provider = AsyncMock(return_value=completed())
    result = await lookup_song(KEY, {**QUERY, "model": model, "effort": effort, "mode": mode}, provider)
    payload = provider.call_args.args[3]
    assert payload["model"] == model
    assert payload["reasoning"] == {"effort": effort, **({"mode": "pro"} if mode == "pro" else {})}
    assert "debug" not in result and "trace" not in provider.call_args.kwargs
    assert result["mode"] == mode and result["effort"] == effort

async def test_debug_request_and_raw_response_success():
    raw = completed()
    raw["provider_metadata"] = {"echoed_key": KEY}
    provider = AsyncMock(return_value=raw)
    result = await lookup_song(KEY, {**QUERY, "debug": True, "prompt": "Custom request"}, provider)
    assert [entry["event"] for entry in result["debug"]] == ["request", "response", "validation"]
    request = json.loads(result["debug"][0]["body"])
    assert request["input"].startswith("Custom request\n\nRecording metadata")
    assert request["instructions"] and request["text"]["format"]["strict"]
    assert json.loads(result["debug"][1]["body"])["provider_metadata"]["echoed_key"] == "[REDACTED]"
    assert KEY not in json.dumps(result) and "debug" not in result["song"]
    assert "debug" not in request and "Authorization" not in request

@pytest.mark.parametrize("response", [{"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}},
    {"status": "completed", "output": [{"type": "message", "content": [{"type": "refusal"}]}]},
    {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": "not JSON"}]}]},
    {"status": "completed", "output": None}])
async def test_debug_preserves_failed_response(response):
    with pytest.raises(LookupFailure) as failure:
        await lookup_song(KEY, {**QUERY, "debug": True}, AsyncMock(return_value=response))
    assert [entry["event"] for entry in failure.value.trace] == ["request", "response", "error"]
    assert json.loads(failure.value.trace[1]["body"]) == response

@pytest.mark.parametrize("status,body", [(401, 'Provider error: ' + KEY), (200, 'not JSON: ' + KEY),
                                       (200, 'x' * (1024 * 1024 + 1))])
async def test_wire_response_debug_errors_redacted_bounded_and_not_logged(status, body, monkeypatch, caplog):
    provider = web.Application()
    async def reply(request):
        assert request.headers["Authorization"] == "Bearer " + KEY
        return web.Response(status=status, text=body)
    provider.router.add_post('/v1/responses', reply)
    async with TestServer(provider) as remote:
        monkeypatch.setattr('studio.song_lookup.API_ORIGIN', str(remote.make_url('/v1')))
        with pytest.raises(LookupFailure) as failure:
            await lookup_song(KEY, {**QUERY, "debug": True})
    trace = failure.value.trace
    raw = next(entry for entry in trace if entry["event"] == "response")
    assert raw["status"] == status
    assert KEY not in json.dumps(trace) and KEY not in caplog.text
    assert len(raw["body"].encode()) <= 1024 * 1024
    assert raw.get("truncated", False) == (len(body) > 1024 * 1024)

async def test_debug_failure_is_request_scoped_and_not_broadcast(config, fake_engine, monkeypatch):
    app = create_app(config, fake_engine)
    app[SETTINGS].providers._master = b"x" * 32
    started, finish = asyncio.Event(), asyncio.Event()
    async def research(key, query):
        assert query["debug"] is True
        started.set()
        await finish.wait()
        return await lookup_song(key, query, AsyncMock(return_value={"status": "incomplete"}))
    monkeypatch.setattr('studio.ai_settings.lookup_song', research)
    async with TestClient(TestServer(app)) as client:
        assert (await client.post('/api/openai/lookup', json={**QUERY, 'debug': True}, headers=HEADERS)).status == 401
        await client.post('/api/openai/save', json=save_payload(), headers=HEADERS)
        task = asyncio.create_task(client.post('/api/openai/lookup', json={**QUERY, 'debug': True}, headers=HEADERS))
        await asyncio.wait_for(started.wait(), 3)
        await client.post('/api/openai/remove', json={'confirm': True}, headers=HEADERS)
        finish.set()
        response = await task
        assert response.status == 401 and 'debug' not in await response.json()
        await client.post('/api/openai/save', json=save_payload(), headers=HEADERS)
        app[SETTINGS].lookup_attempts.clear()
        response = await client.post('/api/openai/lookup', json={**QUERY, 'debug': True}, headers=HEADERS)
        assert response.status == 502
        trace = (await response.json())['debug']
        assert [entry['event'] for entry in trace] == ['request', 'response', 'error']
        assert KEY not in json.dumps(trace)
        for path in ('/api/status', '/api/openai/status', '/api/openai/options'):
            response = await client.get(path)
            assert '"debug"' not in await response.text()
