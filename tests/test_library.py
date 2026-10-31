import asyncio
import io
import json
import tarfile
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer

from studio.service import Studio
from studio.storage import Storage, StudioError, atomic_json, new_track_filename, read_json, track_filename
from studio.web import create_app, STUDIO
from test_storage import armed, saved
from test_service import PAYLOAD, record


def test_rename_moves_whole_folders_and_preserves_sequence(config):
    storage = Storage(config)
    first = saved(storage)
    saved(storage)
    incomplete = storage.begin(armed("overwrite"))
    original = storage.generation("Rehearsal", "take-0001")
    files = {p.name: p.read_bytes() for p in original.iterdir()}
    storage.rename("Rehearsal", "Best performance", "take-0002")
    storage.rename("Rehearsal", "Opening song", "take-0001")
    storage.rename("Rehearsal", "Friday rehearsal")
    assert storage.sessions() == ["Friday rehearsal"]
    assert storage.next_take("Friday rehearsal") == "take-0003"
    assert not original.exists()
    moved = storage.generation("Friday rehearsal", "Opening song")
    assert {p.name: p.read_bytes() for p in moved.iterdir()} == files
    assert storage.manifest("Friday rehearsal", "Opening song")["generation"] == first["generation"]
    Storage(config).recover()
    takes = storage.takes("Friday rehearsal")
    take = next(t for t in takes if t["take"] == "Opening song")
    assert take["session"] == "Friday rehearsal"
    assert take["attempts"][0]["status"] == "incomplete"
    replacement = saved(storage, armed("overwrite", "Opening song", "Friday rehearsal"))
    assert replacement["take"] == "Opening song"
    assert saved(storage, armed(session="Friday rehearsal"))["take"] == "take-0003"


def test_rename_rejects_collision_paths_and_active_downloads(config):
    storage = Storage(config)
    saved(storage)
    saved(storage)
    before = storage.manifest("Rehearsal", "take-0001")
    for name in ("take-0002", "TAKE-0002", "../escape", ".hidden", "CON", "ends."):
        with pytest.raises(StudioError):
            storage.rename("Rehearsal", name, "take-0001")
    directory = storage.generation("Rehearsal", "take-0001")
    storage.pin(directory)
    for take in (None, "take-0001"):
        with pytest.raises(StudioError, match="downloads"):
            storage.rename("Rehearsal", "New name", take)
    storage.unpin(directory)
    assert storage.manifest("Rehearsal", "take-0001") == before
    assert storage.rename("Rehearsal", "take-0001", "take-0001")["take"] == "take-0001"


@pytest.mark.parametrize("name,expected", [("Pav Vocals", "pav_vocals"), ("Kelvin / Vocal?!", "kelvin_vocal"), ("Écho", "echo"), ("🎤", "input")])
def test_track_filename_normalization(name, expected):
    assert new_track_filename({"input": 1, "name": name}) == f"input1-{expected}.wav"
    assert track_filename({"input": 1}) == "ch-01.wav"
    with pytest.raises(StudioError):
        track_filename({"input": 1, "filename": "../other.wav"})
    with pytest.raises(StudioError):
        track_filename({"input": 1, "filename": "input2-other.wav"})


async def test_rename_serialization_and_loaded_playback(config, fake_engine):
    studio = Studio(config, fake_engine)
    await record(studio)
    await studio.command("arm", PAYLOAD)
    with pytest.raises(StudioError):
        await studio.command("rename", {"session": "Band", "name": "Other"})
    await studio.command("disarm", {})
    results = await asyncio.gather(*(studio.command("rename", {"session": "Band", "take": "take-0001", "name": name}) for name in ("First", "Second")), return_exceptions=True)
    assert sum(isinstance(r, StudioError) for r in results) == 1
    assert studio.loaded == {"session": "Band", "take": "First"}
    await studio.command("rename", {"session": "Band", "name": "New Band"})
    assert studio.loaded == {"session": "New Band", "take": "First"}
    await studio.command("play", {})
    tracks = fake_engine.calls[-1][1]["tracks"]
    assert Path(tracks[0]["path"]).name == "input1-voice.wav"
    assert all(Path(t["path"]).is_file() for t in tracks)
    with pytest.raises(StudioError):
        await studio.command("rename", {"session": "New Band", "name": "Other"})


async def test_renamed_http_downloads_archive_and_broadcast(config, fake_engine):
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        studio = client.app[STUDIO]
        await record(studio)
        headers = {"X-Studio-Client": "1"}
        for body in ({"session": "Band", "take": "take-0001", "name": "Best take"}, {"session": "Band", "name": "Saturday"}):
            response = await client.post("/api/rename", json=body, headers=headers)
            assert response.status == 200, await response.text()
        detail = await (await client.get("/api/takes/Saturday/Best%20take")).json()
        assert detail["take"] == "Best take" and detail["session"] == "Saturday"
        response = await client.get("/api/files/Saturday/Best%20take/input1-voice.wav?download=1")
        assert response.status == 200 and response.headers["Content-Disposition"] == 'attachment; filename="input1-voice.wav"'
        await response.read()
        response = await client.get("/api/archive/Saturday/Best%20take")
        with tarfile.open(fileobj=io.BytesIO(await response.read())) as tar:
            assert "Best take/input1-voice.wav" in tar.getnames()
            assert json.load(tar.extractfile("Best take/take.json"))["session"] == "Saturday"
        ws = await client.ws_connect("/ws")
        status = await ws.receive_json()
        assert status["loaded"] == {"session": "Saturday", "take": "Best take"}
        assert status["library_change"]["after"] == {"session": "Saturday"}
        await ws.close()


async def test_legacy_take_play_download_and_render_after_rename(config, native_process):
    # Convert a fixture into the original manifest/file format, then exercise it
    # through the real renderer and HTTP paths after moving both parent folders.
    storage = Storage(config)
    manifest = saved(storage)
    directory = storage.generation("Rehearsal", "take-0001")
    for channel in manifest["channels"]:
        filename = channel.pop("filename")
        (directory / filename).rename(directory / track_filename(channel))
    atomic_json(storage.take_path("Rehearsal", "take-0001") / "take.json", manifest)
    async with TestClient(TestServer(create_app(config))) as client:
        studio = client.app[STUDIO]
        await studio.command("rename", {"session": "Rehearsal", "take": "take-0001", "name": "Legacy"})
        await studio.command("rename", {"session": "Rehearsal", "name": "Archive"})
        await studio.command("load", {"session": "Archive", "take": "Legacy"})
        await studio.command("play", {})
        await studio.command("stop", {})
        response = await client.get("/api/files/Archive/Legacy/ch-01.wav")
        assert response.status == 200 and (await response.read()).startswith(b"RIFF")
        await studio.command("render", {"session": "Archive", "take": "Legacy"})
        await asyncio.wait_for(studio.render_task, 20)
        assert studio.render_status["state"] == "complete", studio.render_status
