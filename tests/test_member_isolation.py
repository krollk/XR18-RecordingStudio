"""XRSM-118 / temporary profiles with in-memory and loopback desks."""
import asyncio
import json
import threading
import time

import pytest

from studio import edits
from studio.edits import EditConflict
from studio.personal_mix import PersonalMixes
from studio.room import level_paths
from studio.room_math import wire
from studio.storage import StudioError
from test_personal_mix import member, saved, mix_value, recall_args, eq_mix, install_eq
from test_room_control import room
from test_room_io import control


def save(profile):
    return dict(action="save", revision=profile["revision"], name="Test", id="one", mix=mix_value())


async def test_stalled_preview_does_not_delay_a_second_profile(room, monkeypatch):
    controls, peer = room
    m = controls.studio.personal_mixes
    first, phone = await saved(m)
    second, other = await member(m)
    entered, release = asyncio.Event(), asyncio.Event()
    original = controls.snapshot_room

    async def wait(dest):
        entered.set()
        await release.wait()
        await original(dest)

    monkeypatch.setattr(controls, "snapshot_room", wait)
    preview = asyncio.create_task(m.member(first["id"], recall_args(first), phone["token"]))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        async with asyncio.timeout(.35):
            assert await m.member(second["id"], {}, other["token"]) == second
            result = await m.member(second["id"], save(second), other["token"])
            assert result["mixes"][0]["name"] == "Test"
            assert len((await m.manage({}))["profiles"]) == 2
    finally:
        release.set()
        await preview
    assert not peer.writes


@pytest.mark.parametrize("change", ["revoke", "rename"])
async def test_recheck_after_waiting_for_console(room, monkeypatch, change):
    controls, peer = room
    m = controls.studio.personal_mixes
    p, phone = await saved(m)
    invite = await m.member(p["id"], recall_args(p), phone["token"])
    args = recall_args(p, "apply", token=invite["token"])
    entered, release = asyncio.Event(), asyncio.Event()
    original = controls.snapshot_room

    async def wait(dest):
        await original(dest)
        entered.set()
        await release.wait()

    monkeypatch.setattr(controls, "snapshot_room", wait)
    pending = asyncio.create_task(m.member(p["id"], args, phone["token"]))
    try:
        await asyncio.wait_for(entered.wait(), 3)
        await asyncio.wait_for(m.manage(recall_args(p, change, name="Other")), .35)
    finally:
        release.set()
        result, = await asyncio.gather(pending, return_exceptions=True)
    assert isinstance(result, StudioError)
    assert not peer.writes


@pytest.mark.parametrize("fault", ["bad_json", "bad_journal", "bad_mix", "bad_type"])
async def test_corrupt_member_hidden_from_phones_and_other_members_still_edit(room, fault):
    controls, peer = room
    m = controls.studio.personal_mixes
    bad, first = await member(m)
    good, other = await member(m)
    doc = m.document(bad["id"])
    if fault == "bad_journal":
        doc.journal.write_text("{")
    else:
        doc.path.write_text({"bad_json":"{", "bad_type":"[]",
            "bad_mix":json.dumps({"name":"private fragment", "mixes":[{"name":"Secret"}]})}[fault])
    listing = await m.manage({})
    assert listing["profiles"] == [good]
    assert listing["unavailable"] == [bad["id"]]
    assert "private fragment" not in json.dumps(listing)
    with pytest.raises(StudioError) as problem:
        await m.member(bad["id"], {}, first["token"])
    assert problem.value.status == 503 and bad["id"] not in str(problem.value)
    result = await m.member(good["id"], save(good), other["token"])
    assert bad["id"] not in json.dumps(result) and not peer.writes


@pytest.mark.parametrize("fault", ["reply", "mirror"])
async def test_lost_save_retries_are_idempotent_across_restart(room, monkeypatch, fault):
    controls, peer = room
    m = controls.studio.personal_mixes
    p, phone = await member(m)
    doc, request = m.document(p["id"]), save(p)
    original = edits.atomic_json

    def write(path, *args, **kwargs):
        if path == doc.path and fault == "mirror":
            raise OSError("test failure after durable journal")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(edits, "atomic_json", write)
    await m.member(p["id"], request, phone["token"])
    before = doc.journal.read_bytes()
    m = PersonalMixes(controls.studio)
    reply = await m.member(p["id"], request, phone["token"])
    assert len(reply["mixes"]) == 1 and reply["mixes"][0]["name"] == "Test"
    assert before == doc.journal.read_bytes()
    with pytest.raises(EditConflict):
        await m.member(p["id"], {**request, "name":"different"}, phone["token"])
    assert not peer.writes


async def test_recall_retry_never_enters_console_twice(room, monkeypatch):
    controls, peer = room
    m = controls.studio.personal_mixes
    profile, phone = await saved(m)
    key = profile["id"]
    preview = await m.member(key, recall_args(profile), phone["token"])
    args = recall_args(profile, "apply", token=preview["token"])
    assert (await m.member(key, args, phone["token"]))["applied"]
    before = list(peer.writes)
    monkeypatch.setattr(controls, "snapshot_room", lambda dest: pytest.fail("Replayed recall"))
    with pytest.raises(EditConflict):
        await m.member(key, args, phone["token"])
    assert before and peer.writes == before


async def test_slow_member_file_write_does_not_starve_controls(room, monkeypatch):
    controls, _ = room
    m = controls.studio.personal_mixes
    p, _ = await member(m)
    other, _ = await member(m)
    journal = m.document(p["id"]).journal
    began = threading.Event()
    original = edits.atomic_json

    def delayed(path, *args, **kwargs):
        if path == journal and not began.is_set():
            began.set()
            time.sleep(.25)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(edits, "atomic_json", delayed)
    start = time.monotonic()
    business = asyncio.create_task(m.member(p["id"], save(p)))
    try:
        assert await asyncio.to_thread(began.wait, 2)
        assert await m.member(other["id"], {}) == other
        assert time.monotonic() - start < .15
    finally:
        await business


async def test_backup_must_not_race_member_write(room, monkeypatch):
    controls, _ = room
    studio = controls.studio
    m = studio.personal_mixes
    profile, _ = await member(m)
    began, resume = threading.Event(), threading.Event()
    original = edits.atomic_json

    def delayed(path, *args, **kwargs):
        began.set()
        assert resume.wait(2)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(edits, "atomic_json", delayed)
    monkeypatch.setitem(studio.backups.settings, "enabled", True)
    monkeypatch.setattr(studio.backups, "destination", lambda: None)
    monkeypatch.setattr(studio, "_backup_job", lambda *args: asyncio.sleep(0))
    task = asyncio.create_task(m.member(profile["id"], save(profile)))
    try:
        assert await asyncio.to_thread(began.wait, 2)
        with pytest.raises(StudioError, match="profile"):
            await studio.command("backup", {"action": "create-state"})
    finally:
        resume.set()
        await task


async def test_other_paired_phone_cannot_consume_preview(room):
    controls, peer = room
    m = controls.studio.personal_mixes
    profile, phone = await saved(m)
    key = profile["id"]
    invite = await m.manage({"action": "pair-code", "profile": key})
    other = await m.pair(invite, "phone-b")
    preview = await m.member(key, recall_args(profile), phone["token"])
    args = recall_args(profile, "apply", token=preview["token"])
    with pytest.raises(EditConflict):
        await m.member(key, args, other["token"])
    assert not peer.writes
    assert (await m.member(key, args, phone["token"]))["applied"]


@pytest.mark.parametrize("change,already_sent", [
    ("revoke", 0), ("revoke", 1), ("rename", 0), ("rename-profile", 1),
    ("delete-profile", 0), ("other-profile", 0), ("other-phone", 1),
])
async def test_profile_changes_during_dispatch(control, monkeypatch, change, already_sent):
    m = control.studio.personal_mixes
    p, phone = await saved(m)
    if change == "other-profile":
        other, _ = await saved(m)
        edit = recall_args(other, "rename")
    elif change == "other-phone":
        code = await m.manage(recall_args(p, "pair-code"))
        other = await m.pair(code, "phone-b")
        edit = recall_args(p, "revoke", pairing=m.pairing(other["token"])["id"])
    else:
        edit = recall_args(p, change)
    preview = await m.member(p["id"], recall_args(p), phone["token"])
    args = recall_args(p, "apply", token=preview["token"])
    client = control.client
    entered, release = asyncio.Event(), asyncio.Event()
    identity = client.verify_identity

    async def delay_dispatch():
        await identity()
        # The batch has passed its checks, but the packet has not been sent.
        if client.pending and len(client.peer.writes) == already_sent:
            entered.set()
            await release.wait()

    monkeypatch.setattr(client, "verify_identity", delay_dispatch)
    pending = asyncio.create_task(m.member(p["id"], args, phone["token"]))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        await asyncio.wait_for(m.manage({**edit, "name": "Edited"}), .5)
        monkeypatch.setattr(m, "view", lambda *_: pytest.fail("Read a profile at dispatch"))
        monkeypatch.setattr(m, "credentials", lambda: pytest.fail("Read credentials at dispatch"))
    finally:
        release.set()
        result, = await asyncio.gather(pending, return_exceptions=True)
    await client.flush()
    assert not client.pending and not m._applying
    if change in ("other-profile", "other-phone"):
        assert result["applied"] and client.peer.writes
    else:
        assert len(client.peer.writes) == already_sent
        assert isinstance(result, StudioError)
        assert not control.view("2")["ready"]


@pytest.mark.parametrize("change", ["link", "route", "revoke-phone", "none"])
async def test_eq_only_rechecks_aux_before_dispatch(control, monkeypatch, change):
    await control.connect()
    client = control.client
    peer = client.peer
    install_eq(peer, 2)
    value = eq_mix()
    for path, db in zip(level_paths("2"), value["levels"]):
        peer.values[path] = [wire(db, True)]
    m = control.studio.personal_mixes
    p, phone = await saved(m, value)
    preview = await m.member(p["id"], recall_args(p), phone["token"])
    args = recall_args(p, "apply", token=preview["token"], apply_eq=True)
    check = client._check_batch

    async def change_aux(batch):
        assert batch and set(batch) <= peer.writable_eq
        if change == "link":
            peer.values["/config/buslink/1-2"] = [1]
        elif change == "route":
            peer.values["/routing/aux/02"] = [28, 10]
        await check(batch)
        if change == "revoke-phone":
            await m.manage(recall_args(p, "revoke", pairing=m.pairing(phone["token"])["id"]))

    monkeypatch.setattr(client, "_check_batch", change_aux)
    if change == "none":
        assert (await m.member(p["id"], args, phone["token"]))["eq_applied"]
        assert peer.writes and all(path in peer.writable_eq for path, _ in peer.writes)
    else:
        with pytest.raises(StudioError):
            await m.member(p["id"], args, phone["token"])
        assert not peer.writes
    assert not client.pending
