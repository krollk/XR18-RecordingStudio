import asyncio
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from studio.service import Studio
from studio.storage import StudioError
from test_song_reference_store import fixture


async def test_timeline_uses_saved_reference_mix_and_owns_its_transport(config, fake_engine, monkeypatch):
    studio = Studio(config, fake_engine)
    song, mapping, folder = fixture(studio)
    sid = mapping["anchors"][0]["section_id"]
    reference = studio.songs.reference
    reference.store.import_map(song, mapping)
    initial = studio.songs.document.read()
    saved = studio.songs.document.change(initial["revision"], {"version": 1, "songs": [song]})
    studio.console.ip = "fixture"
    studio.engine_status = {"reference_ranges": True}
    monkeypatch.setattr(studio, "_click_operation", AsyncMock())
    monkeypatch.setattr(studio, "_restore_returns", AsyncMock())
    monkeypatch.setattr(studio.songs.speech, "prepare", lambda *_: ({}, []))
    plan = {"anchors": mapping["anchors"], "cues": []}
    monkeypatch.setattr(reference.store, "prepare_live", lambda song, rate, clips, *, source=None: (
        folder / "reference.wav", 30 * 48000, mapping, plan))
    call = fake_engine.call

    async def engine(command, **kwargs):
        state = await call(command, **kwargs)
        return {**state, "reference_live": True, "reference_playback": True,
                "reference_ranges": True, "reference_frame": round(kwargs.get("seconds", .3) * 48000)}

    monkeypatch.setattr(fake_engine, "call", engine)

    async def send(action, **extra):
        return await studio.songs.command({"action": action, **extra})

    job = await send("timing-repair-timeline-open", revision=saved["revision"], song_id=song["id"], section_id=sid)
    request = dict(id=job["id"], revision=saved["revision"], section_id=sid, start_seconds=.2,
                   seconds=.3, end_seconds=.65, loop=True, accept_unverified=True,
                   options={"reference": True, "click": False, "voice": True, "voice_volume": .42, "route": "right"})
    nonce = str(uuid4())
    with pytest.raises(StudioError, match="inside the timeline excerpt"):
        await send("reference-timeline-start", **{**request, "end_seconds": 10}, request_id=str(uuid4()))
    response = await send("reference-timeline-start", **request, request_id=nonce)
    assert response["position"]["seconds"] == .3
    command, kwargs = fake_engine.calls[-1]
    assert command == "play" and kwargs["tracks"][0]["outputs"] == [17, 18]
    assert kwargs["end_seconds"] == .65 and kwargs["loop"] == {"enabled": True, "start": .2, "end": .65}
    assert kwargs["reference_settings"]["click_gain"] == 0
    assert kwargs["reference_settings"]["voice_gain"] == .42
    assert kwargs["reference_settings"]["route"] == 2
    assert studio.songs.brief()["timeline_preview"]
    assert (await send("reference-position"))["position"] is None
    assert (await send("reference-timeline-position", request_id=str(uuid4())))["position"] is None
    assert (await send("reference-timeline-stop", request_id=str(uuid4())))["position"] is None
    assert studio.state == "songs"
    reference.run["timeline"]["last_seen"] -= 16
    assert reference.timeline_expired()
    assert (await send("reference-timeline-position", request_id=nonce))["position"]
    assert not reference.timeline_expired()
    assert (await send("reference-timeline-pause", request_id=nonce))["position"]["paused"]
    assert (await send("reference-timeline-seek", request_id=nonce, seconds=.55))["position"]["seconds"] == .55
    with pytest.raises(StudioError, match="inside the active listening range"):
        await send("reference-timeline-seek", request_id=nonce, seconds=.7)
    await send("reference-timeline-stop", request_id=nonce)
    assert studio.state == "idle"
    assert studio.songs.document.read()["revision"] == saved["revision"]
    studio._restore_returns.assert_awaited_once()
    cancelled = str(uuid4())
    await send("reference-timeline-stop", request_id=cancelled)
    with pytest.raises(StudioError, match="already handled"):
        await send("reference-timeline-start", **request, request_id=cancelled)

    routing, finish_routing = asyncio.Event(), asyncio.Event()

    async def prepare_return(_):
        routing.set()
        await finish_routing.wait()

    monkeypatch.setattr(studio, "_click_operation", prepare_return)
    nonce = str(uuid4())
    starting = asyncio.create_task(send("reference-timeline-start", **request, request_id=nonce))
    await asyncio.wait_for(routing.wait(), 2)
    closing = asyncio.create_task(send("reference-timeline-stop", request_id=nonce))
    await asyncio.sleep(0)
    finish_routing.set()
    with pytest.raises(StudioError, match="cancelled"):
        await starting
    await closing
    assert [command for command, _ in fake_engine.calls].count("play") == 1
    assert studio.state == "idle"
