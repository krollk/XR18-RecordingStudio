import asyncio
from dataclasses import replace
import json
import os
import importlib.util
from pathlib import Path
import ssl
from unittest.mock import AsyncMock

from aiohttp.test_utils import TestClient, TestServer, make_mocked_request
from aiohttp import ClientSession, TCPConnector, web
import pytest

from studio.ai_credentials import CredentialStore
from studio.ai_settings import SETTINGS, local_connection, protected_connection, register_ai, require_key_admin
from studio.song_lookup import (MODEL, PROMPT, MAX_PROMPT_LENGTH, EFFORTS, MODES,
                                LookupFailure, cited_answer, lookup_song, openai_request)
from studio.song_research_budget import WEB_MODEL
from studio.storage import StudioError
from studio.web import create_app
from studio.web import start_web_sites
from studio.config import Config

KEY = "sk-proj-" + "test-only-not-a-real-key" * 3
PHRASE = "test passphrase for the studio only"
HEADERS = {"X-Studio-Client": "1"}

@pytest.fixture(autouse=True)
def private_vault(tmp_path, monkeypatch):
    directory = tmp_path / "service-credentials"
    directory.mkdir()
    (directory / "provider-vault-key").write_bytes(b"test-only-vault-key".ljust(32, b"x"))
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(directory))


def test_https_environment_defaults_preserve_legacy_config(tmp_path, monkeypatch):
    path = tmp_path / "studio.toml"
    path.write_text('[studio]\ndrive = "/mnt/xr18"\n')
    for name in ("XR18_TLS_CERT", "XR18_TLS_KEY", "XR18_TLS_PORT"):
        monkeypatch.delenv(name, raising=False)
    assert Config.load(path).tls_cert == ""
    monkeypatch.setenv("XR18_TLS_CERT", "/etc/xr18-studio/tls/server.crt")
    with pytest.raises(ValueError, match="both"):
        Config.load(path)
    monkeypatch.setenv("XR18_TLS_KEY", "/etc/xr18-studio/tls/server.key")
    monkeypatch.setenv("XR18_TLS_PORT", "8443")
    assert Config.load(path).tls_port == 8443
    assert Config.load(path).tls_cert.endswith("server.crt")
    path.write_text('[studio]\ndrive = "/mnt/xr18"\ntls_port = 9443\n')
    assert Config.load(path).tls_port == 9443
    monkeypatch.setenv("XR18_TLS_PORT", "8080")
    path.write_text('[studio]\ndrive = "/mnt/xr18"\n')
    with pytest.raises(ValueError, match="different"):
        Config.load(path)


def save_payload(key=KEY):
    return {"api_key": key, "billing_acknowledged": True}


async def test_stem_controls_use_the_launching_apps_jobs(config, fake_engine, monkeypatch):
    # Like python -m studio.web, this executes the module with a second identity.
    # We can start its app without invoking the CLI or a cloud request.
    spec = importlib.util.spec_from_file_location("studio._service_entrypoint_test", create_app.__code__.co_filename)
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)
    app = entry.create_app(config, fake_engine)
    jobs = app[entry.STUDIO].songs.stems
    start = AsyncMock(return_value={"status": "queued"})
    cancel = AsyncMock(return_value={"status": "cancelled"})
    monkeypatch.setattr(jobs, "start", start)
    monkeypatch.setattr(jobs, "cancel", cancel)
    async with TestClient(TestServer(app)) as client:
        payload = {"song_id": "saved-song"}
        locked = await client.post("/api/openai/stems-start", json=payload, headers=HEADERS)
        assert locked.status == 401
        start.assert_not_awaited()
        assert (await client.post("/api/openai/save", json=save_payload(), headers=HEADERS)).status == 200
        for action in ("start", "retry", "cancel"):
            response = await client.post("/api/openai/stems-" + action, json=payload, headers=HEADERS)
            assert response.status == 200, await response.text()
        resume_id = "a" * 32
        for value, status in ((None, 400), (resume_id, 200)):
            response = await client.post("/api/openai/stems-retry", json={**payload, "resume_job_id": value}, headers=HEADERS)
            assert response.status == status, await response.text()
        response = await client.post("/api/openai/stems-start", json={**payload, "output_format": "mp3"}, headers=HEADERS)
        assert response.status == 200, await response.text()
        assert [call.args for call in start.await_args_list] == [("saved-song",)] * 4
        assert [call.kwargs for call in start.await_args_list] == [
            {"retry": False, "resume_id": None, "output_format": None},
            {"retry": True, "resume_id": None, "output_format": None},
            {"retry": True, "resume_id": resume_id, "output_format": None},
            {"retry": False, "resume_id": None, "output_format": "mp3"}]
        cancel.assert_awaited_once_with("saved-song")
        start.side_effect = RuntimeError("private failure detail")
        response = await client.post("/api/openai/stems-start", json=payload, headers=HEADERS)
        assert response.status == 503
        assert "Replicate split" in (await response.json())["error"]
        assert "private failure detail" not in await response.text()


async def test_research_preflight_allows_the_discovery_model(config, monkeypatch):
    checked_models = []

    async def model_metadata(request):
        model = request.match_info["model"]
        checked_models.append(model)
        return web.json_response({"id": model})

    upstream = web.Application()
    upstream.router.add_get("/models/{model}", model_metadata)
    app = web.Application()
    register_ai(app, config, None)
    jobs = AsyncMock(return_value={"status": "queued"})
    monkeypatch.setattr(app[SETTINGS].cloud_jobs, "start", jobs)
    monkeypatch.setattr("studio.ai_settings.music_reachable", AsyncMock())
    query = {"title": "Fixture song", "artist": "Fixture artist"}

    async with TestServer(upstream) as provider, TestClient(TestServer(app)) as client:
        monkeypatch.setattr("studio.song_lookup.API_ORIGIN", str(provider.make_url("/")).rstrip("/"))
        saved = await client.post("/api/openai/save", json=save_payload(), headers=HEADERS)
        assert saved.status == 200

        ready = await client.post("/api/openai/research-ready", json={}, headers=HEADERS)
        assert ready.status == 200
        readiness = await ready.json()
        assert readiness["available"], readiness

        started = await client.post("/api/openai/research-start", json=query, headers=HEADERS)
        assert started.status == 200, await started.text()
        assert await started.json() == {"status": "queued"}
        assert checked_models.count(WEB_MODEL) == 2
        jobs.assert_awaited_once_with(KEY, {**query, "mode": "research"})


def test_encryption_tampering_and_storage_boundaries(tmp_path):
    store = CredentialStore(tmp_path / "state", tmp_path / "recordings")
    store.save(KEY, PHRASE)
    contents = store.path.read_text()
    assert KEY not in contents and PHRASE not in contents
    assert store.unlock(PHRASE) == KEY
    if os.name == "posix":
        assert store.path.stat().st_mode & 0o777 == 0o600
        assert store.directory.stat().st_mode & 0o777 == 0o700
    with pytest.raises(StudioError, match="incorrect"):
        store.unlock("another long passphrase")
    record = json.loads(contents)
    # Always change the ciphertext, including when its random prefix is "A".
    record["ciphertext"] = ("B" if record["ciphertext"].startswith("A") else "A") + record["ciphertext"][1:]
    store.path.write_text(json.dumps(record))
    with pytest.raises(StudioError): store.unlock(PHRASE)
    unsafe = CredentialStore(tmp_path / "recordings", tmp_path / "recordings")
    with pytest.raises(StudioError, match="outside"): unsafe.save(KEY, PHRASE)


def test_numeric_loopback_and_forwarded_headers():
    request = make_mocked_request("POST", "/api/openai/migrate", headers={"Host": "127.0.0.1:8080"})
    request = request.clone(remote="127.0.0.1")
    assert local_connection(request) and protected_connection(request)
    assert not local_connection(request.clone(remote="192.168.1.2"))
    assert not local_connection(request.clone(headers={"Host": "attacker.test"}))
    remote = request.clone(remote="192.168.1.2", headers={"Host": "xr18-soundengineer.local", "X-Forwarded-Proto": "https"})
    assert not protected_connection(remote)
    assert protected_connection(remote.clone(scheme="https"))
    with pytest.raises(StudioError, match="SSH tunnel"):
        require_key_admin(remote.clone(scheme="https"))


async def test_save_replace_remove_and_never_disclose(config, fake_engine, caplog, monkeypatch):
    monkeypatch.setattr('studio.ai_settings.openai_request',AsyncMock(return_value={'id':MODEL}))
    app = create_app(config, fake_engine)
    async with TestClient(TestServer(app)) as client:
        response = await client.post("/api/openai/save", json=save_payload(), headers=HEADERS)
        assert response.status == 200, await response.text()
        assert (await response.json())["ready"]
        assert not response.cookies
        secret_file = app[SETTINGS].store.path
        assert KEY not in secret_file.read_text()
        for endpoint in ("/api/openai/status", "/api/status"):
            response = await client.get(endpoint)
            assert KEY not in await response.text()
            assert response.headers["Cache-Control"] == "no-store"
        response = await client.post("/api/openai/test", json={}, headers=HEADERS)
        assert response.status == 200
        new_key = KEY + "changed"
        response = await client.post("/api/openai/save", json=save_payload(new_key), headers=HEADERS)
        assert response.status == 200
        assert app[SETTINGS].lookup_key() == new_key
        response = await client.post("/api/openai/remove", json={}, headers=HEADERS)
        assert response.status == 400
        response = await client.post("/api/openai/remove", json={"confirm": True}, headers=HEADERS)
        assert response.status == 200
        assert not secret_file.exists()
    assert KEY not in caplog.text and PHRASE not in caplog.text


async def test_block_http_lan_cross_origin_and_plaintext_error(config, fake_engine):
    app = create_app(config, fake_engine)
    async with TestClient(TestServer(app)) as client:
        for headers in (
            {**HEADERS, "Host": "xr18-soundengineer.local:8080"},
            {**HEADERS, "Host": "xr18-soundengineer.local:8080", "X-Forwarded-Proto": "https"},
            {**HEADERS, "Origin": "https://attacker.test"},
            {},
        ):
            response = await client.post("/api/openai/save", json=save_payload(), headers=headers)
            assert response.status == 403
        response = await client.post("/api/openai/save", data='{"api_key":"'+KEY+'" invalid',
                                     headers={**HEADERS, "Content-Type": "application/json"})
        assert response.status == 400
        assert KEY not in await response.text()
        assert not app[SETTINGS].store.configured()
        response = await client.post("/api/openai/save", json={**save_payload(), "api_key": KEY + "\n"}, headers=HEADERS)
        assert response.status == 400
        response = await client.post("/api/openai/save", json={**save_payload(), "billing_acknowledged": False}, headers=HEADERS)
        assert response.status == 400


async def test_legacy_migration_throttle_and_restart(config, fake_engine, monkeypatch):
    app = create_app(config, fake_engine)
    manager = app[SETTINGS]
    manager.store.save(KEY, PHRASE)
    original = manager.store.path.read_bytes()
    monkeypatch.setattr("studio.ai_settings.openai_request", AsyncMock(return_value={"id": MODEL}))
    async with TestClient(TestServer(app)) as client:
        status = await (await client.get("/api/openai/status")).json()
        assert status["configured"] and status["migration_required"] and not status["ready"]
        response = await client.post("/api/openai/test", json={}, headers=HEADERS)
        assert response.status == 401
        for _ in range(5):
            response = await client.post("/api/openai/migrate", json={"passphrase": "wrong passphrase here"}, headers=HEADERS)
            assert response.status == 401
        response = await client.post("/api/openai/migrate", json={"passphrase": PHRASE}, headers=HEADERS)
        assert response.status == 429
        assert manager.store.path.read_bytes() == original
        manager.auth_attempts.clear()
        with monkeypatch.context() as unavailable:
            unavailable.delenv("CREDENTIALS_DIRECTORY")
            response = await client.post("/api/openai/migrate", json={"passphrase": PHRASE}, headers=HEADERS)
            assert response.status == 503
            assert manager.store.path.read_bytes() == original
        response = await client.post("/api/openai/migrate", json={"passphrase": PHRASE}, headers=HEADERS)
        assert response.status == 200 and (await response.json())["ready"]
        assert not response.cookies
        assert manager.store.version() == 2
        assert KEY.encode() not in manager.store.path.read_bytes()
    restarted = create_app(config, fake_engine)
    async with TestClient(TestServer(restarted)) as client:
        status = await (await client.get("/api/openai/status")).json()
        assert status["configured"] and status["ready"] and not status["migration_required"]
        assert (await client.post("/api/openai/test", json={}, headers=HEADERS)).status == 200


async def test_bounded_lookup_and_concurrent_key_removal(config, fake_engine, monkeypatch):
    app = create_app(config, fake_engine)
    calls = []
    started, finish = asyncio.Event(), asyncio.Event()
    async def fake_lookup(key, query):
        calls.append((key, query))
        started.set()
        await finish.wait()
        return {"parts": [{"text": "Example", "citations": []}], "has_sources": False, "model": MODEL}
    monkeypatch.setattr("studio.ai_settings.lookup_song", fake_lookup)
    async with TestClient(TestServer(app)) as client:
        response = await client.post("/api/openai/lookup", json={"title": "After the Rain", "artist": "Example", "recording": "Studio"}, headers=HEADERS)
        assert response.status == 401 and not calls
        await client.post("/api/openai/save", json=save_payload(), headers=HEADERS)
        task = asyncio.create_task(client.post("/api/openai/lookup", json={"title": "After the Rain", "artist": "Example", "recording": "Studio"}, headers=HEADERS))
        await asyncio.wait_for(started.wait(), 3)
        response = await client.post("/api/openai/lookup", json={"title": "Another song", "artist": "Example", "recording": "Studio"}, headers=HEADERS)
        assert response.status == 409
        await client.post("/api/openai/remove", json={"confirm": True}, headers=HEADERS)
        finish.set()
        assert (await task).status == 401
        assert calls == [(KEY, {"title": "After the Rain", "artist": "Example", "recording": "Studio", "model": MODEL, "prompt": PROMPT, "effort": "low", "mode": "standard", "debug": False})]
        await client.post("/api/openai/save", json=save_payload(), headers=HEADERS)
        response = await client.post("/api/openai/lookup", json={"title": "After the Rain", "artist": "Example", "recording": "Studio"}, headers=HEADERS)
        assert response.status == 429
        assert len(calls) == 1


async def test_provider_payload_and_safe_inline_citations():
    text = "Tempo is uncertain. Source"
    response = {"status": "completed", "output": [{"type": "message", "content": [{
        "type": "output_text", "text": text, "annotations": [
            {"type": "url_citation", "start_index": 20, "end_index": 26, "url": "https://example.com/song", "title": "Song notes"},
            {"type": "url_citation", "start_index": 0, "end_index": 2, "url": "javascript:alert(1)", "title": "Unsafe"},
        ]}]}]}
    result = cited_answer(response)
    assert len(result["parts"][0]["citations"]) == 1 and result["has_sources"]
    with pytest.raises(StudioError): cited_answer({"status": "incomplete"})
    from test_songs import source_map
    source = source_map()
    response["output"][0]["content"][0]["text"] = json.dumps(source)
    request = AsyncMock(return_value=response)
    query = {"title": "Song", "artist": "Artist", "recording": "Studio"}
    result = await lookup_song(KEY, query, request)
    args = request.call_args.args
    assert args[:3] == (KEY, "POST", "/responses")
    assert args[3]["store"] is False and args[3]["model"] == "gpt-6.1-terra"
    assert args[3]["reasoning"] == {"effort": "low"}
    assert args[3]["max_tool_calls"] == 4 and args[3]["max_output_tokens"] == 24000
    assert args[3]["text"]["format"]["strict"] is True
    assert 'Recording metadata (JSON)' in args[3]["input"]
    assert 'no audio recording' in args[3]["instructions"]
    assert KEY not in json.dumps(args[3])
    assert result["source_map"] == source and result["song"]["bpm"] is None
    edited = "Use reliable sources. Keep uncertain timings null.\nPrioritize official liner notes."
    result = await lookup_song(KEY, {**query, "model": "gpt-6.1-sol", "prompt": edited}, request)
    sent = request.call_args.args[3]
    assert sent["model"] == result["model"] == "gpt-6.1-sol"
    assert result["model_label"] == "GPT-6.1 Sol · Light"
    assert sent["input"] == edited + "\n\nRecording metadata (JSON):\n" + json.dumps(query, ensure_ascii=False)
    assert sent["reasoning"] == {"effort": "low"} and sent["text"]["format"]["strict"]
    assert "no audio recording" in sent["instructions"]
    assert "Do not reproduce full copyrighted lyrics" in sent["instructions"]
    request.return_value = {"status": "incomplete"}
    with pytest.raises(StudioError): await lookup_song(KEY, query, request)
    request.return_value = {"status": "completed", "output": [{"type": "message", "content": [{"type": "refusal"}]}]}
    with pytest.raises(StudioError): await lookup_song(KEY, query, request)


async def test_research_options_selected_model_and_prompt_limits(config, fake_engine, monkeypatch):
    app = create_app(config, fake_engine)
    provider = AsyncMock(return_value={"id": "gpt-6.1-sol"})
    research = AsyncMock(return_value={"song": {"title": "Draft"}, "model": "gpt-6.1-sol"})
    monkeypatch.setattr("studio.ai_settings.openai_request", provider)
    monkeypatch.setattr("studio.ai_settings.lookup_song", research)
    query = {"title": "Song", "artist": "Artist", "recording": "Studio"}
    async with TestClient(TestServer(app)) as client:
        response = await client.get("/api/openai/options")
        assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
        options = await response.json()
        assert options["default_model"] == MODEL and options["default_prompt"] == PROMPT
        assert [model["id"] for model in options["models"]] == [MODEL, "gpt-6.1-sol", "gpt-6-astra"]
        assert options["models"][2]["efforts"] == ["low", "medium", "high", "xhigh", "max"]
        assert options["models"][2]["modes"] == ["standard", "pro"]
        assert KEY not in json.dumps(options) and PHRASE not in json.dumps(options)
        await client.post("/api/openai/save", json=save_payload(), headers=HEADERS)
        for model in (None, {}, "gpt-unknown", "../responses", "https://attacker.test"):
            response = await client.post("/api/openai/test", json={"model": model}, headers=HEADERS)
            assert response.status == 400
        assert not provider.called and app[SETTINGS].last_test == 0
        response = await client.post("/api/openai/test", json={"model": "gpt-6.1-sol"}, headers=HEADERS)
        assert response.status == 200
        assert "GPT-6.1 Sol" in (await response.json())["message"]
        provider.assert_awaited_once_with(KEY, "GET", "/models/gpt-6.1-sol")
        for options in ({"model": []}, {"model": "not-a-model"}, {"prompt": None}, {"prompt": "  \n"},
                        {"prompt": "x" * (MAX_PROMPT_LENGTH + 1)}, {"prompt": "bad\x00text"},
                        {"model": "gpt-6-astra", "effort": "none"}, {"effort": "ultra"},
                        {"effort": []}, {"mode": "invalid"}, {"mode": []}, {"debug": "true"}):
            response = await client.post("/api/openai/lookup", json={**query, **options}, headers=HEADERS)
            assert response.status == 400
        assert not research.called and not app[SETTINGS].lookup_attempts
        # A full Unicode prompt exceeds the credential endpoint's 8 KiB budget.
        edited = "é" * MAX_PROMPT_LENGTH
        payload = {**query, "model": "gpt-6.1-sol", "prompt": edited}
        response = await client.post("/api/openai/lookup", json=payload, headers=HEADERS)
        assert response.status == 200
        research.assert_awaited_once_with(KEY, {**payload, "effort": "low", "mode": "standard", "debug": False})
        async def oversized():
            for _ in range(34): yield b" " * 4096
        response = await client.post("/api/openai/lookup", data=oversized(), headers={**HEADERS, "Content-Type": "application/json"})
        assert response.status == 413
        response = await client.post("/api/openai/migrate", json={"passphrase": PHRASE, "extra": "x" * 9000}, headers=HEADERS)
        assert response.status == 413
    for method, path in (("GET", "/models/../responses"), ("GET", "https://attacker.test"), ("POST", "/models/gpt-6.1-sol")):
        with pytest.raises(StudioError, match="Unsupported"):
            await openai_request(KEY, method, path)


async def test_status_never_contains_unexpected_errors(config, fake_engine, monkeypatch, caplog):
    app = create_app(config, fake_engine)
    def fail(): raise ValueError("secret: " + KEY)
    monkeypatch.setattr(app[SETTINGS].store, "configured", fail)
    async with TestClient(TestServer(app)) as client:
        response = await client.get("/api/openai/status")
        assert response.status == 503
        assert KEY not in await response.text()
    assert KEY not in caplog.text


async def test_https_and_http_share_one_engine_owner(config, fake_engine, tmp_path, unused_tcp_port_factory):
    spec = importlib.util.spec_from_file_location("prepare_https", Path(__file__).parents[1] / "deploy/prepare-https.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    certificate_root = tmp_path / "certificates"
    fingerprint = module.prepare(certificate_root, "xr18-soundengineer.local", ["127.0.0.1"])
    assert len(fingerprint.split(":")) == 32
    configuration = replace(config, host="127.0.0.1", port=unused_tcp_port_factory(),
                            tls_port=unused_tcp_port_factory(), tls_cert=str(certificate_root / "tls/server.crt"),
                            tls_key=str(certificate_root / "tls/server.key"))
    app = create_app(configuration, fake_engine)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        await start_web_sites(runner, configuration)
        assert len([c for c in fake_engine.calls if c[0] == "stop"]) == 1
        trust = ssl.create_default_context(cafile=str(certificate_root / "pki/ca.crt"))
        async with ClientSession(connector=TCPConnector(ssl=trust)) as client:
            secure_url = f"https://127.0.0.1:{configuration.tls_port}"
            response = await client.get(secure_url + "/api/status")
            assert response.status == 200
            response = await client.post(secure_url + "/api/openai/save", json=save_payload(), headers=HEADERS)
            assert response.status == 200
            assert not response.cookies and (await response.json())["ready"]
            remote_host = {**HEADERS, "Host": "xr18-soundengineer.local"}
            status = await (await client.get(secure_url + "/api/openai/status", headers=remote_host)).json()
            assert status["ready"] and not status["local_setup"]
            for action in ("save", "remove", "connection-save", "connection-remove"):
                response = await client.post(secure_url + "/api/openai/" + action, json={}, headers=remote_host)
                assert response.status == 403
            response = await client.get(f"http://127.0.0.1:{configuration.port}/api/status")
            assert response.status == 200
            async with client.ws_connect(secure_url + "/ws") as socket:
                assert (await socket.receive_json())["engine_online"]
    finally:
        await runner.cleanup()
