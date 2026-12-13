"""XRSM-119. Keep capture and controls independent of competing Songs work."""
import asyncio
import os
import threading
from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from studio.ai_settings import AISettings
from studio.personal_mix import PersonalMixes
from studio.reference_stems import CLOUD_SOURCES
from studio.service import Studio
from studio.song_repair import SongRepair
from studio.storage import StudioError
from studio.web import READ_LIMIT, STUDIO, reference_gap_audio
from test_click_recording import DuplexEngine, arm
from test_personal_mix import mix_value
from test_reference_stems import generation
from test_service import PAYLOAD
from test_song_reference_store import fixture
from test_songs import song


@pytest.fixture
def saved(config, fake_engine):
    studio = Studio(config, fake_engine)
    value, _, _ = fixture(studio)
    studio.songs.reference.store.retain(value)
    current = studio.songs.save({"revision": studio.songs.read()["revision"], "songs": [value]})
    return studio, value, current


async def record(studio):
    await studio.command("arm", PAYLOAD)
    await studio.command("start", {})


async def deferred(work):
    with pytest.raises(StudioError, match="(?i)record|capture|disarm") as problem:
        await work
    assert problem.value.status == 409


@pytest.mark.parametrize("action", [
    "save", "undo", "redo", "version-major", "version-list", "prepare", "reference-verify-section",
])
async def test_heavy_song_work_is_refused_before_processing_during_recording(saved, monkeypatch, action):
    studio, value, current = saved
    speech = Mock(return_value=({}, []))
    monkeypatch.setattr(studio.songs.speech, "prepare", speech)
    await record(studio)
    await deferred(studio.command("songs", {
        "action": action, "revision": current["revision"], "songs": [{**value, "title": "Draft"}],
        "song": value, "song_id": value["id"], "options": {"voice": False}, "prepare_muted_voice": True,
    }))
    speech.assert_not_called()
    assert studio.songs.read() == current
    assert studio.state == studio.engine.mode == "recording"


@pytest.mark.parametrize("state", ["armed", "starting", "finalising", "reconciling"])
async def test_queued_write_rechecks_capture_protection_inside_transport_lock(saved, state):
    studio, value, current = saved
    async with studio.lock:
        task = asyncio.create_task(studio.command("songs", {
            "action": "save", "revision": current["revision"], "songs": [{**value, "title": "Draft"}],
        }))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert not task.done()
        studio.state = state
    await deferred(task)
    assert studio.songs.read() == current


async def test_click_capture_still_arms_nudges_and_stops_and_standalone_playback_allows_save(config, monkeypatch):
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), DuplexEngine())
    # Replace both console operation paths. No network or mixer is used.
    monkeypatch.setattr(studio, "_click_operation", AsyncMock())
    monkeypatch.setattr(studio, "_return_operation", AsyncMock())
    ready = await studio.songs.prepare({"song": song(), "options": {"voice": False}})
    run = await studio.command("songs", {"action": "start", "token": ready["token"]})
    current = await studio.command("songs", {
        "action": "save", "revision": studio.songs.read()["revision"], "songs": [song()],
    })
    await arm(studio, run)
    assert studio.state == "songs" and studio.armed
    await deferred(studio.command("songs", {
        "action": "save", "revision": current["revision"], "songs": [{**song(), "title": "Late draft"}],
    }))
    await studio.command("start", {"run_id": run["run_id"]})
    await studio.command("songs", {"action": "nudge", "run_id": run["run_id"], "delta": 1})
    await studio.command("songs", {"action": "stop", "run_id": run["run_id"]})
    assert studio.storage.manifest("Click capture test", "take-0001")["frames"] == studio.engine.frames


async def test_lost_save_reply_can_be_checked_without_blocking_stop(saved, monkeypatch):
    studio, value, current = saved
    await record(studio)
    loop = asyncio.get_running_loop()
    entered = asyncio.Event()
    release = threading.Event()
    read = studio.songs.read

    def slow_read():
        loop.call_soon_threadsafe(entered.set)
        assert release.wait(5)
        return read()

    monkeypatch.setattr(studio.songs, "read", slow_read)
    check = asyncio.create_task(studio.command("songs", {"action": "save-recover", "song": value}))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        assert not studio.lock.locked()
        await studio.command("stop", {})
    finally:
        release.set()
        result = await check
    assert result["saved"] and result["library"]["revision"] == current["revision"]


@pytest.mark.parametrize("retry", [False, True])
async def test_stem_request_cannot_hash_or_launch_a_job_while_armed(saved, monkeypatch, retry):
    studio, value, _ = saved
    jobs = studio.songs.stems
    digest = Mock(return_value=value["audio_quality"]["source_manifest"]["audio_sha256"])
    monkeypatch.setattr("studio.stem_jobs.audio.digest", digest)
    monkeypatch.setattr("studio.provider_credentials.runtime_token", lambda _: "offline")
    launch = Mock()
    monkeypatch.setattr(jobs, "launch", launch)
    await studio.command("arm", PAYLOAD)
    await deferred(jobs.start(value["id"], retry=retry))
    digest.assert_not_called()
    launch.assert_not_called()
    assert jobs.status(value["id"]) is None


async def test_completed_stems_wait_without_holding_stop_or_preventing_lightweight_controls(saved, monkeypatch):
    studio, value, current = saved
    _, manifest = generation(studio, value)
    job = {"id": "b" * 32, "song_id": value["id"], "status": "converting",
           "audio_sha256": manifest["audio_sha256"], "generation": manifest["generation"]}
    profiles = PersonalMixes(studio)
    member = await profiles.manage({"action": "create", "name": "Player"})
    monkeypatch.setattr(studio.room, "command", AsyncMock(return_value={"ready": True}))
    await record(studio)
    publication = asyncio.create_task(studio.songs.stems.publish(job, manifest))
    try:
        await asyncio.wait([publication], timeout=.1)
        assert not publication.done() and not studio.lock.locked()
        assert (await studio.command("room", {"action": "get"}))["ready"]
        assert (await studio.command("songs", {"action": "read-song", "song_id": value["id"]}))["revision"] == current["revision"]
        result = await profiles.member(member["id"], {
            "action": "save", "id": "fixture", "name": "Monitor", "mix": mix_value(), "revision": member["revision"],
        })
        assert result["mixes"][0]["name"] == "Monitor"
        await studio.command("stop", {})
        assert (await asyncio.wait_for(publication, 2))["status"] == "ready"
        assert studio.songs.saved_song(value["id"])["_reference_stems"]["generation"] == manifest["generation"]
    finally:
        if not publication.done():
            publication.cancel()
        await asyncio.gather(publication, return_exceptions=True)


async def test_stem_download_waits_at_next_chunk_when_recording_starts(saved, monkeypatch, tmp_path):
    studio, value, _ = saved
    jobs = studio.songs.stems
    job = {"id": "c" * 32, "song_id": value["id"], "status": "downloading"}
    jobs.save(job)
    stage = tmp_path / "download"
    stage.mkdir()
    for name in CLOUD_SOURCES[1:]:
        (stage / (name + ".wav")).write_bytes(b"complete")
    first = asyncio.Event()
    resume = asyncio.Event()

    async def blocks(size):
        yield b"before"
        first.set()
        await resume.wait()
        yield b"after"

    response = SimpleNamespace(status=200, content=SimpleNamespace(iter_chunked=blocks))
    client = SimpleNamespace(get=lambda *args, **kwargs: nullcontext(response))
    monkeypatch.setattr("studio.stem_jobs.aiohttp.ClientSession", lambda **kwargs: nullcontext(client))
    outputs = {CLOUD_SOURCES[0]: "https://replicate.delivery/fixture"}
    download = asyncio.create_task(jobs.download_outputs(job, stage, 30, outputs))
    destination = stage / (CLOUD_SOURCES[0] + ".wav")
    try:
        await asyncio.wait_for(first.wait(), 2)
        await record(studio)
        resume.set()
        await asyncio.wait([download], timeout=.1)
        assert not download.done() and not destination.exists()
        await studio.command("stop", {})
        await asyncio.wait_for(download, 2)
        assert destination.read_bytes() == b"beforeafter"
    finally:
        if not download.done():
            download.cancel()
        await asyncio.gather(download, return_exceptions=True)


@pytest.mark.parametrize("cancel", [False, True])
async def test_slow_stem_flush_never_occupies_the_recording_writer(saved, monkeypatch, tmp_path, cancel):
    studio, value, _ = saved
    jobs = studio.songs.stems
    job = {"id": "d" * 32, "song_id": value["id"], "status": "downloading"}
    jobs.save(job)
    for name in CLOUD_SOURCES[1:]:
        (tmp_path / (name + ".wav")).write_bytes(b"complete")
    partial = tmp_path / (CLOUD_SOURCES[0] + ".partial")
    entered = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()
    fsync = os.fsync

    def slow_flush(fd):
        if partial.is_file() and os.path.samestat(os.fstat(fd), partial.stat()):
            loop.call_soon_threadsafe(entered.set)
            assert release.wait(5)
        fsync(fd)

    async def blocks(_):
        yield b"fixture audio"

    async def capture():
        await record(studio)
        await studio.command("stop", {})

    response = SimpleNamespace(status=200, content=SimpleNamespace(iter_chunked=blocks))
    client = SimpleNamespace(get=lambda *args, **kwargs: nullcontext(response))
    monkeypatch.setattr("studio.stem_jobs.aiohttp.ClientSession", lambda **kwargs: nullcontext(client))
    monkeypatch.setattr(os, "fsync", slow_flush)
    outputs = {CLOUD_SOURCES[0]: "https://replicate.delivery/fixture"}
    download = asyncio.create_task(jobs.download_outputs(job, tmp_path, 30, outputs))
    take = None
    try:
        await asyncio.wait_for(entered.wait(), 2)
        if cancel:
            download.cancel()
        take = asyncio.create_task(capture())
        await asyncio.wait([take], timeout=1)
        assert not download.done(), "Must not close an open file under a running worker"
        assert take.done(), "Recorder waited for an unrelated stem flush"
        await take
        assert studio.storage.manifest("Band", "take-0001")["frames"] == studio.engine.frames
    finally:
        release.set()
        result, = await asyncio.gather(download, return_exceptions=True)
        if take is not None:
            await take
    if cancel:
        assert isinstance(result, asyncio.CancelledError)
    else:
        assert result is None


@pytest.mark.parametrize("action", ["research-upload", "research-start", "cloud-start", "agent-start", "agent-resume"])
async def test_cloud_job_entry_is_blocked_before_upload_or_provider_work(saved, monkeypatch, action):
    studio, _, _ = saved
    manager = AISettings(studio.config, studio.songs)
    work = AsyncMock(return_value={"available": True})
    monkeypatch.setattr(manager, "lookup_key", lambda: "offline")
    monkeypatch.setattr(manager, "research_ready", work)
    monkeypatch.setattr(manager.cloud_jobs, "start", work)
    monkeypatch.setattr(manager.cloud_jobs.uploads, "receive", work)
    monkeypatch.setattr(manager.agent_jobs, "start", work)
    monkeypatch.setattr(manager.agent_jobs, "resume", work)

    async def body(_):
        yield b"{}"

    request = SimpleNamespace(match_info={"action": action}, secure=True, headers={},
                              content=SimpleNamespace(iter_chunked=body))
    await record(studio)
    await deferred(manager.handle(request))
    work.assert_not_awaited()


@pytest.mark.parametrize("operation", ["timing", "repair", "stems"])
async def test_background_jobs_wait_before_reading_recording_drive(saved, monkeypatch, operation):
    studio, value, _ = saved
    await record(studio)
    songs = studio.songs
    probe = Mock(side_effect=StudioError("Offline test stops at the first drive read"))
    job = {"id": "a" * 32, "song_id": value["id"], "status": "running", "warnings": [], "song": value}
    if operation == "timing":
        songs.timing_repair.path(job["id"]).mkdir(parents=True)
        monkeypatch.setattr(songs.reference.store, "retain", probe)
        work = songs.timing_repair.run(job)
    elif operation == "repair":
        monkeypatch.setattr(songs.timing_repair, "context", probe)
        work = SongRepair(songs).research_timing(job, value, value, {}, {"align_lyrics": {"intro"}})
    else:
        monkeypatch.setattr(songs, "saved_song", probe)
        work = songs.stems.run(job)
    task = asyncio.create_task(work)
    try:
        await asyncio.wait([task], timeout=.1)
        probe.assert_not_called()
        assert not task.done() and not studio.lock.locked()
        await studio.command("stop", {})
        await asyncio.wait_for(task, 2)
        probe.assert_called_once()
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_research_rechecks_after_preflight_and_keeps_status_available(saved, monkeypatch):
    studio, _, _ = saved
    manager = AISettings(studio.config, studio.songs)
    launch = AsyncMock(return_value={"started": True})
    monkeypatch.setattr(manager, "lookup_key", lambda: "offline")
    monkeypatch.setattr(manager.cloud_jobs, "start", launch)
    monkeypatch.setattr(manager.cloud_jobs, "status", lambda _: {"status": "complete"})

    async def ready(*args, **kwargs):
        await record(studio)
        return {"available": True}

    async def body(_):
        yield b"{}"

    monkeypatch.setattr(manager, "research_ready", ready)
    request = SimpleNamespace(match_info={"action": "research-start"}, secure=True, headers={},
                              content=SimpleNamespace(iter_chunked=body))
    await deferred(manager.handle(request))
    launch.assert_not_awaited()
    request.match_info["action"] = "cloud-status"
    assert (await manager.handle(request)).status == 200


async def test_upload_rechecks_before_conversion_if_recording_starts_mid_request(saved, monkeypatch):
    studio, _, _ = saved
    manager = AISettings(studio.config, studio.songs)
    command = AsyncMock(side_effect=StudioError("Encoder should not start", 422))
    monkeypatch.setattr("studio.song_reference_upload.command", command)

    async def body(_):
        yield b"RIFF" + bytes(4) + b"WAVE"
        await record(studio)

    request = SimpleNamespace(match_info={"action": "research-upload"}, secure=True, headers={},
                              content_type="application/octet-stream", content_length=12,
                              content=SimpleNamespace(iter_chunked=body))
    await deferred(manager.handle(request))
    command.assert_not_awaited()


async def test_gap_audio_does_not_start_an_encoder_during_recording(saved, monkeypatch):
    studio, value, _ = saved
    sha = value["audio_quality"]["source_manifest"]["audio_sha256"]
    request = SimpleNamespace(app={STUDIO: studio, READ_LIMIT: asyncio.Semaphore(1)},
                              match_info={"song_id": value["id"], "sha": sha}, query={"start": "0", "end": "1"})

    async def encode(source, target, start, end):
        target.write_bytes(b"fixture")

    excerpt = AsyncMock(side_effect=encode)
    monkeypatch.setattr("studio.timing_repair.excerpt", excerpt)
    await record(studio)
    await deferred(reference_gap_audio(request))
    excerpt.assert_not_awaited()


@pytest.mark.parametrize("action", ["timing-repair-inspect", "timing-repair-status", "paused-stem"])
async def test_slow_background_status_does_not_delay_stop(saved, monkeypatch, action):
    studio, value, current = saved
    identifier = "a" * 32
    job = {"version": 2, "id": identifier, "song": value, "song_id": value["id"],
           "revision": current["revision"], "status": "ready"}
    entered, release = asyncio.Event(), threading.Event()
    loop = asyncio.get_running_loop()
    timed_out = []

    def slow_read(*args):
        loop.call_soon_threadsafe(entered.set)
        if not release.wait(1):
            timed_out.append(True)
        return {**job, "cancel_requested": True}

    await record(studio)
    if action == "paused-stem":
        monkeypatch.setattr(studio.songs.stems, "status", slow_read)
        work = studio.songs.stems.idle(job)
    else:
        repair = studio.songs.timing_repair
        repair.path(identifier).mkdir(parents=True)
        (repair.path(identifier) / "job.json").touch()
        monkeypatch.setattr(repair, "read", slow_read)
        work = studio.command("songs", {"action": action, "id": identifier, "song": value})
    task = asyncio.create_task(work)
    try:
        await asyncio.wait_for(entered.wait(), 2)
        await asyncio.wait_for(studio.command("stop", {}), 2)
        assert studio.state == "idle" and not task.done() and not timed_out
    finally:
        release.set()
        result, = await asyncio.gather(task, return_exceptions=True)
    if action == "paused-stem":
        assert isinstance(result, InterruptedError)
    else:
        status = result["latest"] if action == "timing-repair-inspect" else result
        assert status["id"] == identifier and not status["stale"]
