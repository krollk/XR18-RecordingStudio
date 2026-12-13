"""Real Studio file formats and simulated engine, release services and reboot clock."""
from dataclasses import replace
import json

import pytest

from studio.service import Studio
from studio.wav import inspect_wav
from test_appliance import appliance
from test_personal_mix import mix_value
from test_recovery import recovery_http
from test_service import record
from test_songs import song
from test_support_monitor import PRIVATE, get, recovery, rig
from test_support_rollback import assert_restored, device, files


async def test_reopen_studio_data_and_download_after_activation_failure(
        config, fake_engine, device, rig, recovery, monkeypatch):
    config = replace(config, drive=device.retained / "library", routing_backup=device.retained / "live.json")
    config.drive.mkdir()
    studio = Studio(config, fake_engine)
    try:
        await record(studio)
        take = studio.storage.manifest("Band", "take-0001")
        studio.songs.save({"revision": studio.songs.read()["revision"], "songs": [song()]})
        library = studio.songs.read()
        profile = await studio.personal_mixes.manage({"action": "create", "name": PRIVATE})
        saved = await studio.personal_mixes.member(profile["id"], {
            "action": "save", "revision": profile["revision"], "id": "test-mix",
            "name": PRIVATE, "mix": mix_value()})
    finally:
        await studio.close()

    device.original = files(device.retained)
    device.failure = "startup"
    with pytest.raises(ValueError, match="Previous release restored"):
        device.h.switch_release("candidate")
    assert_restored(device)

    restored = Studio(config, fake_engine)
    try:
        assert restored.songs.read() == library and library["songs"]
        assert await restored.personal_mixes.member(profile["id"], {}) == saved
        assert restored.storage.manifest("Band", "take-0001") == take
        tracks = list(restored.storage.generation("Band", "take-0001").glob("*.wav"))
        assert len(tracks) == 2
        assert all(inspect_wav(path)["frames"] == fake_engine.frames for path in tracks)
        rig.studio = restored.snapshot(display=True)
        rig.host["activation"] = device.h.activation_status()
        rig.now = 120000
        rig.monitor.collect()
        monkeypatch.setattr(recovery, "monitor", rig.monitor)
        with recovery_http(recovery) as connection:
            response, report = get(connection)
            assert response.status == 200 and report["activation"]["state"] == "rolled_back"
            for marker in (profile["id"], "Band", "take-0001", "Example", str(device.retained)):
                assert marker not in json.dumps(report)
    finally:
        await restored.close()
