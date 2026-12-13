"""XRSM-115. Recover a lost failure receipt on synthetic audio without a reboot."""
import errno
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import pytest

from studio import storage
from studio.library import pcm_layout
from studio.service import Studio
from studio.storage import StudioError, read_json
from test_capture_ownership import EngineLink
from test_service import PAYLOAD, record


TAKE = {"session": "Band", "take": "take-0001"}


@contextmanager
def full_drive(monkeypatch, folder, *, fail_receipt=True):
    # Publication now starts with .commit.json. Once it exists the uncertain
    # commit journal, not the interruption rescan, owns the generation.
    original = Path.open

    def open_file(path, mode="r", *args, **kwargs):
        if mode == "x" and path.is_relative_to(folder) and path.name.endswith(".tmp"):
            if fail_receipt or path.parent == folder:
                raise OSError(errno.ENOSPC, "No room for take metadata")
        return original(path, mode, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", open_file)
        yield


@pytest.fixture
async def overwrite(config, fake_engine):
    studio = Studio(replace(config, reserve_bytes=4096), fake_engine)
    await record(studio)
    original = studio.storage.manifest(**TAKE)
    fake_engine.frames = 9600
    await studio.command("arm", {**PAYLOAD, **TAKE, "mode": "overwrite"})
    attempt = (await studio.command("start", {}))["active"]
    target = {**TAKE, "generation": attempt["generation"]}
    directory = studio.storage.generation(**TAKE, manifest=attempt)
    return studio, target, directory, original


@pytest.fixture
async def interrupted(overwrite, monkeypatch):
    studio, _, directory, _ = overwrite
    with full_drive(monkeypatch, directory.parent):
        with pytest.raises((OSError, StudioError)):
            await studio.command("stop", {})
    assert studio.state == studio.engine.mode == "idle" and studio.active is None
    assert read_json(directory / "attempt.json")["status"] == "recording"
    return overwrite


def audio(folder):
    return {p: p.read_bytes() for p in folder.glob("gen-*/*.wav")}


async def test_rescan_retains_both_sources_and_recovers_aligned_copy(interrupted):
    studio, target, directory, original = interrupted
    marker = studio.config.routing_backup.with_name("capture-interruptions.json")
    assert studio.snapshot(display=True).get("recovery_pending") is True
    assert marker.is_file() and not marker.is_relative_to(studio.config.drive)
    assert target["generation"] in marker.read_text(encoding="utf-8")
    with pytest.raises(StudioError) as unavailable:
        await studio.command("recovery-info", target)
    assert unavailable.value.status == 409

    # A short final channel limits the recoverable copy to the common prefix.
    track = directory / "input18-keys.wav"
    track.write_bytes(track.read_bytes()[:-9])
    before = audio(directory.parent)
    assert len(before) == 4
    assert await studio.command("rescan", {}) == {"recovered": 1, "pending": 0}
    assert studio.snapshot(display=True)["recovery_pending"] is False
    assert not marker.exists() or target["generation"] not in marker.read_text(encoding="utf-8")
    assert read_json(directory / "attempt.json")["status"] == "incomplete"
    assert await studio.command("rescan", {}) == {"recovered": 0, "pending": 0}
    info = await studio.command("recovery-info", target)
    assert info["aligned_trim"] and info["frames"] == 9597
    assert info["trimmed_frames"] == 3 and info["incomplete_tail"]
    result = await studio.command("recover-take", {**target, "confirmed": True})
    assert result["take"] == "take-0002" and result["frames"] == 9597
    copy = studio.storage.generation("Band", "take-0002")
    for name in ("input1-voice.wav", "input18-keys.wav"):
        src, dest = directory / name, copy / name
        a, b = pcm_layout(src)["offset"], pcm_layout(dest, complete=True)["offset"]
        assert dest.read_bytes()[b:b + 9597 * 3] == before[src][a:a + 9597 * 3]
    assert audio(directory.parent) == before and studio.storage.manifest(**TAKE) == original


async def test_rescan_retries_failure_and_retains_marker_until_receipt_is_durable(interrupted, monkeypatch):
    studio, target, directory, original = interrupted
    before = audio(directory.parent)
    with full_drive(monkeypatch, directory.parent):
        assert await studio.command("rescan", {}) == {"recovered": 0, "pending": 1}
    assert studio.snapshot(display=True).get("recovery_pending") is True
    marker = studio.config.routing_backup.with_name("capture-interruptions.json")
    assert target["generation"] in marker.read_text(encoding="utf-8")
    assert read_json(directory / "attempt.json")["status"] == "recording"
    assert await studio.command("rescan", {}) == {"recovered": 1, "pending": 0}
    assert audio(directory.parent) == before and studio.storage.manifest(**TAKE) == original


async def test_rescan_checks_current_drive_reserve(interrupted, monkeypatch):
    studio, _, directory, _ = interrupted
    usage = storage.shutil.disk_usage(studio.config.drive)
    with monkeypatch.context() as patch:
        patch.setattr(storage.shutil, "disk_usage", lambda path: usage._replace(free=4095))
        with pytest.raises(StudioError) as error:
            await studio.command("rescan", {})
        assert error.value.status in (409, 503)
    assert studio.snapshot(display=True).get("recovery_pending") is True
    assert read_json(directory / "attempt.json")["status"] == "recording"
    assert await studio.command("rescan", {}) == {"recovered": 1, "pending": 0}


@pytest.mark.parametrize("mode", ["armed", "recording", "reconciling"])
async def test_rescan_cannot_interrupt_or_relabel_a_live_writer(config, fake_engine, mode):
    link = EngineLink(fake_engine)
    studio = Studio(config, link)
    await studio.command("arm", PAYLOAD)
    if mode != "armed":
        await studio.command("start", {})
    if mode == "reconciling":
        link.block.add("stop")
        with pytest.raises(StudioError):
            await studio.command("stop", {})
    before = {p: p.read_bytes() for p in config.drive.rglob("attempt.json")}
    with pytest.raises(StudioError) as error:
        await studio.command("rescan", {})
    assert error.value.status == 409 and studio.state == mode
    assert fake_engine.mode == ("monitoring" if mode == "armed" else "recording")
    assert {p: p.read_bytes() for p in config.drive.rglob("attempt.json")} == before


@pytest.mark.parametrize("failure", ["recording", "engine-unavailable"])
async def test_rescan_rechecks_writer_even_when_last_reply_was_idle(interrupted, failure):
    studio, _, directory, _ = interrupted
    engine = studio.engine
    assert studio.snapshot(display=True)["engine"]["mode"] == "idle"
    if failure == "recording":
        engine.mode = "recording"
    else:
        studio.engine = EngineLink(engine)
        studio.engine.block.update(("status", "stop"))
    with pytest.raises(StudioError) as error:
        await studio.command("rescan", {})
    assert error.value.status in (409, 503)
    if failure == "recording":
        assert engine.mode == "recording"
    assert studio.snapshot(display=True).get("recovery_pending") is True
    assert read_json(directory / "attempt.json")["status"] == "recording"


async def test_confirmed_engine_error_also_preserves_a_lost_receipt(overwrite, monkeypatch):
    studio, target, directory, _ = overwrite
    studio.engine.error = "Simulated capture interruption"
    with full_drive(monkeypatch, directory.parent):
        with pytest.raises(StudioError):
            await studio.command("stop", {})
    assert studio.snapshot(display=True).get("recovery_pending") is True
    studio.engine.error = ""
    assert await studio.command("rescan", {}) == {"recovered": 1, "pending": 0}
    assert (await studio.command("recovery-info", target))["frames"] == 9600


async def test_receipt_written_on_drive_needs_no_system_marker(overwrite, monkeypatch):
    studio, _, directory, _ = overwrite
    with full_drive(monkeypatch, directory.parent, fail_receipt=False):
        with pytest.raises((OSError, StudioError)):
            await studio.command("stop", {})
    assert read_json(directory / "attempt.json")["status"] == "incomplete"
    assert studio.snapshot(display=True).get("recovery_pending") is False
    assert not studio.config.routing_backup.with_name("capture-interruptions.json").exists()


async def test_rescan_does_not_replace_an_uncertain_commit_decision(overwrite, monkeypatch):
    studio, target, directory, _ = overwrite
    sync = storage.sync_dir

    def fail_selector_flush(path):
        if path == directory.parent and read_json(path / "take.json")["generation"] == target["generation"]:
            raise OSError(errno.EIO, "Failed selector flush")
        sync(path)

    with monkeypatch.context() as patch:
        patch.setattr(storage, "sync_dir", fail_selector_flush)
        with pytest.raises(StudioError) as error:
            await studio.command("stop", {})
        assert error.value.status == 503
    before = audio(directory.parent)
    assert studio.snapshot(display=True).get("recovery_pending") is False
    assert await studio.command("rescan", {}) == {"recovered": 0, "pending": 0}
    (item,) = studio.storage.takes("Band")
    assert item["status"] == "uncertain" and len(item["candidates"]) == 2
    assert audio(directory.parent) == before


async def test_reloaded_controller_can_rescan_after_receipt_failure(interrupted):
    studio, target, directory, _ = interrupted
    restart = Studio(studio.config, studio.engine)
    assert restart.snapshot(display=True)["recovery_pending"]
    assert await restart.command("rescan", {}) == {"recovered": 1, "pending": 0}
    assert not Studio(studio.config, studio.engine).snapshot(display=True)["recovery_pending"]
    assert read_json(directory / "attempt.json")["status"] == "incomplete"


async def test_busy_engine_does_not_get_stop_on_rescan(interrupted):
    studio, _, _, _ = interrupted
    link = studio.engine = EngineLink(studio.engine)
    link.engine.mode = "recording"
    link.drop = "stop"
    with pytest.raises(StudioError):
        await studio.command("rescan", {})
    assert link.drop == "stop" and link.engine.mode == "recording"


async def test_misplaced_receipt_cannot_relabel_sibling(interrupted):
    studio, target, directory, original = interrupted
    other = directory.parent / ("gen-" + "f" * 32)
    other.mkdir()
    sibling = other / "attempt.json"
    before = read_json(directory / "attempt.json")
    storage.atomic_json(sibling, {**before, "generation": other.name, "status": "retained"})
    original_bytes = sibling.read_bytes()
    storage.atomic_json(directory / "attempt.json", {**before, "generation": other.name})
    with pytest.raises(StudioError):
        await studio.command("rescan", {})
    assert sibling.read_bytes() == original_bytes
    assert studio.snapshot(display=True)["recovery_pending"]


async def test_only_pending_take_and_its_session_are_protected_from_removal(interrupted):
    studio, _, directory, _ = interrupted
    await record(studio)
    unrelated = {**TAKE, "take": "take-0002"}
    prepared = await studio.command("prepare-delete", unrelated)
    moved = await studio.command("delete", {**unrelated, "token": prepared["token"], "confirmed": True})
    trash = {"id": moved["trash_id"]}
    purge = await studio.command("prepare-purge", trash)
    await studio.command("purge", {**trash, "token": purge["token"], "confirmed": True})
    for selection in (TAKE, {"session": TAKE["session"]}):
        with pytest.raises(StudioError, match="[Rr]escan"):
            await studio.command("prepare-delete", selection)
    assert directory.is_dir()
    assert await studio.command("rescan", {}) == {"recovered": 1, "pending": 0}
    assert (await studio.command("prepare-delete", TAKE))["token"]


@pytest.mark.parametrize("take", [None, TAKE["take"]])
async def test_pending_receipt_already_in_trash_cannot_be_purged(interrupted, take):
    studio, _, _, _ = interrupted
    # Simulate an item moved by a controller that predates the interruption guard.
    summary = studio.storage.deletion_summary(TAKE["session"], take)
    moved = studio.library.move_to_trash(TAKE["session"], take, summary["fingerprint"])
    with pytest.raises(StudioError, match="[Rr]escan"):
        await studio.command("prepare-purge", {"id": moved["trash_id"]})
    await studio.command("restore-trash", {"id": moved["trash_id"]})
    assert await studio.command("rescan", {}) == {"recovered": 1, "pending": 0}


@pytest.mark.parametrize("permanent", [False, True])
async def test_pending_marker_invalidates_prior_delete_confirmation(interrupted, permanent):
    studio, target, _, _ = interrupted
    # A new marker does not change the previously reviewed folder fingerprint.
    await studio._save_interruptions(set())
    selection = TAKE
    action = "delete"
    if permanent:
        preview = await studio.command("prepare-delete", TAKE)
        moved = await studio.command("delete", {**TAKE, "token": preview["token"], "confirmed": True})
        action, selection = "purge", {"id": moved["trash_id"]}
    approved = await studio.command("prepare-" + action, selection)
    await studio._save_interruptions({target["generation"]})
    with pytest.raises(StudioError, match="[Rr]escan"):
        await studio.command(action, {**selection, "token": approved["token"], "confirmed": True})
    if permanent:
        await studio.command("restore-trash", selection)
    assert await studio.command("rescan", {}) == {"recovered": 1, "pending": 0}


@pytest.mark.parametrize("malformed", [False, True])
async def test_boot_cannot_clean_or_relabel_a_misplaced_receipt(interrupted, malformed):
    studio, _, directory, original = interrupted
    receipt = directory.parent / original["generation"] / "attempt.json"
    damaged = [] if malformed else {**original, "status": "superseded", "generation": directory.name}
    storage.atomic_json(receipt, damaged)
    before = audio(directory.parent)
    with pytest.raises(StudioError, match="identity"):
        Studio(studio.config, studio.engine).storage.recover()
    assert audio(directory.parent) == before
    assert read_json(receipt) == damaged


@pytest.fixture
async def pending_decision(overwrite, monkeypatch):
    studio, target, directory, original = overwrite
    sync = storage.sync_dir

    def detach_at_selector(path):
        if path == directory.parent and read_json(path / "take.json")["generation"] == target["generation"]:
            raise OSError(errno.EIO, "Failed selector flush")
        sync(path)

    def unavailable(*args):
        raise OSError(errno.EIO, "Drive disconnected before failure handling")

    with monkeypatch.context() as patch:
        patch.setattr(storage, "sync_dir", detach_at_selector)
        patch.setattr(studio.storage, "fail", unavailable)
        with pytest.raises(StudioError):
            await studio.command("stop", {})
    assert studio.snapshot(display=True)["recovery_pending"]
    assert await studio.command("rescan", {}) == {"recovered": 0, "pending": 1}
    assert (directory.parent / ".commit.json").is_file()
    return studio, target, directory, original


@pytest.mark.parametrize("choose_previous", [True, False])
@pytest.mark.parametrize("restart", [True, False])
async def test_verified_resolution_clears_only_the_matching_system_marker(pending_decision, choose_previous, restart):
    studio, target, directory, original = pending_decision
    transaction = target["generation"]
    selected = original["generation"] if choose_previous else transaction
    before = audio(directory.parent)
    unrelated = "gen-" + "b" * 32
    await studio._save_interruptions({transaction, unrelated})
    if restart:
        # Restart immediately after the drive resolution, before system card cleanup.
        studio.storage.resolve_commit(**TAKE, generation=selected, transaction=transaction)
        studio = Studio(studio.config, studio.engine)
        assert await studio.command("rescan", {}) == {"recovered": 0, "pending": 1}
    else:
        await studio.command("resolve-commit", {
            **TAKE, "generation": selected, "transaction": transaction, "confirmed": True,
        })
    assert read_json(studio.interruptions_path) == [unrelated]
    assert Studio(studio.config, studio.engine).interruptions == {unrelated}
    assert studio.storage.manifest(**TAKE)["generation"] == selected
    assert audio(directory.parent) == before


@pytest.mark.parametrize("choose_previous", [True, False])
async def test_rescan_keeps_unverified_resolution_pending(pending_decision, choose_previous):
    studio, target, directory, original = pending_decision
    transaction = target["generation"]
    selected = original["generation"] if choose_previous else transaction
    studio.storage.resolve_commit(**TAKE, generation=selected, transaction=transaction)
    receipt = directory / "attempt.json"
    correct = read_json(receipt)
    storage.atomic_json(receipt, {**correct, "frames": correct["frames"] + 1})
    restart = Studio(studio.config, studio.engine)
    assert await restart.command("rescan", {}) == {"recovered": 0, "pending": 1}
    assert read_json(studio.interruptions_path) == [transaction]
    assert read_json(receipt)["frames"] == correct["frames"] + 1
    storage.atomic_json(receipt, correct)
    assert await restart.command("rescan", {}) == {"recovered": 0, "pending": 0}
    assert not Studio(studio.config, studio.engine).snapshot(display=True)["recovery_pending"]
