import asyncio
from dataclasses import replace
from pathlib import Path
import os
import subprocess
import time
import wave
import copy

import pytest
from studio.config import Config


@pytest.fixture(autouse=True)
def no_public_lyric_requests(monkeypatch):
    # Integration tests must opt into a source fixture, never hit the public API.
    from unittest.mock import AsyncMock
    monkeypatch.setattr('studio.song_lookup.search_lyrics', AsyncMock(return_value=[]))


@pytest.fixture
def fake_mixer(monkeypatch):
    from studio import service
    from studio.routing import profile
    state = {"device": "Test", "values": profile("recording"), "switches": []}

    def apply(ip, target, save, expected):
        save({"device": state["device"], "values": copy.deepcopy(state["values"])})
        state["values"] = copy.deepcopy(target)
        state["switches"].append(copy.deepcopy(target))
        return {"device": state["device"], "values": copy.deepcopy(target)}

    monkeypatch.setattr(service, "apply_routing", apply)
    return state


@pytest.fixture
def config(tmp_path):
    drive = tmp_path / "drive"
    drive.mkdir()
    return Config(drive=drive, require_mount=False, reserve_bytes=0, minimum_minutes=1,
                  socket=str(tmp_path / "engine.sock"),
                  engine=str(Path(os.environ.get("XR_TEST_ENGINE", "build/xr18-engine")).absolute()),
                  routing_backup=tmp_path / "routing-backup.json", sharing_socket=str(tmp_path / "sharing.sock"))


def write_audio(directory, channels, frames=4800, rate=48000):
    for channel in channels:
        from studio.storage import track_filename
        with wave.open(str(directory / track_filename(channel)), "wb") as f:
            f.setparams((1, 3, rate, frames, "NONE", "not compressed"))
            f.writeframes(b"\x00\x00\x01" * frames)


class FakeEngine:
    def __init__(self):
        self.mode = "idle"
        self.error = ""
        self.frames = 4800
        self.calls = []
        self.record = None
        self.fail_record = False

    async def call(self, command, **values):
        from studio.storage import StudioError
        self.calls.append((command, values))
        if command == "record" and self.fail_record:
            raise StudioError("USB disconnected")
        if command == "monitor":
            self.mode, self.error = "monitoring", ""
        elif command == "record":
            self.mode, self.error, self.record = "recording", "", values
        elif command == "stop":
            if self.record:
                write_audio(Path(self.record["directory"]), self.record["channels"], self.frames, self.record["rate"])
                self.record = None
            self.mode = "idle"
        elif command == "play":
            self.mode = "playing"
        elif command == "pause":
            self.mode = "paused"
        elif command == "resume":
            self.mode = "playing"
        return {"ok": True, "mode": self.mode, "error": self.error, "frames": self.frames,
                "seconds": self.frames/48000, "sample_rate": 48000, "meters": [0]*18}


@pytest.fixture
def fake_engine():
    return FakeEngine()


@pytest.fixture
def native_process(config, request):
    if os.name != "posix" or not Path(config.engine).is_file():
        pytest.skip("Compile the native engine on Linux before running native tests")
    command = [config.engine, "--socket", config.socket, "--simulate"]
    if getattr(request, "param", 0):
        command += ["--fail-after-frames", str(request.param)]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    for _ in range(100):
        if Path(config.socket).exists():
            break
        if process.poll() is not None:
            raise RuntimeError(process.stderr.read().decode())
        time.sleep(.02)
    else:
        process.terminate()
        raise RuntimeError("Engine did not start")
    yield process
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()

