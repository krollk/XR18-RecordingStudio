"""XRSM-119. Generate share files only in a sandbox. Never run a host service."""
import asyncio
import configparser
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from studio.service import Studio
from test_recovery import load
from test_service import PAYLOAD


UUID = "12345678ABCD"


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    installer = load(Path("share-drive.py"))
    drive = tmp_path / "mount"
    (drive / "recordings").mkdir(parents=True)
    root = tmp_path / "system"
    config = root / "etc/samba/smb.conf"
    config.parent.mkdir(parents=True)
    config.write_text("[global]\n    server role = standalone server\n")
    (root / "etc/systemd/system").mkdir(parents=True)
    env = SimpleNamespace(
        drive=drive, config=config, root=root, installer=installer, commands=[], enabled=True, actual=UUID,
        links=[{"ifname":"eth0", "flags":["UP","LOWER_UP"], "operstate":"UP",
                "addr_info":[{"family":"inet","scope":"global","local":"192.168.4.7","prefixlen":24}]}],
        invalid=False, restart_failure=False,
    )

    def path(*args):
        value = Path(*args)
        if value.is_relative_to("/etc") or value.is_relative_to("/usr/local") or value.is_relative_to("/var"):
            return root / value.relative_to("/")
        return value

    def process(args, **kwargs):
        env.commands.append(tuple(args))
        name = Path(args[0]).name
        output = ""
        if name == "findmnt":
            assert "--mountpoint" in args and str(drive) in args
            output = env.actual
        elif name == "ip":
            output = json.dumps(env.links)
        elif name == "systemd-escape":
            output = "mock-drive.mount"
        elif name == "systemctl":
            if env.restart_failure and args[1] == "restart":
                raise subprocess.CalledProcessError(1, args)
            if args[1] == "is-enabled":
                output = "enabled" if env.enabled else "disabled"
        elif name == "testparm":
            if env.invalid:
                raise subprocess.CalledProcessError(1, args)
        elif name not in ("runuser", "id", "apt-get"):
            pytest.fail(f"Unexpected simulated command {args}")
        return SimpleNamespace(stdout=output, stderr="", returncode=0)

    def install(*options):
        monkeypatch.setattr(sys, "argv", ["share-drive.py", UUID, "--drive", str(drive), *options])
        installer.main()
        parsed = configparser.ConfigParser(interpolation=None, strict=False)
        parsed.read(config)
        return parsed

    monkeypatch.setattr(installer, "Path", path)
    monkeypatch.setattr(installer, "shutil", SimpleNamespace(which=lambda name: "/usr/bin/" + name))
    monkeypatch.setattr(installer.os, "geteuid", lambda: 0)
    monkeypatch.setattr(installer, "subprocess", SimpleNamespace(
        run=process, DEVNULL=subprocess.DEVNULL, CalledProcessError=subprocess.CalledProcessError))
    env.install = install
    return env


def test_guest_cannot_mutate_recordings_or_session_directories(sandbox):
    sentinel = sandbox.drive / "recordings" / "current.wav"
    sentinel.write_bytes(b"recording")
    conf = sandbox.install()
    share = conf["XR18-Drive"]
    assert share["path"] == str(sandbox.drive)
    assert share.getboolean("read only")
    assert not share.get("write list") and not share.get("admin users")
    assert not share.getboolean("follow symlinks") and not share.getboolean("wide links")
    assert share["hosts allow"].split() == ["127.0.0.1", "192.168.4.0/24"]
    assert share["hosts deny"] == "ALL" and share.getboolean("root preexec close")
    assert Path(share["root preexec"]).name == "xr18-share-check"
    assert conf.sections() == ["global", "XR18-Drive"]
    assert not any(share.getboolean(option, fallback=False) for option in ("writeable", "writable"))
    unit = (sandbox.root / "etc/systemd/system/smbd.service.d/xr18-drive.conf").read_text()
    assert f"ReadOnlyPaths={sandbox.drive}\n" in unit
    assert "ReadWritePaths" not in unit
    assert sentinel.read_bytes() == b"recording"


def test_replacing_an_existing_writable_share_keeps_the_disabled_preference(sandbox):
    sandbox.enabled = False
    sandbox.config.write_text("# BEGIN XR18 STUDIO SHARE\n[XR18-Drive]\n    read only = no\n"
                              "    hosts allow = 127.0.0.1 192.168.4.0/24\n# END XR18 STUDIO SHARE\n")
    share = sandbox.install()["XR18-Drive"]
    assert share.getboolean("read only")
    assert ("systemctl", "disable", "--now", "smbd") in sandbox.commands
    assert not any(c[:2] == ("systemctl", "restart") for c in sandbox.commands)


def test_unmanaged_share_is_never_overwritten(sandbox):
    sandbox.config.write_text("[xr18-drive]\npath = /existing\n")
    original = sandbox.config.read_bytes()
    with pytest.raises(SystemExit, match="(?i)unmanaged"):
        sandbox.install()
    assert sandbox.config.read_bytes() == original


def test_inherited_write_overrides_are_reset_for_every_guest(sandbox):
    sandbox.config.write_text("[global]\nwrite list = xr18-studio\nadmin users = xr18-studio\n")
    share = sandbox.install()["XR18-Drive"]
    assert share.getboolean("read only") and share.getboolean("guest only")
    assert share["write list"] == share["admin users"] == ""
    assert "read only = no" not in sandbox.config.read_text().lower()


def test_activation_failure_rolls_back_share_files(sandbox):
    sandbox.restart_failure = True
    original = sandbox.config.read_bytes()
    check = sandbox.root / "usr/local/libexec/xr18-share-check"
    check.parent.mkdir(parents=True)
    check.write_bytes(b"old guard")
    with pytest.raises(subprocess.CalledProcessError):
        sandbox.install()
    assert check.read_bytes() == b"old guard"
    assert sandbox.config.read_bytes() == original
    assert not (sandbox.root / "etc/systemd/system/smbd.service.d/xr18-drive.conf").exists()


def test_unexpected_volume_is_refused_before_installation(sandbox):
    before = sandbox.config.read_bytes()
    sandbox.actual = "DIFFERENT"
    with pytest.raises(SystemExit):
        sandbox.install()
    assert sandbox.config.read_bytes() == before and not any(c[0] in ("apt-get","systemctl") for c in sandbox.commands)


def test_failed_samba_validation_preserves_the_old_configuration(sandbox):
    before = sandbox.config.read_bytes()
    sandbox.invalid = True
    with pytest.raises(subprocess.CalledProcessError):
        sandbox.install()
    assert sandbox.config.read_bytes() == before
    assert not any(c[0] == "systemctl" and c[1] != "is-enabled" for c in sandbox.commands)


async def test_delayed_share_controller_cannot_hold_up_capture_stop(config, fake_engine, monkeypatch):
    studio = Studio(config, fake_engine)
    await studio.command("arm", PAYLOAD)
    await studio.command("start", {})
    waiting, release = asyncio.Event(), asyncio.Event()

    async def delayed(_enabled):
        waiting.set()
        await release.wait()

    monkeypatch.setattr(studio.sharing, "set_enabled", delayed)
    change = asyncio.create_task(studio.command("sharing", {"enabled":False}))
    await asyncio.wait_for(waiting.wait(), 2)
    stop = asyncio.create_task(studio.command("stop", {}))
    try:
        done, _ = await asyncio.wait({stop}, timeout=1)
        assert stop in done, "Stop was blocked by the sharing helper"
        assert stop.result()["state"] == "idle" and not change.done()
        assert studio.storage.manifest("Band", "take-0001")["status"] == "complete"
    finally:
        release.set()
        await asyncio.gather(change, stop)
