"""Exercise the installed recorder using a uniquely named, expendable session.

Records real XR18 inputs. Optional playback sends a completely muted stereo
render, so this check does not require changing the mixer's live routing.
"""
import argparse
import json
from pathlib import Path
import subprocess
import time
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.error import HTTPError


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--duration", type=int, default=30)
    parser.add_argument("--report", default="hardware-report.json")
    parser.add_argument("--silent-playback", action="store_true")
    args = parser.parse_args()
    if args.duration < 1:
        parser.error("Duration must be positive")

    def call(path, payload=None):
        request = Request(args.url + path, data=json.dumps(payload).encode() if payload is not None else None,
                          headers={"Content-Type":"application/json", "X-Studio-Client":"1"})
        try:
            with urlopen(request, timeout=45) as response:
                return json.load(response)
        except HTTPError as error:
            try:
                detail = json.load(error).get("error",str(error))
            except (ValueError,AttributeError):
                detail = str(error)
            raise RuntimeError(detail) from error

    session = "Hardware validation " + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    report = {"session":session, "requested_seconds":args.duration,
              "started_at":datetime.now(timezone.utc).isoformat(), "status":"running", "samples":[]}
    report_path = Path(args.report).absolute()

    def save():
        temporary = report_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(report, indent=2))
        temporary.replace(report_path)

    owned = False
    try:
        status = call("/api/status")
        if status["state"] != "idle" or status["storage_error"] or not status["engine_online"]:
            raise RuntimeError("Recorder must be idle with a mounted drive and available engine")
        call("/api/arm", {"mode":"new", "session":session,
             "channels":[{"input":i, "name":f"Input {i}"} for i in range(1,19)]})
        owned = True
        call("/api/start", {})
        started = time.monotonic()
        last_log = -60
        save()
        while time.monotonic() - started < args.duration:
            time.sleep(min(1, max(.05, args.duration - (time.monotonic()-started))))
            status = call("/api/status")
            if status["state"] != "recording" or not status["active"] or status["active"]["session"] != session:
                raise RuntimeError(status.get("error") or "Recording ended or transport ownership changed")
            if status["engine"]["xruns"] != 0:
                raise RuntimeError("Audio overrun reported")
            elapsed = time.monotonic()-started
            if elapsed-last_log >= 30:
                sample = {"wall_seconds":round(elapsed,2), "frames":status["engine"]["frames"],
                          "audio_seconds":status["engine"]["seconds"], "xruns":status["engine"]["xruns"]}
                for name, argument in (("temperature","measure_temp"),("throttled","get_throttled")):
                    try:
                        sample[name] = subprocess.check_output(["vcgencmd",argument],text=True,timeout=5).strip()
                    except (OSError,subprocess.SubprocessError):
                        pass
                report["samples"].append(sample)
                save()
                print(json.dumps(sample), flush=True)
                last_log = elapsed
        stopped = call("/api/stop", {})
        owned = False
        loaded = stopped["loaded"]
        detail = call(f"/api/takes/{session.replace(' ', '%20')}/{loaded['take']}")
        if detail["status"] != "complete" or len(detail["channels"]) != 18:
            raise RuntimeError("Take did not finalise all 18 tracks")
        report.update({"take":loaded["take"], "frames":detail["frames"], "sample_rate":detail["sample_rate"],
                       "audio_seconds":detail["frames"]/detail["sample_rate"], "xruns":stopped["engine"]["xruns"]})
        if report["audio_seconds"] < args.duration - 2:
            raise RuntimeError("Recorded audio is unexpectedly shorter than the test interval")
        if args.silent_playback:
            mix = detail["mix"]
            for channel in mix["channels"]:
                channel["mute"] = True
            target = {"session":session,"take":loaded["take"]}
            call("/api/mix", {**target,"mix":mix})
            call("/api/render", target)
            deadline = time.monotonic()+300
            while True:
                render = call("/api/status")["render"]
                if render["state"] == "complete":
                    break
                if render["state"] == "error" or time.monotonic()>deadline:
                    raise RuntimeError(render.get("error") or "Stereo rendering timed out")
                time.sleep(.5)
            call("/api/load", target)
            call("/api/play", {"mode":"stereo"})
            owned = True
            time.sleep(min(2,args.duration/2))
            playing = call("/api/status")
            if playing["error"] or playing["engine"]["xruns"]:
                raise RuntimeError(playing.get("error") or "Playback underrun")
            call("/api/pause", {})
            call("/api/seek", {"seconds":.5})
            call("/api/play", {})
            time.sleep(.5)
            call("/api/stop", {})
            owned = False
            report["silent_stereo_playback"] = "passed"
        report["status"] = "passed"
    except BaseException as error:
        report.update({"status":"failed", "error":str(error)})
        raise
    finally:
        if owned:
            try:
                current = call("/api/status")
                target = current.get("active") or current.get("armed") or current.get("loaded") or {}
                if target.get("session") == session:
                    call("/api/stop", {})
            except Exception:
                pass
        report["ended_at"] = datetime.now(timezone.utc).isoformat()
        save()
        print(json.dumps(report,indent=2), flush=True)


if __name__ == "__main__":
    main()
