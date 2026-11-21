import asyncio
import copy
import json
from unittest.mock import AsyncMock

import pytest

from studio.song_agent import SongAgentJobs, request, validate_result
from studio.song_reference import youtube_reference
from studio.storage import StudioError


def artifacts():
    line = {"text": "Synthetic test phrase", "start_seconds": 1.0, "end_seconds": 2.0,
            "start_bar": None, "start_beat": None, "line_number": 1, "cue_bar": None}
    source = {"song": {"title": "Fixture", "artist": "Test", "recording": "Original album",
                      "duration_seconds": 10, "bpm": 120, "key": "C", "time_signature": "4/4", "first_downbeat_seconds": None},
              "sections": [{"name": "Verse", "start_seconds": 0, "end_seconds": 10, "start_bar": 1,
                            "end_bar": 5, "bar_count": 5, "lyrics": [line], "chords": []}],
              "timing_changes": [], "sources": [], "verification_notes": []}
    quality = {"status": "partial", "audio_sha256": "a"*64, "methods": ["test"],
               "validation_results": {"coverage": True}, "acceptance_thresholds": {"calibrated": False},
               "lyric_measurements": [{"index": 0, "status": "needs_review", "evidence": "Three aligners disagree."}],
               "chord_measurements": []}
    manifest = {"audio_sha256": "a"*64, "decoded_duration_seconds": 10}
    return source, quality, manifest


def test_result_preserves_partial_and_rejects_stale_playback_coordinates():
    source, quality, manifest = artifacts()
    draft, assessment = validate_result(source, quality, manifest)
    assert assessment["status"] == "partial" and assessment["all_timings_verified"] is False
    source["sections"][0]["lyrics"][0].update(start_bar=4, start_beat=1)
    with pytest.raises(StudioError, match="Playback bar/beat"):
        validate_result(source, quality, manifest)


def test_result_rejects_missing_repeats_wrong_audio_and_unaccounted_rows():
    source, quality, manifest = artifacts()
    baseline = copy.deepcopy(source)
    baseline["sections"][0]["lyrics"].append(copy.deepcopy(baseline["sections"][0]["lyrics"][0]))
    with pytest.raises(StudioError, match="omitted"):
        validate_result(source, quality, manifest, baseline)
    with pytest.raises(StudioError, match="fingerprints"):
        validate_result(source, quality, {**manifest, "audio_sha256": "b"*64})
    with pytest.raises(StudioError, match="every lyric"):
        validate_result(source, {**quality, "lyric_measurements": []}, manifest)


def test_unknown_lyric_text_can_be_filled_without_dropping_a_row():
    source, quality, manifest = artifacts()
    baseline = copy.deepcopy(source)
    baseline["sections"][0]["lyrics"][0]["text"] = None
    draft, _ = validate_result(source, quality, manifest, baseline)
    assert draft["arrangement"]["sections"][0]["lyrics"][0]["text"] == "Synthetic test phrase"


def test_fractional_final_beat_and_pickup_match_playback_coordinates():
    source, quality, manifest = artifacts()
    lyric = source["sections"][0]["lyrics"][0]
    lyric.update(start_seconds=1.75, end_seconds=2.0, start_bar=1, start_beat=4.5)
    validate_result(source, quality, manifest)
    intro = copy.deepcopy(source["sections"][0])
    intro.update(name="Intro", end_seconds=2, end_bar=1, bar_count=1, lyrics=[])
    source["sections"][0].update(start_seconds=2, start_bar=2, bar_count=4)
    source["sections"].insert(0, intro)
    validate_result(source, quality, manifest)


@pytest.mark.parametrize("url", ["http://127.0.0.1/watch?v=abcdefghijk", "https://youtube.com.evil.test/watch?v=abcdefghijk",
                                "https://youtube.com@evil.test/watch?v=abcdefghijk", "file:///etc/passwd", "https://www.youtube.com/playlist?list=abcd"])
def test_reference_cannot_fetch_arbitrary_urls(url):
    with pytest.raises(StudioError): youtube_reference({"url": url})


async def test_interrupted_submission_resumes_same_session_and_same_message_key(tmp_path, monkeypatch):
    calls = []
    async def fake(key, method, path, payload=None, **kwargs):
        calls.append((method, path, kwargs))
        if path == "/agents/sessions": return {"id": "sess_fixture123"}
        if path.endswith("/events"): raise StudioError("network interrupted", 503)
        if path == "/agents/sessions/sess_fixture123": return {"environment": {"id": "env_fixture123"}}
        if path == "/agents/environments/env_fixture123": return {"status": "connected"}
        raise AssertionError(path)
    monkeypatch.setattr("studio.song_agent.request", fake)
    jobs = SongAgentJobs(tmp_path)
    await jobs.start("test-secret", {"job_id": "job_fixture123", "title": "Fixture", "artist": "Test"})
    await asyncio.gather(*list(jobs.tasks.values()))
    await asyncio.sleep(0)
    checkpoint = jobs.load("job_fixture123")
    assert checkpoint["session_id"] == "sess_fixture123" and checkpoint["submitted"] is False
    assert "test-secret" not in (jobs.folder("job_fixture123") / "job.json").read_text()
    jobs2 = SongAgentJobs(tmp_path)
    await jobs2.resume("test-secret", "job_fixture123")
    await asyncio.gather(*list(jobs2.tasks.values()))
    assert sum(path == "/agents/sessions" for _, path, _ in calls) == 1
    keys = [opts["idempotency"] for _, path, opts in calls if path.endswith("/events")]
    assert len(keys) == 2 and keys[0] == keys[1]


async def test_unknown_idle_session_without_completed_turn_is_not_success(tmp_path, monkeypatch):
    stop = asyncio.Event()
    async def fake(key, method, path, payload=None, **kwargs):
        if path == "/agents/sessions": return {"id": "sess_fixture123"}
        if path.endswith("/events"): return {}
        if path == "/agents/environments/env_fixture123": return {"status": "connected"}
        if "/turns?" in path:
            stop.set()
            return {"data": []}
        return {"status": "idle", "environment": {"id": "env_fixture123"}}
    monkeypatch.setattr("studio.song_agent.request", fake)
    jobs = SongAgentJobs(tmp_path)
    await jobs.start("test-secret", {"job_id": "job_fixture123", "title": "Fixture", "artist": "Test"})
    await asyncio.wait_for(stop.wait(), 2)
    assert jobs.status("job_fixture123")["status"] == "running"
    await jobs.close()


async def test_artifacts_from_other_turn_cannot_be_imported(tmp_path, monkeypatch):
    jobs = SongAgentJobs(tmp_path)
    job = {"id": "job_fixture123", "status": "running", "session_id": "sess_fixture123", "input": {}}
    jobs.save(job)
    monkeypatch.setattr("studio.song_agent.request", AsyncMock(return_value={"data": [
        {"path": "/workspace/outputs/song-map.json", "turn_id": "turn_old123", "id": "artifact_old123"}], "has_more": False}))
    assert await jobs.collect("test-secret", job, "turn_new123", {}) is False
    assert jobs.status(job["id"])["status"] == "incomplete"


async def test_job_progress_is_available_without_a_key_but_paid_actions_need_one(config, fake_engine, monkeypatch):
    from aiohttp.test_utils import TestClient, TestServer
    from studio.ai_settings import SETTINGS
    from studio.web import create_app
    app = create_app(config, fake_engine)
    jobs = app[SETTINGS].agent_jobs
    jobs.save({"id": "job_fixture123", "status": "incomplete", "message": "No reference yet",
               "input": {"private_input": "must-not-appear"}, "message_key": "must-not-appear"})
    monkeypatch.setattr(jobs, "start", AsyncMock())
    async with TestClient(TestServer(app)) as client:
        payload = {"job_id": "job_fixture123", "title": "Fixture", "artist": "Test"}
        for action in ("agent-start", "agent-resume", "agent-cancel"):
            response = await client.post("/api/openai/" + action, json=payload, headers={"X-Studio-Client": "1"})
            assert response.status == 401
        response = await client.post("/api/openai/agent-status", json=payload, headers={"X-Studio-Client": "1"})
        assert response.status == 200 and "must-not-appear" not in await response.text()
        assert response.headers["Cache-Control"] == "no-store"
        response = await client.post("/api/openai/agent-status", json=payload,
                                     headers={"X-Studio-Client": "1", "Origin": "https://attacker.test"})
        assert response.status == 403
        jobs.start.assert_not_called()


async def test_empty_202_event_acceptance_is_success_but_empty_json_get_is_not(monkeypatch):
    from unittest.mock import MagicMock
    async def chunks(size):
        if False: yield b""
    response = MagicMock(status=202)
    response.content.iter_chunked = chunks
    response_context = MagicMock()
    response_context.__aenter__ = AsyncMock(return_value=response)
    response_context.__aexit__ = AsyncMock(return_value=False)
    client = MagicMock()
    client.request.return_value = response_context
    client_context = MagicMock()
    client_context.__aenter__ = AsyncMock(return_value=client)
    client_context.__aexit__ = AsyncMock(return_value=False)
    monkeypatch.setattr("studio.song_agent.aiohttp.ClientSession", MagicMock(return_value=client_context))
    assert await request("test-key", "POST", "/agents/sessions/sess_fixture123/events", {}) == {"accepted": True}
    with pytest.raises(StudioError):
        await request("test-key", "GET", "/agents/sessions/sess_fixture123")


async def test_environment_readiness_precedes_message_submission(tmp_path, monkeypatch):
    sequence, stop = [], asyncio.Event()
    async def fake(key, method, path, payload=None, **kwargs):
        if path == "/agents/sessions": return {"id": "sess_fixture123"}
        if path == "/agents/environments/env_fixture123":
            sequence.append("ready")
            return {"status": "connected"}
        if path.endswith("/events"):
            sequence.append("message")
            return {"accepted": True}
        if "/turns?" in path:
            stop.set()
            return {"data": []}
        return {"status": "idle", "environment": {"id": "env_fixture123"}}
    monkeypatch.setattr("studio.song_agent.request", fake)
    jobs = SongAgentJobs(tmp_path)
    await jobs.start("test-key", {"job_id": "job_fixture123", "title": "Fixture", "artist": "Test"})
    await asyncio.wait_for(stop.wait(), 2)
    assert sequence == ["ready", "message"]
    assert jobs.load("job_fixture123")["submitted"] is True
    await jobs.close()
