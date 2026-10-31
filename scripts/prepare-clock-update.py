"""Package the tested clock feature and a one-use Pi preparation script."""
import hashlib
from pathlib import Path
import tarfile

root = Path(__file__).resolve().parents[1]
out = root / "artifacts/clock"
out.mkdir(parents=True, exist_ok=True)
bundle = out / "studio-20261026-clock.tar.gz"
with tarfile.open(bundle, "w:gz") as archive:
    for file in sorted((root / "studio").rglob("*")):
        if file.is_file() and "__pycache__" not in file.parts and file.suffix != ".pyc":
            if file.is_symlink():
                raise ValueError(f"Unexpected symlink: {file}")
            archive.add(file, arcname=file.relative_to(root).as_posix(), recursive=False)
    for name in ("appliance-control.py", "manage-releases.py"):
        archive.add(root / "deploy" / name, arcname="deploy/" + name, recursive=False)

digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
script = r'''#!/usr/bin/env python3
"""Prepare the offline-clock release and install its narrowly scoped helper.

No clock change, recording, routing or network configuration is performed here.
The studio update is activated separately through its existing maintenance API.
"""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tarfile
import tempfile
import urllib.request

EXPECTED_BUNDLE = "BUNDLE_DIGEST"
EXPECTED_HELPER = "d400e61f2a73d895bf5ecfa8197df04638172d4aba0fede5925450fd71c35bda"
RELEASE = "studio-20261026-clock"
if os.geteuid() != 0:
    raise SystemExit("Run this script with sudo on the Pi")

def run(*args):
    return subprocess.check_output(args, text=True, timeout=40).strip()

def helper_status():
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(20)
        client.connect("/run/xr18-appliance.sock")
        client.sendall(b'{"op":"status"}\n')
        with client.makefile("rb") as reply:
            return json.loads(reply.readline(262144))

bundle = Path(__file__).with_name("studio-20261026-clock.tar.gz").read_bytes()
if hashlib.sha256(bundle).hexdigest() != EXPECTED_BUNDLE:
    raise SystemExit("Bundle checksum mismatch; nothing changed")
helper = Path("/usr/local/libexec/xr18-appliance.py")
if hashlib.sha256(helper.read_bytes()).hexdigest() != EXPECTED_HELPER:
    raise SystemExit("Installed helper has changed; inspect it before proceeding")
if Path("/opt/xr18-studio/current").resolve().name != "studio-20261025-r2":
    raise SystemExit("Current release has changed; inspect it before proceeding")
with urllib.request.urlopen("http://127.0.0.1:8080/api/status", timeout=5) as reply:
    state = json.load(reply)
if (state.get("state") != "idle" or not state.get("engine_online")
        or state.get("soundcheck", {}).get("return_available")
        or state.get("render", {}).get("state") in ("queued", "rendering")
        or state.get("appliance", {}).get("job", {}).get("state") == "running"):
    raise SystemExit("Stop/disarm transport and Return Live before installing")
ntp_before = run("timedatectl", "show", "-p", "NTP", "--value")
work = Path(tempfile.mkdtemp(prefix="clock-install-", dir="/var/lib/xr18-appliance"))
work.chmod(0o700)
source = work / "source"
source.mkdir()
with tarfile.open(fileobj=io.BytesIO(bundle), mode="r:gz") as archive:
    archive.extractall(source, filter="data")
for path in source.rglob("*"):
    path.chmod(0o755 if path.is_dir() else 0o644)
(source / "build").mkdir()
shutil.copy2("/opt/xr18-studio/current/xr18-engine", source / "build/xr18-engine")
spec = importlib.util.spec_from_file_location("release_manager", source / "deploy/manage-releases.py")
manager = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manager)
manager.stage(source, RELEASE, "Offline clock sync from phone or tablet")
backup = work / "xr18-appliance.before.py"
shutil.copy2(helper, backup)
replacement = helper.with_suffix(".clock-next")
try:
    shutil.copy2(source / "deploy/appliance-control.py", replacement)
    os.chown(replacement, 0, 0)
    replacement.chmod(0o644)
    os.replace(replacement, helper)
    run("systemctl", "restart", "xr18-appliance.service")
    status = helper_status()
    if not status.get("ok") or not status.get("clock", {}).get("available"):
        raise RuntimeError(f"Clock helper health check failed: {status}")
    if run("timedatectl", "show", "-p", "NTP", "--value") != ntp_before:
        raise RuntimeError("NTP configuration unexpectedly changed")
except BaseException:
    shutil.copy2(backup, replacement)
    os.replace(replacement, helper)
    run("systemctl", "restart", "xr18-appliance.service")
    raise
print("CLOCK UPDATE PREPARED")
print(json.dumps({"release": RELEASE, "clock": status["clock"], "helper_backup": str(backup)}, indent=2))
'''
(out / "xr18-prepare-clock-update.py").write_text(script.replace("BUNDLE_DIGEST", digest), encoding="utf-8", newline="\n")
print(f"Bundle: {bundle}\nSHA256: {digest}")
