#!/usr/bin/env python3
"""Install or roll back the independent Studio HTTPS gateway on an appliance."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import tomllib
from urllib.request import urlopen


SOURCE = Path(__file__).resolve().parent / "recovery"
UNITS = Path("/etc/systemd/system")
EXEC = Path("/usr/local/libexec")
STATIC = Path("/usr/local/share/xr18-gateway/recovery")
NGINX = Path("/etc/xr18-studio/recovery-nginx.conf")
APPLIANCE = EXEC / "xr18-appliance.py"
BACKUP = Path("/var/lib/xr18-recovery-install/appliance.py")
HISTORY_CONFIG = Path("/etc/tmpfiles.d/xr18-recovery.conf")
FILES = {
    HISTORY_CONFIG: "xr18-recovery.conf",
    EXEC / "xr18_support.py": "xr18_support.py",
    EXEC / "xr18_history.py": "xr18_history.py",
    EXEC / "xr18_build.py": "xr18_build.py",
    EXEC / "xr18-recovery-api.py": "recovery-api.py",
    EXEC / "xr18-studio-upstream.py": "studio-upstream.py",
    UNITS / "xr18-web.service.d/gateway-upstream.conf": "gateway-upstream.conf",
    UNITS / "xr18-gateway.service": "xr18-gateway.service",
    UNITS / "xr18-recovery.service": "xr18-recovery.service",
    STATIC / "index.html": "index.html",
    STATIC / "recovery.css": "recovery.css",
    STATIC / "recovery.js": "recovery.js",
}


def run(*args, check=True):
    return subprocess.run(args, check=check, capture_output=True, text=True, timeout=90)


def put(path, data):
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            output.write(data)
            output.flush()
            os.fchmod(output.fileno(), 0o644)
            os.fsync(output.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def idle(port):
    with urlopen(f"http://127.0.0.1:{port}/api/status", timeout=4) as response:
        status = json.load(response)
    if (status.get("state") != "idle" or status.get("armed") or status.get("active")
            or status.get("soundcheck", {}).get("return_available")
            or status.get("render", {}).get("state") in {"queued", "rendering"}
            or status.get("appliance", {}).get("job", {}).get("state") == "running"):
        raise ValueError("Stop Studio activity and return routing to Live before changing the HTTPS gateway.")


def https(args, path):
    port = args.tls_port
    return run("curl", "--noproxy", "*", "--silent", "--show-error", "--fail", "--max-time", "6",
               "--cacert", str(args.ca), "--resolve", f"{args.hostname}:{port}:127.0.0.1",
               f"https://{args.hostname}:{port}{path}").stdout


def rollback(args):
    original = BACKUP.read_bytes()
    for service in ("xr18-gateway.service", "xr18-recovery.service"):
        if (UNITS / service).exists():
            run("systemctl", "disable", "--now", service)
    for path in (*FILES, NGINX):
        path.unlink(missing_ok=True)
    put(APPLIANCE, original)
    run("systemctl", "daemon-reload")
    run("systemctl", "restart", "xr18-appliance.service", "xr18-web.service")
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            https(args, "/api/status")
            print("Restored the original direct Studio HTTPS listener.")
            return
        except subprocess.SubprocessError:
            time.sleep(1)
    raise RuntimeError("The original files were restored but direct Studio HTTPS did not respond.")


def install(args):
    if any(path.exists() or path.is_symlink() for path in (*FILES, NGINX)):
        raise ValueError("Recovery files already exist. Inspect them or run --rollback before reinstalling.")
    if not shutil.which("nginx"):
        raise ValueError("Install the nginx package before installing the Recovery gateway.")
    port = tomllib.loads(Path("/etc/xr18-studio.toml").read_text())["studio"].get("port", 8080)
    idle(port)
    https(args, "/api/status")
    BACKUP.parent.mkdir(mode=0o700, exist_ok=True)
    if not BACKUP.exists():
        put(BACKUP, APPLIANCE.read_bytes())
    elif BACKUP.read_bytes() != APPLIANCE.read_bytes():
        raise ValueError("The installed appliance helper differs from the saved original.")
    try:
        for path, name in FILES.items():
            put(path, (SOURCE / name).read_bytes())
        # Optional history is retried by tmpfiles on future boots. Recovery
        # must still work even if its private state directory cannot be created.
        try:
            run("systemd-tmpfiles", "--create", str(HISTORY_CONFIG))
        except (OSError, subprocess.SubprocessError):
            print("Recovery history storage is unavailable. Check Diagnostics after installation.")
        config = (SOURCE / "gateway.conf").read_text()
        put(NGINX, config.replace("@PORT@", str(args.tls_port)).replace("@CERT@", args.cert).replace("@KEY@", args.key).encode())
        put(APPLIANCE, SOURCE.parent.joinpath("appliance-control.py").read_bytes())
        Path("/run/xr18-gateway").mkdir(mode=0o755, exist_ok=True)
        run("nginx", "-t", "-c", str(NGINX))
        run("systemd-analyze", "verify", str(UNITS / "xr18-gateway.service"), str(UNITS / "xr18-recovery.service"))
        run("systemctl", "daemon-reload")
        run("systemctl", "restart", "xr18-appliance.service")
        run("systemctl", "enable", "--now", "xr18-recovery.service")
        idle(port)
        run("systemctl", "restart", "xr18-web.service")
        run("systemctl", "enable", "--now", "xr18-gateway.service")
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            try:
                status = json.loads(https(args, "/recovery/api/status"))
                if status.get("services", {}).get("web") == "active" and "<h1>Recovery</h1>" in https(args, "/recovery/"):
                    https(args, "/api/status")
                    print("Studio and Recovery are responding over the original HTTPS address.")
                    return
            except subprocess.SubprocessError:
                pass
            time.sleep(1)
        raise RuntimeError("The gateway, Studio or Recovery diagnostic did not become ready.")
    except BaseException:
        rollback(args)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hostname", default="xr18-soundengineer.local")
    parser.add_argument("--tls-port", type=int, default=8443)
    parser.add_argument("--cert", default="/etc/xr18-studio/tls/server.crt")
    parser.add_argument("--key", default="/etc/xr18-studio/tls/server.key")
    parser.add_argument("--ca", type=Path, default=Path("/etc/xr18-studio/pki/ca.crt"))
    parser.add_argument("--rollback", action="store_true")
    args = parser.parse_args()
    if (os.geteuid() != 0 or not 1 <= args.tls_port <= 65535
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]+", args.hostname)
            or not all(re.fullmatch(r"/[A-Za-z0-9_./-]+", path) for path in (args.cert, args.key))):
        parser.error("Run as root with a valid Studio hostname, port and absolute TLS paths.")
    try:
        if args.rollback:
            config = tomllib.loads(Path("/etc/xr18-studio.toml").read_text())["studio"]
            if run("systemctl", "is-active", "--quiet", "xr18-engine.service", check=False).returncode == 0:
                idle(config.get("port", 8080))
            rollback(args)
        else:
            install(args)
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.stderr.strip() or str(error)) from None


if __name__ == "__main__":
    main()
