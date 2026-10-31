"""Verify overwrite transactions on the installed recorder's own test session."""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
import time
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url",default="http://127.0.0.1:8080")
    parser.add_argument("--report",default="overwrite-report.json")
    args = parser.parse_args()
    def call(path, payload=None):
        req = Request(args.url+path,data=json.dumps(payload).encode() if payload is not None else None,
                      headers={"Content-Type":"application/json","X-Studio-Client":"1"})
        with urlopen(req,timeout=45) as response:
            return json.load(response)
    def detail(session,take):
        return call(f"/api/takes/{session.replace(' ','%20')}/{take}")
    session = "Overwrite validation "+datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    report = {"session":session,"status":"running"}
    owned = False
    try:
        if call("/api/status")["state"] != "idle":
            raise RuntimeError("Recorder is busy")
        channels = [{"input":1,"name":"Overwrite check"}]
        for take in ("take-0001","take-0002"):
            call("/api/arm",{"mode":"new","session":session,"channels":channels})
            owned = True
            call("/api/start",{})
            time.sleep(2)
            call("/api/stop",{})
            owned = False
            detail(session,take)
        first = detail(session,"take-0001")
        other = detail(session,"take-0002")
        payload = {"mode":"overwrite","session":session,"take":"take-0001","channels":channels}
        call("/api/arm",payload)
        owned = True
        if detail(session,"take-0001")["generation"] != first["generation"]:
            raise RuntimeError("Arming changed the committed take")
        call("/api/disarm",{})
        owned = False
        call("/api/arm",payload)
        owned = True
        call("/api/start",{})
        time.sleep(2)
        if detail(session,"take-0001")["generation"] != first["generation"]:
            raise RuntimeError("Previous audio was replaced before successful Stop")
        call("/api/stop",{})
        owned = False
        replacement = detail(session,"take-0001")
        if replacement["generation"] == first["generation"] or detail(session,"take-0002")["generation"] != other["generation"]:
            raise RuntimeError("Overwrite selected the wrong generation or affected another take")
        report.update({"status":"passed","original_generation":first["generation"],
                       "replacement_generation":replacement["generation"],"other_take_generation":other["generation"]})
    except BaseException as error:
        report.update({"status":"failed","error":str(error)})
        raise
    finally:
        if owned:
            current = call("/api/status")
            target = current.get("active") or current.get("armed") or {}
            if target.get("session") == session:
                call("/api/stop",{})
        Path(args.report).write_text(json.dumps(report,indent=2))
        print(json.dumps(report,indent=2))


if __name__ == "__main__":
    main()
