import asyncio
from dataclasses import replace
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer

from studio import service, storage as storage_module
from studio.service import Studio
from studio.storage import Storage, StudioError, atomic_json, read_json
from studio.web import create_app, STUDIO
from test_service import record, PAYLOAD
from test_storage import saved, armed


def tree(path):
    return {str(p.relative_to(path)): p.read_bytes() for p in path.rglob("*") if p.is_file()}


async def test_delete_confirmation_preview_is_read_only(config, fake_engine):
    studio = Studio(config, fake_engine)
    await record(studio)
    before = tree(config.drive)
    target = {"session": "Band", "take": "take-0001"}
    preview = await studio.command("prepare-delete", target)
    assert preview["takes"] == 1 and preview["files"] >= 3 and preview["bytes"] > 0
    assert preview["token"] and "fingerprint" not in preview
    for payload in (target, {**target, "confirmed": True}, {**target, "token": preview["token"]},
                    {**target, "token": preview["token"], "confirmed": "true"},
                    {**target, "token": preview["token"], "confirmed": False}):
        with pytest.raises(StudioError, match="confirm"):
            await studio.command("delete", payload)
    assert tree(config.drive) == before


async def test_delete_loaded_take_preserves_other_take_and_number(config, fake_engine):
    studio = Studio(config, fake_engine)
    await record(studio)
    await record(studio)
    other = studio.storage.manifest("Band", "take-0001")
    target = {"session": "Band", "take": "take-0002"}
    preview = await studio.command("prepare-delete", target)
    result = await studio.command("delete", {**target, "token": preview["token"], "confirmed": True})
    assert result["deleted"] and studio.loaded is None
    assert not studio.storage.take_path(**target).exists()
    assert studio.storage.manifest("Band", "take-0001") == other
    assert studio.storage.next_take("Band") == "take-0003"
    assert studio.library_change["kind"] == "delete"
    with pytest.raises(StudioError):
        await studio.command("delete", {**target, "token": preview["token"], "confirmed": True})


async def test_delete_entire_session_includes_incomplete_attempts(config, fake_engine):
    studio = Studio(config, fake_engine)
    await record(studio)
    saved(studio.storage, armed(session="Other"))
    original_other = tree(studio.storage.root / "Other")
    studio.storage.begin({**PAYLOAD, "mode": "overwrite", "take": "take-0001", "sample_rate": 48000})
    preview = await studio.command("prepare-delete", {"session": "Band"})
    await studio.command("delete", {"session": "Band", "token": preview["token"], "confirmed": True})
    assert studio.loaded is None
    assert studio.storage.sessions() == ["Other"]
    assert tree(studio.storage.root / "Other") == original_other
    assert not list(studio.storage.root.glob(".deleting-*"))


@pytest.mark.parametrize("change", ["extra-file", "overwrite", "rename"])
async def test_confirmation_rejects_changed_target(config, fake_engine, change):
    studio = Studio(config, fake_engine)
    await record(studio)
    target = {"session": "Band", "take": "take-0001"}
    preview = await studio.command("prepare-delete", target)
    if change == "extra-file":
        (studio.storage.take_path(**target) / "added.txt").write_text("Keep this")
    elif change == "overwrite":
        saved(studio.storage, armed("overwrite", session="Band"))
    else:
        await studio.command("rename", {**target, "name": "Renamed"})
    before = tree(config.drive)
    with pytest.raises(StudioError):
        await studio.command("delete", {**target, "token": preview["token"], "confirmed": True})
    assert tree(config.drive) == before


async def test_confirmation_cannot_delete_a_different_target_or_survive_expiry(config, fake_engine, monkeypatch):
    studio = Studio(config, fake_engine)
    await record(studio)
    await record(studio)
    target = {"session": "Band", "take": "take-0001"}
    preview = await studio.command("prepare-delete", target)
    with pytest.raises(StudioError):
        await studio.command("delete", {**target, "take": "take-0002", "token": preview["token"], "confirmed": True})
    studio.delete_requests[preview["token"]]["time"] -= 301
    with pytest.raises(StudioError):
        await studio.command("delete", {**target, "token": preview["token"], "confirmed": True})
    assert len(studio.storage.takes("Band")) == 2


@pytest.mark.parametrize("state", ["armed", "recording", "playing", "paused"])
async def test_delete_blocked_by_transport(config, fake_engine, state):
    studio = Studio(config, fake_engine)
    await record(studio)
    target = {"session": "Band", "take": "take-0001"}
    preview = await studio.command("prepare-delete", target)
    studio.state = state
    with pytest.raises(StudioError):
        await studio.command("prepare-delete", target)
    with pytest.raises(StudioError):
        await studio.command("delete", {**target, "token": preview["token"], "confirmed": True})
    assert studio.storage.manifest(**target)["status"] == "complete"


async def test_delete_blocked_by_download_and_queued_render(config, fake_engine):
    studio = Studio(config, fake_engine)
    await record(studio)
    target = {"session": "Band", "take": "take-0001"}
    preview = await studio.command("prepare-delete", target)
    directory = studio.storage.generation(**target)
    studio.storage.pin(directory)
    for payload in (target, {"session": "Band"}):
        with pytest.raises(StudioError, match="downloads"):
            await studio.command("prepare-delete", payload)
    with pytest.raises(StudioError, match="downloads"):
        await studio.command("delete", {**target, "token": preview["token"], "confirmed": True})
    studio.storage.unpin(directory)
    studio.render_request = target
    with pytest.raises(StudioError, match="queued"):
        await studio.command("delete", {**target, "token": preview["token"], "confirmed": True})


def test_delete_rejects_paths_symlinks_and_missing_drive(config, tmp_path):
    storage = Storage(config)
    saved(storage)
    for session, take in (("../outside", None), ("Rehearsal", "../outside"), ("Rehearsal", "."), ("", None)):
        with pytest.raises(StudioError):
            storage.deletion_summary(session, take)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("Must survive")
    (storage.take_path("Rehearsal", "take-0001") / "link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(StudioError, match="Symlinks"):
        storage.deletion_summary("Rehearsal", "take-0001")
    assert (outside / "keep.txt").read_text() == "Must survive"
    absent = Storage(replace(config, drive=tmp_path / "absent"))
    with pytest.raises(StudioError, match="absent"):
        absent.deletion_summary("Rehearsal")


def test_interrupted_delete_recovers_hidden_cleanup(config, monkeypatch):
    storage = Storage(config)
    saved(storage)
    preview = storage.deletion_summary("Rehearsal", "take-0001")
    original = storage_module.shutil.rmtree
    def fail(path):
        # Simulate failure after some contents have already been unlinked.
        (path / "take.json").unlink()
        raise OSError("Injected unlink failure")
    monkeypatch.setattr(storage_module.shutil, "rmtree", fail)
    result = storage.delete("Rehearsal", "take-0001", preview["fingerprint"])
    assert result["deleted"] and result["cleanup_error"]
    assert not storage.takes("Rehearsal")
    assert len(list((storage.root / "Rehearsal").glob(".deleting-*"))) == 2
    monkeypatch.setattr(storage_module.shutil, "rmtree", original)
    Storage(config).recover()
    assert not list((storage.root / "Rehearsal").glob(".deleting-*"))
    assert storage.next_take("Rehearsal") == "take-0002"


async def test_competing_confirmed_deletes_are_serialized(config, fake_engine):
    studio = Studio(config, fake_engine)
    await record(studio)
    target = {"session": "Band", "take": "take-0001"}
    previews = [await studio.command("prepare-delete", target) for _ in range(2)]
    results = await asyncio.gather(*(studio.command("delete", {**target, "token": p["token"], "confirmed": True}) for p in previews), return_exceptions=True)
    assert sum(isinstance(result, StudioError) for result in results) == 1
    assert not studio.storage.takes("Band")


async def test_http_delete_requires_confirmation_and_broadcasts_unloaded_state(config, fake_engine):
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        await record(client.app[STUDIO])
        target = {"session": "Band", "take": "take-0001"}
        assert (await client.post("/api/delete", json=target)).status == 403
        headers = {"X-Studio-Client": "1"}
        preview = await (await client.post("/api/prepare-delete", json=target, headers=headers)).json()
        assert (await client.post("/api/delete", json={**target, "token": preview["token"]}, headers=headers)).status == 400
        response = await client.post("/api/delete", json={**target, "token": preview["token"], "confirmed": True}, headers=headers)
        assert response.status == 200 and (await response.json())["deleted"]
        ws = await client.ws_connect("/ws")
        status = await ws.receive_json()
        assert status["loaded"] is None and status["library_change"]["kind"] == "delete"
        await ws.close()
        assert (await client.get("/api/takes/Band/take-0001")).status == 404
