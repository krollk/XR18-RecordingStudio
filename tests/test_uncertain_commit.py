"""XRSM-108. Inject write faults on a temporary drive with synthetic tracks."""
import errno
import os
from contextlib import contextmanager

import pytest

from studio import storage
from studio.service import Studio
from studio.storage import Storage, StudioError, read_json
from test_service import PAYLOAD, record


TAKE = {"session": "Band", "take": "take-0001"}
OVERWRITE = {**PAYLOAD, **TAKE, "mode": "overwrite"}


@pytest.fixture
async def overwrite(config, fake_engine):
    studio = Studio(config, fake_engine)
    await record(studio)
    previous = studio.storage.manifest(**TAKE)["generation"]
    fake_engine.frames = 9600
    await studio.command("arm", OVERWRITE)
    await studio.command("start", {})
    return studio, previous, studio.active["generation"]


def audio(folder):
    return {p: p.read_bytes() for p in folder.glob("gen-*/*.wav")}


def restart(config):
    # Same disk, fresh process state. This does not simulate media power loss.
    store = Storage(config)
    store.recover()
    return store


class Interrupted(BaseException):
    """Skip ordinary error handling, as if the controller exited."""


@contextmanager
def interrupt(monkeypatch, folder, boundary):
    """Target the selector operation even if earlier metadata uses atomic writes."""
    replace, sync = os.replace, storage.sync_dir
    published = False

    def replace_file(source, target):
        nonlocal published
        if target == folder / "take.json":
            if boundary == "before":
                raise Interrupted()
            if boundary == "full":
                raise OSError(errno.ENOSPC, "No room for selector")
            replace(source, target)
            published = True
            if boundary == "after":
                raise Interrupted()
        elif published and boundary == "attempt" and target.name == "attempt.json":
            raise OSError(errno.EIO, "Final attempt update failed")
        else:
            replace(source, target)

    def sync_directory(path):
        if published and path == folder and boundary == "sync":
            raise OSError(errno.EIO, "Selector sync failed")
        sync(path)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", replace_file)
        patch.setattr(storage, "sync_dir", sync_directory)
        error = Interrupted if boundary in ("before", "after") else (OSError, StudioError)
        with pytest.raises(error) as caught:
            yield
        if isinstance(caught.value, StudioError):
            assert caught.value.status == 503


def check_pending(item, previous, new):
    assert item["status"] == "uncertain"
    assert not item.get("generation") and item["attempts"] == []
    assert item["transaction"] == new
    assert sorted(
        (c["role"], c["generation"], c["frames"], c["sample_rate"], c["channels"], c["verified"])
        for c in item["candidates"]
    ) == [("new", new, 9600, 48000, 2, True), ("previous", previous, 4800, 48000, 2, True)]


@pytest.mark.parametrize("boundary", ["full", "before", "after", "sync", "attempt"])
async def test_interrupted_overwrite_preserves_both_generations_through_two_restarts(
    overwrite, monkeypatch, config, boundary
):
    studio, previous, new = overwrite
    folder = studio.storage.take_path(**TAKE)
    original = audio(folder)
    with interrupt(monkeypatch, folder, boundary):
        await studio.command("stop", {})
    assert read_json(folder / "take.json")["generation"] == (
        previous if boundary in ("before", "full") else new
    )
    both = audio(folder)
    assert len(both) == 4 and original.items() <= both.items()
    views = [studio.storage.takes("Band")]
    for _ in range(2):
        store = restart(config)
        assert audio(folder) == both
        views.append(store.takes("Band"))
    for (item,) in views:
        check_pending(item, previous, new)


@pytest.fixture
async def pending(overwrite, monkeypatch):
    studio, previous, new = overwrite
    folder = studio.storage.take_path(**TAKE)
    with interrupt(monkeypatch, folder, "sync"):
        await studio.command("stop", {})
    return studio, folder, previous, new


async def test_unresolved_take_blocks_use_and_destructive_actions(pending):
    studio, folder, previous, new = pending
    before = audio(folder)
    for action, payload in (
        ("load", TAKE),
        ("arm", OVERWRITE),
        ("prepare-delete", TAKE),
        ("prepare-delete", {"session": "Band"}),
        ("rename", {**TAKE, "name": "Other"}),
        ("rename", {"session": "Band", "name": "Other"}),
        ("recovery-info", {**TAKE, "generation": new}),
    ):
        with pytest.raises(StudioError) as rejected:
            await studio.command(action, payload)
        assert rejected.value.status == 409, action
    with pytest.raises(StudioError):
        studio.backups.inventory()
    assert audio(folder) == before
    (item,) = (await studio.command("library", {}))["takes"]
    check_pending(item, previous, new)


@pytest.mark.parametrize("choose_previous", [True, False], ids=["previous", "new"])
async def test_resolution_selects_verified_audio_and_keeps_other_recoverable(
    pending, config, fake_engine, choose_previous
):
    _, folder, previous, new = pending
    before = audio(folder)
    selected, other = (previous, new) if choose_previous else (new, previous)
    restart(config)
    studio = Studio(config, fake_engine)
    request = {**TAKE, "generation": selected, "transaction": new, "confirmed": True}
    for invalid in ({"confirmed": False}, {"transaction": previous}, {"generation": "gen-" + "0" * 32}):
        with pytest.raises(StudioError) as rejected:
            await studio.command("resolve-commit", {**request, **invalid})
        assert rejected.value.status in (400, 409)
        check_pending(studio.storage.takes("Band")[0], previous, new)
    result = await studio.command("resolve-commit", request)
    assert result["status"] == "complete" and result["generation"] == selected
    for _ in range(2):
        store = restart(config)
        assert store.manifest(**TAKE)["generation"] == selected
        (item,) = store.takes("Band")
        (retained,) = item["attempts"]
        assert retained["status"] == "retained" and retained["generation"] == other
        assert audio(folder) == before
    target = {**TAKE, "generation": other}
    recovered = await studio.command("recover-take", {**target, "confirmed": True})
    assert recovered["take"] == "take-0002"
    assert recovered["frames"] == (9600 if choose_previous else 4800)
    assert audio(folder) == before and store.manifest(**TAKE)["generation"] == selected


async def test_resolution_rechecks_selected_tracks_after_review(pending):
    studio, folder, previous, new = pending
    check_pending(studio.storage.takes("Band")[0], previous, new)
    track = folder / new / "input18-keys.wav"
    track.write_bytes(track.read_bytes()[:-3])
    before = audio(folder)
    request = {**TAKE, "generation": new, "transaction": new, "confirmed": True}
    with pytest.raises(StudioError):
        await studio.command("resolve-commit", request)
    (item,) = studio.storage.takes("Band")
    assert item["status"] == "uncertain"
    by_id = {c["generation"]: c for c in item["candidates"]}
    assert not by_id[new]["verified"] and by_id[new]["error"]
    assert by_id[previous]["verified"] and audio(folder) == before
    await studio.command("resolve-commit", {**request, "generation": previous})
    assert studio.storage.manifest(**TAKE)["generation"] == previous
    assert audio(folder) == before


async def test_second_sync_failure_during_resolution_keeps_decision_open(pending, monkeypatch, config):
    studio, folder, previous, new = pending
    before = audio(folder)
    request = {**TAKE, "generation": previous, "transaction": new, "confirmed": True}
    with interrupt(monkeypatch, folder, "sync"):
        await studio.command("resolve-commit", request)
    for _ in range(2):
        store = restart(config)
        assert audio(folder) == before
        check_pending(store.takes("Band")[0], previous, new)


@pytest.mark.parametrize("damage", ["selector", "audio"])
async def test_commit_reopens_selector_and_audio_before_cleanup(overwrite, monkeypatch, config, damage):
    studio, previous, new = overwrite
    folder = studio.storage.take_path(**TAKE)
    original = audio(folder)
    replace = os.replace

    def damage_after_publish(source, target):
        replace(source, target)
        if target == folder / "take.json":
            if damage == "selector":
                target.write_bytes(b"{")
            else:
                (folder / new / "input1-voice.wav").write_bytes(b"truncated")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", damage_after_publish)
        with pytest.raises((StudioError, OSError)):
            await studio.command("stop", {})
    for _ in range(2):
        store = restart(config)
        assert original.items() <= audio(folder).items()
        (item,) = store.takes("Band")
        assert item["status"] == "uncertain"
        assert {c["generation"] for c in item["candidates"]} == {previous, new}


@pytest.mark.parametrize("boundary", ["before", "sync"])
async def test_older_recovery_cannot_discard_previous_as_superseded(overwrite, monkeypatch, boundary):
    # Older releases have no journal. They delete an unselected generation
    # only when its attempt.json says "complete".
    studio, previous, new = overwrite
    folder = studio.storage.take_path(**TAKE)
    with interrupt(monkeypatch, folder, boundary):
        await studio.command("stop", {})
    assert read_json(folder / previous / "attempt.json")["status"] == "retained"
    assert read_json(folder / new / "attempt.json")["status"] != "complete"


async def test_damaged_journal_blocks_cleanup_and_use(pending, config):
    studio, folder, previous, new = pending
    before = audio(folder)
    (folder / ".commit.json").write_bytes(b"{")
    studio.storage.pin(folder / previous)
    studio.storage.cleanup(folder / previous)
    studio.storage.unpin(folder / previous)
    for _ in range(2):
        store = restart(config)
        (item,) = store.takes("Band")
        assert item["status"] == "uncertain" and item["error"] and not item["candidates"]
        with pytest.raises(StudioError):
            store.manifest(**TAKE)
        with pytest.raises(StudioError):
            store.resolve_commit(**TAKE, generation=previous, transaction=new)
        assert audio(folder) == before


async def test_failure_before_durable_intent_leaves_prior_selection_intact(overwrite, config, monkeypatch):
    studio, previous, new = overwrite
    folder = studio.storage.take_path(**TAKE)
    before = audio(folder)
    replace = os.replace

    def fail_journal(source, target):
        if target == folder / ".commit.json":
            raise OSError(errno.ENOSPC, "No room for journal")
        replace(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_journal)
        with pytest.raises((OSError, StudioError)):
            await studio.command("stop", {})
    for _ in range(2):
        store = restart(config)
        assert store.manifest(**TAKE)["generation"] == previous
        (attempt,) = store.takes("Band")[0]["attempts"]
        assert attempt["generation"] == new and attempt["status"] == "incomplete"
        assert before.items() <= audio(folder).items()


async def test_failed_journal_removal_sync_reopens_decision(overwrite, monkeypatch, config):
    studio, previous, new = overwrite
    folder = studio.storage.take_path(**TAKE)
    sync = storage.sync_dir

    def fail_after_unlink(path):
        if path == folder and not (path / ".commit.json").exists():
            raise OSError(errno.EIO, "Failed journal removal sync")
        sync(path)

    with monkeypatch.context() as patch:
        patch.setattr(storage, "sync_dir", fail_after_unlink)
        with pytest.raises(StudioError, match="Library > Trash & recovery") as error:
            await studio.command("stop", {})
        assert error.value.status == 503
    for _ in range(2):
        check_pending(restart(config).takes("Band")[0], previous, new)


async def test_symlinked_track_cannot_be_selected(pending, tmp_path):
    studio, folder, previous, new = pending
    track = folder / new / "input18-keys.wav"
    outside = tmp_path / "outside.wav"
    track.rename(outside)
    track.symlink_to(outside)
    (item,) = studio.storage.takes("Band")
    assert [c["generation"] for c in item["candidates"] if c["verified"]] == [previous]
    with pytest.raises(StudioError):
        await studio.command("resolve-commit", {**TAKE, "generation": new, "transaction": new, "confirmed": True})
    assert outside.exists() and track.is_symlink()
