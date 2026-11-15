import pytest
from aiohttp.test_utils import TestClient, TestServer

from studio.library import rf64_header, pcm_layout
from studio.storage import atomic_json, read_json, track_filename
from studio.web import STUDIO, create_app


RATE = 48000
FRAMES = 15
HEADERS = {"X-Studio-Client": "1"}


def source_take(storage):
    attempt = storage.begin({"mode": "new", "session": "Rehearsal", "sample_rate": RATE,
                             "channels": [{"input": 10, "name": "Snare"}, {"input": 16, "name": "Kick"}]})
    directory = storage.generation("Rehearsal", attempt["take"], attempt)
    for channel in attempt["channels"]:
        data = b"".join((channel["input"] * 100 + i).to_bytes(3, "little") for i in range(FRAMES))
        (directory / track_filename(channel)).write_bytes(rf64_header(len(data), RATE) + data + b"\0")
    atomic_json(directory / "annotations.json", {"notes": "Room check", "tags": ["practice"], "favourite": True,
        "markers": [{"name": "Start", "seconds": 0},
                    {"name": "Crosses cut", "seconds": 2 / RATE, "end_seconds": 10 / RATE},
                    {"name": "Inside selection", "seconds": 4 / RATE},
                    {"name": "End", "seconds": FRAMES / RATE}]})
    return storage.commit(attempt, FRAMES), directory


@pytest.mark.parametrize("operation,indices,markers", [
    ("trim", range(3, 8), [("Crosses cut", 0, 5), ("Inside selection", 1, None)]),
    ("cut", [0, 1, 2, *range(8, FRAMES)], [("Start", 0, None), ("Crosses cut", 2, 5), ("End", 10, None)]),
])
async def test_audio_edit_writes_aligned_samples_as_new_take(config, fake_engine, operation, indices, markers):
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        storage = client.server.app[STUDIO].storage
        original, directory = source_take(storage)
        before = {p.name: p.read_bytes() for p in directory.iterdir()}
        payload = {"session": "Rehearsal", "take": original["take"], "generation": original["generation"],
                   "operation": operation, "start_frame": 3, "end_frame": 8}
        response = await client.post("/api/edit-take-audio", json=payload, headers=HEADERS)
        assert response.status == 200, await response.text()
        edited = await response.json()
        assert edited["frames"] == len(indices)
        assert edited["take"] != original["take"]
        assert edited["edited_from"]["generation"] == original["generation"]
        out = storage.generation("Rehearsal", edited["take"], edited)
        for channel in edited["channels"]:
            wav = out / track_filename(channel)
            layout = pcm_layout(wav, complete=True)
            assert layout["frames"] == len(indices) and layout["rate"] == RATE
            actual = wav.read_bytes()[layout["offset"]:layout["offset"] + len(indices) * 3]
            assert actual == b"".join((channel["input"] * 100 + i).to_bytes(3, "little") for i in indices)
        assert [(m["name"], round(m["seconds"] * RATE),
                 round(m["end_seconds"] * RATE) if "end_seconds" in m else None)
                for m in edited["annotations"]["markers"]] == markers
        assert edited["annotations"]["notes"] == "Room check"
        assert edited["annotations"]["tags"] == ["practice"]
        assert {p.name: p.read_bytes() for p in directory.iterdir()} == before
        assert read_json(directory.parent / "take.json") == original


async def test_audio_edit_rejects_stale_or_empty_edits(config, fake_engine):
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        storage = client.server.app[STUDIO].storage
        original, _ = source_take(storage)
        payload = {"session": "Rehearsal", "take": original["take"], "generation": original["generation"],
                   "operation": "cut", "start_frame": 0, "end_frame": FRAMES}
        response = await client.post("/api/edit-take-audio", json=payload, headers=HEADERS)
        assert response.status == 400
        response = await client.post("/api/edit-take-audio", json={**payload, "generation": "stale", "end_frame": 7}, headers=HEADERS)
        assert response.status == 409
        assert [take["take"] for take in storage.takes("Rehearsal")] == [original["take"]]
