"""Short, silent playback/routing check. Keeps generated files in recoverable Trash."""
import json
import os
import pwd
import sys
sys.dont_write_bytecode = True
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen
from urllib.error import HTTPError

sys.path.insert(0, "/opt/xr18-studio/current")
from studio.config import Config
from studio.storage import Storage, track_filename
from studio.library import rf64_header
from studio.routing import read_routing, hybrid_profile


def call(command, payload=None):
    request = Request("http://127.0.0.1:8080/api/" + command,
                      data=json.dumps(payload).encode() if payload is not None else None,
                      headers={"Content-Type": "application/json", "X-Studio-Client": "1"})
    try:
        with urlopen(request, timeout=45) as response:
            return json.load(response)
    except HTTPError as error:
        raise RuntimeError(error.read().decode()) from error


def main():
    config = Config.load("/etc/xr18-studio.toml")
    status = call("status")
    assert status["state"] == "idle" and not status["soundcheck"]["return_available"]
    previous = {"session": "Drums Balance", "take": "take-0001"}
    user_take = call("takes/" + quote(previous["session"]) + "/" + previous["take"])
    before = read_routing(status["console"]["ip"])
    session = "Release verification " + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    storage = Storage(config)
    attempt = storage.begin({"mode": "new", "session": session, "sample_rate": 48000,
                             "channels": [{"input": n, "name": "Silent check " + str(n)} for n in range(1,19)]})
    frames = 48000 * 20
    folder = storage.generation(session, attempt["take"], attempt)
    for channel in attempt["channels"]:
        with (folder / track_filename(channel)).open("xb") as f:
            f.write(rf64_header(frames * 3, 48000))
            f.write(bytes(frames * 3))
    storage.commit(attempt, frames)
    account = pwd.getpwnam("xr18-studio")
    test_folder = storage.root / session
    for path in [test_folder, *test_folder.rglob("*")]:
        os.chown(path, account.pw_uid, account.pw_gid)
    target = {"session": session, "take": attempt["take"]}
    report = {"session": session, "switches": [], "status": "running"}
    try:
        live = [1, 17, 18]
        expected = hybrid_profile(live, before["values"])
        call("transition", {"milliseconds": 5})
        call("play", {**target, "mode": "multitrack", "live_inputs": live,
                      "loop": {"enabled": True, "start": 1, "end": 3}})
        actual = read_routing(status["console"]["ip"])
        assert actual["values"] == expected
        report["hybrid_routing_verified"] = live
        for start in (4, 7, 1, 13, 4, 16, 7, 1):
            began = time.monotonic()
            call("loop", {"enabled": True, "start": start, "end": start+2, "restart": True})
            time.sleep(.4)
            first = call("status")
            time.sleep(.25)
            second = call("status")
            assert second["state"] == "playing" and not second["error"]
            assert first["engine"]["seconds"] != second["engine"]["seconds"]
            assert second["engine"]["xruns"] == 0
            assert start <= second["engine"]["seconds"] < start+2
            report["switches"].append({"start": start, "position": second["engine"]["seconds"], "xruns":0})
        call("pause", {})
        call("seek", {"seconds": 1.5})
        time.sleep(.35)  # Status is a periodically published snapshot.
        paused = call("status")["engine"]["seconds"]
        time.sleep(.3)
        assert call("status")["engine"]["seconds"] == paused
        call("play", {})
        time.sleep(.4)
        assert call("status")["engine"]["xruns"] == 0
        assert read_routing(status["console"]["ip"])["values"] == expected
        report["pause_seek_resume"] = "passed"
        call("return-live", {})
        assert read_routing(status["console"]["ip"])["values"] == before["values"]
        report["return_live_exact_match"] = True
        report["diagnostics"] = call("diagnostics", {})["checks"]
        assert all(c["ok"] for c in report["diagnostics"])
        prepared = call("prepare-delete", {"session": session})
        trash = call("delete", {"session": session, "token": prepared["token"], "confirmed":True})
        report["trash"] = trash
        restored = call("restore-trash", {"id": trash["trash_id"]})
        assert restored["session"] == session
        prepared = call("prepare-delete", {"session": session})
        call("delete", {"session":session, "token":prepared["token"], "confirmed":True})
        report["trash_restore"] = "passed; generated silence left in Trash"
        after = call("takes/" + quote(previous["session"]) + "/" + previous["take"])
        assert after["annotations"] == user_take["annotations"] and after["generation"] == user_take["generation"]
        report["user_markers_unchanged"] = len(after["annotations"]["markers"])
        report["status"] = "passed"
    except BaseException as error:
        report.update(status="failed", error=str(error))
        raise
    finally:
        try:
            if call("status")["soundcheck"]["return_available"]:
                call("return-live", {})
            call("transition", {"milliseconds":0})
            call("load", previous)
        finally:
            Path("/home/xradmin/improvements-hardware-check.json").write_text(json.dumps(report, indent=2))
            print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    main()
