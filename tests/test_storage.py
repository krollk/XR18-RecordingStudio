from dataclasses import replace
import json
from pathlib import Path
import pytest

from studio.storage import Storage, StudioError, read_json
from studio.wav import inspect_wav
from conftest import write_audio


CHANNELS = [{"input": 1, "name": "Voice"}, {"input": 18, "name": "Keys"}]


def armed(mode="new", take="take-0001", session="Rehearsal"):
    return {"mode": mode, "session": session, "take": take, "channels": CHANNELS, "sample_rate": 48000}


def saved(storage, target=None):
    attempt = storage.begin(target or armed())
    directory = storage.generation(attempt["session"], attempt["take"], attempt)
    write_audio(directory, attempt["channels"])
    return storage.commit(attempt, 4800)


def test_new_take_allocation_and_audio(config):
    storage = Storage(config)
    assert storage.next_take("Rehearsal") == "take-0001"
    assert not storage.root.exists()
    first = saved(storage)
    second = saved(storage)
    assert [t["take"] for t in storage.takes("Rehearsal")] == ["take-0001", "take-0002"]
    assert first["frames"] == 4800
    assert storage.next_take("Rehearsal") == "take-0003"
    directory = storage.generation("Rehearsal", second["take"])
    assert inspect_wav(directory / "input18-keys.wav")["frames"] == 4800


def test_overwrite_commits_only_after_success(config):
    storage = Storage(config)
    old = saved(storage)
    other = saved(storage)
    old_directory = storage.generation("Rehearsal", "take-0001")
    attempt = storage.begin(armed("overwrite"))
    assert storage.manifest("Rehearsal", "take-0001") == old
    assert old_directory.exists()
    directory = storage.generation("Rehearsal", "take-0001", attempt)
    write_audio(directory, attempt["channels"], frames=9600)
    result = storage.commit(attempt, 9600)
    assert result["generation"] != old["generation"]
    assert not old_directory.exists()
    assert storage.manifest("Rehearsal", "take-0002") == other


def test_failed_overwrite_and_restart_preserve_previous(config):
    storage = Storage(config)
    old = saved(storage)
    attempt = storage.begin(armed("overwrite"))
    storage.recover()
    assert storage.manifest("Rehearsal", "take-0001") == old
    directory = storage.generation("Rehearsal", "take-0001", attempt)
    assert read_json(directory / "attempt.json")["status"] == "incomplete"


def test_mismatched_channels_cannot_commit(config):
    storage = Storage(config)
    old = saved(storage)
    attempt = storage.begin(armed("overwrite"))
    directory = storage.generation("Rehearsal", "take-0001", attempt)
    write_audio(directory, attempt["channels"], 9600)
    write_audio(directory, attempt["channels"][:1], 4800)
    with pytest.raises(StudioError, match="matching frame counts"):
        storage.commit(attempt, 9600)
    assert storage.manifest("Rehearsal", "take-0001") == old


def test_download_pin_delays_old_generation_cleanup(config):
    storage = Storage(config)
    saved(storage)
    directory = storage.generation("Rehearsal", "take-0001")
    storage.pin(directory)
    saved(storage, armed("overwrite"))
    assert directory.exists()
    storage.unpin(directory)
    assert not directory.exists()


def test_restart_finishes_cleanup_after_durable_commit(config):
    storage = Storage(config)
    saved(storage)
    previous_directory = storage.generation("Rehearsal", "take-0001")
    storage.pin(previous_directory)
    replacement = saved(storage, armed("overwrite"))
    assert previous_directory.exists()
    restarted = Storage(config)
    restarted.recover()
    assert restarted.manifest("Rehearsal", "take-0001") == replacement
    assert not previous_directory.exists()


def test_missing_mount_does_not_create_fallback(config):
    storage = Storage(replace(config, require_mount=True, drive_uuid="abc"))
    with pytest.raises(StudioError, match="not mounted"):
        storage.begin(armed())
    assert not storage.root.exists()


def test_disk_reserve_and_traversal(config):
    storage = Storage(config)
    with pytest.raises(StudioError, match="Insufficient"):
        storage.check(2**63)
    for bad in ("../other", "..", "/tmp", "bad/name", " trailing ", "CON", "nul.txt", "LPT1"):
        with pytest.raises(StudioError):
            storage.begin(armed(session=bad))
    assert not storage.root.exists()


def test_symlink_escape_rejected(config, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (config.drive / "recordings").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Symlinks unavailable")
    with pytest.raises(StudioError, match="Symlinks"):
        Storage(config).begin(armed())
    assert not list(outside.iterdir())

