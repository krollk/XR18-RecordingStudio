#!/usr/bin/env python3
"""Provision a fresh, headless XR18 Studio on Debian with systemd."""
import argparse
from contextlib import suppress
import fcntl
import pwd
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
from urllib.request import urlopen

SOURCE = Path(__file__).resolve().parent.parent
STATE = Path("/var/lib/xr18-studio-install")
BASE = Path("/opt/xr18-studio")
CONFIG = Path("/etc/xr18-studio.toml")
FSTAB = Path("/etc/fstab")
DRIVE = Path("/mnt/xr18")
PKI = Path("/etc/xr18-studio/pki")
TLS = Path("/etc/xr18-studio/tls")
RELEASE = "studio-20261201-xrsm97-member-menu"
SERVICES = (
    "xr18-engine.service", "xr18-web.service", "xr18-appliance.socket",
    "xr18-http-local.service", "xr18-gateway.service", "xr18-recovery.service",
    "avahi-daemon.service",
)


def atomic_write(path, contents, mode=0o600):
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def live_state(url, context=None, *, release=None):
    error = "no response"
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            with urlopen(url + "/api/status", context=context, timeout=5) as reply:
                status = json.load(reply)
            if status.get("engine_online") and not status.get("storage_error"):
                if release is None or status.get("appliance", {}).get("current") == release:
                    return
            error = status.get("storage_error") or "audio engine or release is still starting"
        except (OSError, ValueError) as exc:
            error = str(exc)
        time.sleep(1)
    raise ValueError(f"Studio failed its health check at {url}: {error}")


class Install:
    def __init__(self, args, log):
        self.args = args
        self.log = log
        self.http = "http://127.0.0.1:8080"
        self.https = f"https://{args.address}:8443"
        self.python = BASE / ".venv/bin/python"
        self.apt = ("apt-get", "-o", "Acquire::Retries=3", "-o", "DPkg::Lock::Timeout=60")
        self.phase = "preflight"

    def run(self, *command):
        print("+", *command, file=self.log, flush=True)
        subprocess.run(command, cwd=SOURCE, stdout=self.log, stderr=subprocess.STDOUT, check=True)

    def output(self, *command, accepted=(0,)):
        result = subprocess.run(command, text=True, stdout=subprocess.PIPE, stderr=self.log)
        if result.returncode not in accepted:
            result.check_returncode()
        return result.stdout.strip()

    def check_drive(self):
        mount = self.output("findmnt", "-n", "--mountpoint", str(DRIVE), "-o", "UUID,FSTYPE,OPTIONS")
        uuid, filesystem, options = mount.split()
        if uuid.lower() != self.args.drive_uuid.lower() or filesystem not in {"ext4", "ntfs3"}:
            raise ValueError(f"Unexpected recording filesystem at {DRIVE}: {mount}")
        if "rw" not in options.split(",") or DRIVE.stat().st_dev == Path("/").stat().st_dev:
            raise ValueError(f"{DRIVE} must be a separate writable recording filesystem")

    def mount_drive(self):
        devices = self.output("blkid", "-t", f"UUID={self.args.drive_uuid}", "-o", "device", accepted=(0, 2)).splitlines()
        if len(devices) != 1 or not stat.S_ISBLK(Path(devices[0]).stat().st_mode):
            raise ValueError(f"Connect exactly one recording drive with UUID {self.args.drive_uuid}")
        disk = Path(devices[0]).resolve()
        root_uuid = self.output("findmnt", "-no", "UUID", "--target", "/")
        if root_uuid.lower() == self.args.drive_uuid.lower():
            raise ValueError("The OS filesystem cannot be used as the recording drive")
        filesystem = self.output("blkid", "-s", "TYPE", "-o", "value", str(disk))
        if filesystem not in {"ext4", "ntfs"}:
            raise ValueError(f"Unsupported recording filesystem: {filesystem}")
        expected = "ntfs3" if filesystem == "ntfs" else filesystem
        if DRIVE.is_symlink():
            raise ValueError(f"Refusing a symlink at {DRIVE}")
        DRIVE.mkdir(exist_ok=True, mode=0o755)
        mounted = subprocess.run(("mountpoint", "-q", str(DRIVE))).returncode == 0
        if mounted:
            self.check_drive()
        elif any(DRIVE.iterdir()):
            raise ValueError(f"Refusing to hide existing files under {DRIVE}")

        entry = self.output("findmnt", "--fstab", "--evaluate", "--mountpoint", str(DRIVE),
                            "-n", "-o", "SOURCE,FSTYPE", accepted=(0, 1))
        original = None
        if entry:
            if len(entry.splitlines()) != 1 or entry.split() != [str(disk), expected]:
                raise ValueError(f"Existing fstab entry for {DRIVE} points to a different disk or driver")
        else:
            options = "defaults,nofail,noatime,x-systemd.device-timeout=10s"
            if expected == "ntfs3":
                try:
                    studio = pwd.getpwnam("xr18-studio")
                except KeyError:
                    self.run("useradd", "--system", "--user-group", "--no-create-home",
                             "--shell", "/usr/sbin/nologin", "xr18-studio")
                    studio = pwd.getpwnam("xr18-studio")
                options += f",uid={studio.pw_uid},gid={studio.pw_gid},umask=0007,windows_names"
            original = FSTAB.read_bytes()
            backup = STATE / "fstab.before"
            if not backup.exists():
                atomic_write(backup, original)
            pass_number = 2 if expected == "ext4" else 0
            line = f"UUID={self.args.drive_uuid} {DRIVE} {expected} {options} 0 {pass_number}\n"
            atomic_write(FSTAB, original.rstrip(b"\n") + b"\n" + line.encode(), 0o644)
        try:
            self.run("systemctl", "daemon-reload")
            if not mounted:
                self.run("timeout", "45", "mount", str(DRIVE))
            self.check_drive()
        except (OSError, ValueError, subprocess.CalledProcessError):
            if original is not None:
                atomic_write(FSTAB, original, 0o644)
                with suppress(subprocess.CalledProcessError):
                    self.run("systemctl", "daemon-reload")
            raise

    def install_base(self):
        self.check_drive()
        self.run("bash", SOURCE / "deploy/install.sh", self.args.drive_uuid, DRIVE, self.args.device)
        live_state(self.http)

    def install_dependencies(self):
        for state in ("is-active", "is-enabled"):
            if subprocess.run(("systemctl", state, "--quiet", "nginx.service")).returncode == 0:
                raise ValueError("An existing nginx.service is active or enabled")
        self.run("systemctl", "mask", "nginx.service")
        self.run(*self.apt, "install", "-y", "--no-install-recommends",
                 "curl", "nftables", "nginx", "avahi-daemon")
        self.run(self.python, "-m", "pip", "check")
        self.run("ffmpeg", "-version")

    def install_release(self):
        manage = SOURCE / "deploy/manage-releases.py"
        release_path = BASE / "releases" / RELEASE
        if subprocess.run(("systemctl", "is-active", "--quiet", "xr18-appliance.socket")).returncode:
            self.run(sys.executable, manage, "install")
        if not release_path.exists():
            self.run(sys.executable, manage, "stage", "--source", SOURCE, "--id", RELEASE,
                     "--label", "Studio XRSM-97 Member profiles", "--research-worker",
                     "--engine", BASE / "build/xr18-engine")
        if (BASE / "current").resolve() != release_path:
            self.run(sys.executable, manage, "activate", RELEASE)
        live_state(self.http, release=RELEASE)

    def enable_https(self):
        certificates = (PKI / "ca.crt", PKI / "ca.key", TLS / "server.crt", TLS / "server.key")
        if not any(path.exists() for path in certificates):
            self.run(self.python, SOURCE / "deploy/prepare-https.py", "--hostname",
                     self.args.hostname, "--ip", self.args.address)
        elif not all(path.is_file() for path in certificates):
            raise ValueError(f"Incomplete certificates under {PKI.parent}; preserve them before retrying")
        original = CONFIG.read_bytes()
        text = original.decode()
        if set(tomllib.loads(text)) != {"studio"}:
            raise ValueError(f"Unexpected sections in {CONFIG}")
        settings = {
            "tls_cert": str(TLS / "server.crt"), "tls_key": str(TLS / "server.key"),
            "tls_port": 8443, "mixer_ip": self.args.mixer_ip,
        }
        for name, value in settings.items():
            text = re.sub(rf"^{name}\s*=.*(?:\n|$)", "", text, flags=re.MULTILINE)
            text = text.rstrip() + f"\n{name} = {json.dumps(value)}\n"
        atomic_write(CONFIG, text.encode(), 0o644)
        try:
            self.run("systemctl", "restart", "xr18-web.service")
            live_state(self.https, self.tls_context(), release=RELEASE)
        except (OSError, ValueError, subprocess.CalledProcessError):
            atomic_write(CONFIG, original, 0o644)
            self.run("systemctl", "restart", "xr18-web.service")
            raise

    def tls_context(self):
        return ssl.create_default_context(cafile=str(PKI / "ca.crt"))

    def enable_http_guard(self):
        service = "xr18-http-local.service"
        if subprocess.run(("systemctl", "is-active", "--quiet", service)).returncode == 0:
            return
        files = (
            Path("/etc/xr18-studio/http-local.nft"),
            Path("/etc/systemd/system") / service,
            Path("/etc/systemd/system/xr18-web.service.d/http-local.conf"),
        )
        if any(path.exists() or path.is_symlink() for path in files):
            raise ValueError("Inspect the previous HTTP guard files before retrying")
        try:
            self.run(sys.executable, SOURCE / "deploy/restrict-http.py",
                     "--https-address", self.args.address)
        except (OSError, subprocess.CalledProcessError):
            if any(path.exists() for path in files):
                with suppress(subprocess.CalledProcessError):
                    self.run("systemctl", "disable", "--now", service)
                for path in files:
                    path.unlink(missing_ok=True)
                with suppress(subprocess.CalledProcessError):
                    self.run("nft", "delete", "table", "inet", "xr18_local_http")
                self.run("systemctl", "daemon-reload")
                self.run("systemctl", "start", "xr18-web.service")
            raise

    def enable_recovery(self):
        if subprocess.run(("systemctl", "is-active", "--quiet", "xr18-gateway.service")).returncode:
            self.run(sys.executable, SOURCE / "deploy/install-recovery.py",
                     "--hostname", self.args.hostname)

    def lan_interface(self):
        links = json.loads(self.output("ip", "-j", "-4", "address", "show", "up"))
        matches = [link["ifname"] for link in links
                   if any(a["local"] == self.args.address and a["scope"] == "global"
                          for a in link.get("addr_info", []))]
        if len(matches) != 1:
            raise ValueError(f"Assign {self.args.address} to one active LAN interface")
        return matches[0]

    def advertise(self):
        self.run(sys.executable, SOURCE / "deploy/configure-hostname.py", "--interface",
                 self.lan_interface(), "--hostname", self.args.hostname.removesuffix(".local"))

    def verify(self):
        self.check_drive()
        self.run("runuser", "-u", "xr18-studio", "--", "test", "-w", DRIVE / "recordings")
        for service in SERVICES:
            self.run("systemctl", "is-active", service)
            self.run("systemctl", "is-enabled", service)
        self.run("nft", "list", "table", "inet", "xr18_local_http")
        context = self.tls_context()
        live_state(self.https, context, release=RELEASE)
        with urlopen(self.https + "/recovery/api/status", context=context, timeout=8) as reply:
            recovery = json.load(reply)
        if recovery.get("services", {}).get("web") != "active":
            raise ValueError("Recovery could not see the running Studio web service")
        ui = BASE / "current/studio/static/ui"
        for path in sorted(file for file in ui.rglob("*") if file.is_file()):
            url = self.https + "/static/ui/" + path.relative_to(ui).as_posix()
            with urlopen(url, context=context, timeout=8) as reply:
                remote = hashlib.sha256(reply.read()).digest()
            if remote != hashlib.sha256(path.read_bytes()).digest():
                raise ValueError(f"Unexpected browser asset served: {path.name}")
        self.run(self.python, "-c", """
import asyncio
import ssl
import sys
import aiohttp

async def check():
    context = ssl.create_default_context(cafile=sys.argv[2])
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as session:
        async with session.ws_connect(sys.argv[1], ssl=context) as websocket:
            frame = await asyncio.wait_for(websocket.receive_json(), timeout=8)
            if not frame.get("engine_online"):
                raise ValueError("Studio did not report an online engine over its WebSocket")

asyncio.run(check())
""", f"wss://{self.args.address}:8443/ws", PKI / "ca.crt")
        alsa = self.output("arecord", "-L", accepted=(0, 1)).splitlines()
        if self.args.device in alsa:
            print(f"ALSA capture device detected: {self.args.device}")
        else:
            print(f"ALSA capture device not detected: {self.args.device}. Run the XR18 hardware checks before recording.")
        print(f"Studio is ready at https://{self.args.hostname}:8443 and {self.https}")
        print(f"Install the public CA on browser devices. Export it with: sudo cat {PKI / 'ca.crt'}")

    def provision(self):
        self.lan_interface()
        stamp = STATE / "progress.json"
        if stamp.exists():
            progress = json.loads(stamp.read_bytes())
            if progress["inputs"] != vars(self.args) or progress["release"] != RELEASE:
                raise ValueError(f"Resume with the original release and arguments recorded in {stamp}")
        else:
            if any(path.exists() for path in (BASE, CONFIG, PKI.parent)):
                raise ValueError("An existing Studio install was found. Use the managed updater for upgrades.")
            progress = {"inputs": vars(self.args), "release": RELEASE, "completed": []}
            atomic_write(stamp, json.dumps(progress).encode())

        for name, action in (
            ("recording drive", self.mount_drive),
            ("Studio and engine", self.install_base),
            ("appliance dependencies", self.install_dependencies),
            ("managed release", self.install_release),
            ("HTTPS", self.enable_https),
            ("loopback HTTP guard", self.enable_http_guard),
            ("Recovery gateway", self.enable_recovery),
            ("LAN hostname", self.advertise),
        ):
            self.phase = name
            if name in progress["completed"]:
                print(f"Already complete: {name}", flush=True)
                continue
            print(f"Installing: {name}", flush=True)
            action()
            progress["completed"].append(name)
            atomic_write(stamp, json.dumps(progress).encode())
        self.phase = "service verification"
        self.verify()


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drive-uuid", required=True, help="UUID of the existing recordings filesystem")
    parser.add_argument("--address", required=True, type=lambda text: str(ipaddress.IPv4Address(text)),
                        help="IPv4 address assigned to the Pi on its recording LAN")
    parser.add_argument("--hostname", default=f"{socket.gethostname().split('.')[0].lower()}.local",
                        help="Local Studio hostname including .local")
    parser.add_argument("--device", default="hw:CARD=XR18,DEV=0", help="XR18 ALSA hardware device")
    parser.add_argument("--mixer-ip", default="", type=lambda text: str(ipaddress.IPv4Address(text)) if text else "")
    args = parser.parse_args()
    if os.geteuid() != 0 or not Path("/run/systemd/system").is_dir():
        parser.error("Run as root on a Debian-based host booted with systemd")
    if not re.fullmatch(r"[A-Za-z0-9-]+", args.drive_uuid):
        parser.error("Invalid recording drive UUID")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.local", args.hostname):
        parser.error("Use a valid .local hostname")
    if not re.fullmatch(r"hw:[A-Za-z0-9_=,-]+", args.device):
        parser.error("Use an ALSA hardware device such as hw:CARD=XR18,DEV=0")
    return args


def main():
    args = parse_args()
    os.environ["DEBIAN_FRONTEND"] = "noninteractive"
    STATE.mkdir(mode=0o700, exist_ok=True)
    if STATE.is_symlink() or STATE.stat().st_uid != 0 or STATE.stat().st_mode & 0o077:
        raise SystemExit(f"{STATE} must be owned by root and private")
    with (STATE / "lock").open("a") as lock, (STATE / "install.log").open("a") as log:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Another Studio install is running") from None
        installer = Install(args, log)
        try:
            installer.provision()
        except (OSError, ValueError, subprocess.CalledProcessError, KeyboardInterrupt) as exc:
            print(f"Installation stopped during {installer.phase}: {exc}", file=sys.stderr)
            print(f"See {STATE / 'install.log'}. Resolve the error and rerun the same command to resume.",
                  file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
