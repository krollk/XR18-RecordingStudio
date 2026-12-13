"""Capture protection is observable and independent of the Samba helper."""
import asyncio
import threading

import pytest

from studio.service import Studio
from studio.storage import StudioError
from test_service import PAYLOAD, record


async def test_capture_protection_status_until_confirmed_stop(config, fake_engine):
    studio = Studio(config, fake_engine)
    assert studio.snapshot(display=True)["capture_protected"] is False
    for command, payload in (("arm", PAYLOAD), ("start", {})):
        await studio.command(command, payload)
        assert studio.snapshot(display=True)["capture_protected"] is True
    await studio.command("stop", {})
    assert studio.snapshot(display=True)["capture_protected"] is False
    studio.state = "songs"
    assert not studio.capture_protected
    studio.armed = {"song_run_id": "simulated"}
    assert studio.capture_protected


async def test_sharing_request_blocks_maintenance_even_after_client_disconnect(config, fake_engine, monkeypatch):
    studio = Studio(config, fake_engine)
    entered, resume = asyncio.Event(), asyncio.Event()

    async def wait(enabled):
        entered.set()
        await resume.wait()

    monkeypatch.setattr(studio.sharing, "set_enabled", wait)
    pending = asyncio.create_task(studio.command("sharing", {"enabled": True}))
    try:
        await asyncio.wait_for(entered.wait(), 1)
        pending.cancel()
        await asyncio.sleep(0)
        with pytest.raises(StudioError, match="sharing"):
            await asyncio.wait_for(studio.command("appliance", {"action":"eject","confirmed":True}), .5)
    finally:
        resume.set()
        await asyncio.gather(pending, return_exceptions=True)


@pytest.mark.parametrize("command", ["library", "trash", "waveform", "render"])
async def test_delayed_catalog_or_preview_metadata_does_not_hold_up_stop(config, fake_engine, monkeypatch, command):
    studio = Studio(config, fake_engine)
    await record(studio)
    await studio.command("arm", PAYLOAD)
    await studio.command("start", {})
    target = {"session": "Band", "take": "take-0001"}
    entered, release = threading.Event(), threading.Event()
    source, attr = {"library":(studio.library, "catalog"),
                    "trash":(studio.library, "trash_list")}.get(command, (studio.storage, "manifest"))
    original = getattr(source, attr)

    def delayed(*args):
        entered.set()
        if not release.wait(1.5):
            raise TimeoutError("The metadata lookup held up Stop")
        return original(*args)

    monkeypatch.setattr(source, attr, delayed)
    read = asyncio.create_task(studio.command(command, target))
    try:
        assert await asyncio.to_thread(entered.wait, 2)
        assert not read.done()
        # The recorder polls free space while holding the transport lock. A
        # slow catalog must not use the drive-health slot and abort capture.
        studio.drive_timeout = .3
        assert await studio._check_drive(config.reserve_bytes) >= config.reserve_bytes
        stop = asyncio.create_task(studio.command("stop", {}))
        done, _ = await asyncio.wait({stop}, timeout=.7)
        assert stop in done and stop.result()["state"] == "idle"
    finally:
        release.set()
        result, = await asyncio.gather(read, return_exceptions=True)
    assert isinstance(result, StudioError) and result.status == 409
    assert studio.render_request is studio.render_task is None


@pytest.mark.parametrize("kind", ["archive", "track"])
async def test_unpin_defers_destructive_cleanup_until_idle(kind, config, fake_engine, monkeypatch):
    from studio.web import create_app, STUDIO
    from test_capture_transfers import fetch, ARCHIVE, TRACK
    from test_storage import saved, armed

    app = create_app(config, fake_engine)
    studio = app[STUDIO]
    await record(studio)
    old = studio.storage.generation("Band", "take-0001")
    called = threading.Event()
    cleanup = studio.storage.cleanup

    async def hold(data):
        if old in studio.storage.pending_cleanup:
            return
        assert old in studio.storage.pins
        saved(studio.storage, armed("overwrite", session="Band"))
        assert old in studio.storage.pending_cleanup
        await studio.command("arm", dict(PAYLOAD, session="Live"))
        await studio.command("start", {})

        def checked(path):
            called.set()
            assert threading.current_thread() is not threading.main_thread()
            assert studio.state == "idle"
            cleanup(path)

        monkeypatch.setattr(studio.storage, "cleanup", checked)

    await fetch(app, ARCHIVE if kind == "archive" else TRACK, observe=hold)
    assert not studio.storage.pins and old.exists() and not called.is_set()
    await studio.command("stop", {})
    monitor = asyncio.create_task(studio._monitor())
    try:
        async with asyncio.timeout(2):
            while old.exists():
                await asyncio.sleep(.01)
        assert called.is_set()
        assert studio.storage.generation("Band", "take-0001").exists()
    finally:
        monitor.cancel()
        await asyncio.gather(monitor, return_exceptions=True)
        await studio.close()


async def test_practice_build_does_not_begin_hashing_after_capture_starts(config, fake_engine, monkeypatch):
    from studio.web import create_app, STUDIO, SHOWTIME
    from test_showtime import song

    app = create_app(config, fake_engine)
    studio = app[STUDIO]
    await record(studio)
    cue = studio.storage.generation("Band", "take-0001") / "input1-voice.wav"
    started, resume = threading.Event(), threading.Event()

    def voice(phrases, rate):
        started.set()
        assert resume.wait(2)
        return {phrases[0]: {"path": cue, "seconds": .1}}, []

    monkeypatch.setattr(studio.songs.speech, "prepare", voice)
    monkeypatch.setattr(studio.songs, "saved_song", lambda key: song())
    monkeypatch.setattr("studio.showtime.file_digest", lambda path: pytest.fail("Hash started while recording"))
    build = asyncio.create_task(app[SHOWTIME].pack(song()["id"]))
    try:
        assert await asyncio.to_thread(started.wait, 2)
        await studio.command("arm", PAYLOAD)
        resume.set()
        with pytest.raises(StudioError, match="idle"):
            await build
    finally:
        resume.set()
        await studio.close()
