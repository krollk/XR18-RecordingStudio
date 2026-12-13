"""XRSM-105 characterization probes. A pass can reproduce a defect.

Run beside the Studio tests. Only pytest's temporary drive, fake engine,
loopback HTTP and the existing loopback OSC simulator are used. No startup
tasks, discovery, device access, provider calls or real member data.
"""
import asyncio

import pytest
from aiohttp import ClientConnectionError, web
from aiohttp.test_utils import TestClient, TestServer

from studio import edits
from studio.service import Studio
from studio.showtime import Showtime
from studio.storage import read_json
from studio.web import SHOWTIME, STUDIO, boundaries, command, personal_mix, showtime_request
from test_personal_mix import mix_value
from test_room_control import room  # noqa: F401  (loopback fixture)
from test_songs import song


MEMBER = "/api/personal-mix/v1/member"
MANAGE = "/api/personal-mix/v1/manage"
CATALOG = "/api/showtime/v1/catalog"
SONGS = "/api/songs"


@web.middleware
async def drop_ack(request, handler):
    response = await handler(request)
    if request.headers.get("X-Test-Drop-Ack") and response.status == 200:
        # The handler committed. Abort before aiohttp sends any reply.
        request.transport.abort()
    return response


@pytest.fixture
async def api(room):
    console, peer = room
    app = web.Application(middlewares=[drop_ack, boundaries], client_max_size=1024 * 1024)
    app[STUDIO] = console.studio
    app[SHOWTIME] = Showtime(console.studio)
    app.router.add_post("/api/personal-mix/v1/{action:manage|member}", personal_mix)
    app.router.add_get("/api/showtime/v1/{action:catalog}", showtime_request)
    app.router.add_post("/api/{command}", command)
    async with TestClient(TestServer(app, host="127.0.0.1")) as client:
        yield client
    assert not peer.writes
    assert not console.studio.engine.calls


async def pair(api, name, profile=None):
    manager = api.server.app[STUDIO].personal_mixes
    if profile is None:
        profile = await manager.manage({"action": "create", "name": name})
    invite = await manager.manage({"action": "pair-code", "profile": profile["id"]})
    result = await manager.pair({"code": invite["code"], "device": name}, "local")
    return profile, {"Authorization": "Bearer " + result["token"]}


async def post(api, path, data, headers=None, expected=200):
    async with api.post(path, json=data, headers={"X-Studio-Client": "1", **(headers or {})}) as response:
        body = await response.json()
        if expected is not None:
            assert response.status == expected, body
        return response.status, body


def upload(profile, name):
    return {"action": "save", "revision": profile["revision"], "id": "mix-one",
            "name": name, "mix": mix_value()}


async def test_concurrent_profiles_and_same_revision_conflict(api):
    a, first = await pair(api, "First")
    _, second = await pair(api, "Second", profile=a)
    b, other = await pair(api, "Other")
    # Two writers to A compete for the same revision. B saves the same mix ID.
    replies = await asyncio.gather(
        post(api, MEMBER, upload(a, "First edit"), first, expected=None),
        post(api, MEMBER, upload(a, "Second edit"), second, expected=None),
        post(api, MEMBER, upload(b, "Independent edit"), other),
    )
    assert sorted(status for status, _ in replies[:2]) == [200, 409]
    winner = next(body for status, body in replies[:2] if status == 200)
    assert next(body for status, body in replies[:2] if status == 409)["code"] == "edit_conflict"
    assert winner["id"] == a["id"] and len(winner["mixes"]) == 1
    assert winner["mixes"][0]["name"] in {"First edit", "Second edit"}
    assert await post(api, MEMBER, {}, first) == await post(api, MEMBER, {}, second) == (200, winner)
    assert replies[2][1]["id"] == b["id"]
    assert replies[2][1]["mixes"][0]["name"] == "Independent edit"
    assert await post(api, MEMBER, {}, other) == replies[2]


async def test_lost_member_ack_retry_conflicts_reload_recovers_one_mix(api):
    profile, headers = await pair(api, "Writer")
    edit = upload(profile, "Committed")
    with pytest.raises(ClientConnectionError):
        await post(api, MEMBER, edit, {**headers, "X-Test-Drop-Ack": "1"})
    _, conflict = await post(api, MEMBER, edit, headers, expected=409)
    assert conflict["code"] == "edit_conflict"
    _, current = await post(api, MEMBER, {}, headers)
    assert current["revision"] != profile["revision"]
    assert current["mixes"] == [{"id": edit["id"], "name": edit["name"], "mix": edit["mix"]}]


async def test_member_mirror_failure_returns_503_after_journal_commit(api, monkeypatch):
    profile, headers = await pair(api, "Writer")
    edit = upload(profile, "Committed")
    manager = api.server.app[STUDIO].personal_mixes
    doc = manager.document(profile["id"])
    write = edits.atomic_json

    def fail_mirror(path, value, **kwargs):
        if path == doc.path:
            raise OSError("Simulated profile mirror write failure")
        return write(path, value, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(edits, "atomic_json", fail_mirror)
        await post(api, MEMBER, edit, headers, expected=503)
    assert read_json(doc.path)["mixes"] == []
    _, current = await post(api, MEMBER, {}, headers)
    assert current["mixes"] == [{"id": edit["id"], "name": edit["name"], "mix": edit["mix"]}]
    _, conflict = await post(api, MEMBER, edit, headers, expected=409)
    assert conflict["code"] == "edit_conflict"


async def test_corrupt_profile_breaks_manager_list_but_other_member_can_save(api):
    broken, broken_headers = await pair(api, "Broken")
    good, good_headers = await pair(api, "Good")
    manager = api.server.app[STUDIO].personal_mixes
    _, before = await post(api, MANAGE, {})
    assert len(before["profiles"]) == 2
    manager.document(broken["id"]).path.write_bytes(b"{")
    await post(api, MEMBER, {}, broken_headers, expected=400)
    _, error = await post(api, MANAGE, {}, expected=400)
    assert "error" in error and "profiles" not in error
    _, saved = await post(api, MEMBER, upload(good, "Still usable"), good_headers)
    assert saved["id"] == good["id"] and saved["mixes"][0]["name"] == "Still usable"


async def test_slow_preview_queues_other_member_while_showtime_catalog_still_works(api, monkeypatch):
    a, first = await pair(api, "Preview")
    b, other = await pair(api, "Reader")
    _, saved = await post(api, MEMBER, upload(a, "Preview"), first)
    studio = api.server.app[STUDIO]
    manager = studio.personal_mixes
    snapshot, member = studio.room.snapshot_room, manager.member
    waiting, release, arrived = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def stalled_snapshot(dest):
        waiting.set()
        await release.wait()
        return await snapshot(dest)

    async def observe(key, *args, **kwargs):
        if key == b["id"]:
            arrived.set()
        return await member(key, *args, **kwargs)

    monkeypatch.setattr(studio.room, "snapshot_room", stalled_snapshot)
    monkeypatch.setattr(manager, "member", observe)
    preview = {"action": "preview", "id": "mix-one", "revision": saved["revision"],
               "destination": "2", "owner": "review-phone"}
    async with asyncio.timeout(10):
        async with asyncio.TaskGroup() as group:
            group.create_task(post(api, MEMBER, preview, first))
            await waiting.wait()
            reader = group.create_task(post(api, MEMBER, {}, other))
            await arrived.wait()
            async with api.get(CATALOG, headers=other) as response:
                assert response.status == 200 and (await response.json())["songs"] == []
            assert manager.lock.locked() and not reader.done()
            release.set()
    assert reader.result() == (200, b)


def save_song(revision, title):
    return {"action": "save", "revision": revision, "songs": [{**song(), "title": title}]}


@pytest.mark.parametrize("fault", ["before_journal", "after_journal", "lost_reply"])
async def test_songs_save_recover_distinguishes_committed_and_uncommitted(api, monkeypatch, fault):
    studio = api.server.app[STUDIO]
    doc = studio.songs.document
    _, original = await post(api, SONGS, save_song(doc.read()["revision"], "Original"))
    change = save_song(original["revision"], "Changed")
    write = edits.atomic_json

    def interrupt(path, value, **kwargs):
        if path == doc.journal:
            if fault == "after_journal":
                write(path, value, **kwargs)
            raise OSError("Simulated journal interruption")
        return write(path, value, **kwargs)

    if fault == "lost_reply":
        with pytest.raises(ClientConnectionError):
            await post(api, SONGS, change, {"X-Test-Drop-Ack": "1"})
    else:
        with monkeypatch.context() as patch:
            patch.setattr(edits, "atomic_json", interrupt)
            _, error = await post(api, SONGS, change, expected=503)
            assert "journal" in error["error"]
    _, result = await post(api, SONGS, {"action": "save-recover", "song": change["songs"][0],
                                       "original": original["songs"][0]})
    committed = fault != "before_journal"
    assert result["saved"] is committed
    expected = (change if committed else original)["songs"]
    assert result["library"]["songs"] == expected
    assert Studio(studio.config, studio.engine).songs.read()["songs"] == expected


async def test_absent_drive_reads_identical_to_empty_but_save_is_blocked(api, config, tmp_path):
    _, headers = await pair(api, "Viewer")

    async def reads():
        async with api.get(CATALOG, headers=headers) as response:
            assert response.status == 200
            paired = await response.json()
        return await post(api, SONGS, {}), await post(api, SONGS, {"view": "catalog"}), paired

    empty = await reads()
    assert all(not body["songs"] for body in [empty[0][1], empty[1][1], empty[2]])
    _, saved = await post(api, SONGS, save_song(empty[0][1]["revision"], "Present"))
    present = await reads()
    assert present[2]["songs"][0]["title"] == "Present"
    detached = config.drive.rename(tmp_path / "detached")
    try:
        assert await reads() == empty
        _, error = await post(api, SONGS, save_song(empty[0][1]["revision"], "Offline"), expected=409)
        assert error["error"] == "Recording drive is absent"
        _, stale = await post(api, SONGS, save_song(saved["revision"], "Offline"), expected=409)
        assert stale["code"] == "edit_conflict"
        assert not config.drive.exists()
    finally:
        detached.rename(config.drive)
    assert await reads() == present


async def test_two_consecutive_mirror_failures_surface_stale_song_despite_http_200(api, monkeypatch):
    studio = api.server.app[STUDIO]
    doc = studio.songs.document
    _, original = await post(api, SONGS, save_song(doc.read()["revision"], "Original"))
    write = edits.atomic_json
    failures = []

    def fail_mirror(path, value, **kwargs):
        if path == doc.path:
            failures.append(value["songs"][0]["title"])
            raise OSError("Simulated mirror write failure")
        return write(path, value, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(edits, "atomic_json", fail_mirror)
        _, first = await post(api, SONGS, save_song(original["revision"], "First"))
        assert first["songs"][0]["title"] == "First"
        _, second = await post(api, SONGS, save_song(first["revision"], "Second"))
    assert failures == ["First", "Second"]
    raw = read_json(doc.journal)
    assert raw["entries"][raw["cursor"]]["value"]["songs"][0]["title"] == "Second"
    assert second["songs"] == original["songs"]
    assert second["history"][-1]["label"] == "External edit"
    reopened = Studio(studio.config, studio.engine).songs.read()
    assert reopened["songs"] == original["songs"]
    assert reopened["revision"] == second["revision"]
    _, recovered = await post(api, SONGS, {"action": "save-recover", "song": {**song(), "title": "Second"},
                                          "original": first["songs"][0]})
    assert recovered["saved"] is False and recovered["library"]["songs"] == original["songs"]
