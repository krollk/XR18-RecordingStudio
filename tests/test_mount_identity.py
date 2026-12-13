"""XRSM-116. Emulate kernel, udev, systemd and fstab without touching a drive."""
import io
from pathlib import Path
import stat
import subprocess
from types import SimpleNamespace

import pytest

from test_recovery import load


DRIVE = "/mnt/studio"
UUID = "1234ABCDE56789FF"
BY_UUID = "/dev/disk/by-uuid/" + UUID
KERNEL = "/dev/sdb1"
BY_ID = "/dev/disk/by-id/usb-Recording-1-part1"
UNIT = "mnt-studio.mount"


@pytest.fixture
def rig(monkeypatch):
    helper = load(Path("appliance-control.py"))
    env = SimpleNamespace(
        helper=helper, config={"drive": DRIVE, "drive_uuid": UUID, "require_mount": True},
        unit={"What": KERNEL, "Where": DRIVE, "Type": "ntfs3", "Options": "rw,noatime", "SourcePath": "/etc/fstab"},
        fstab={"SOURCE": "UUID=" + UUID, "FSTYPE": "ntfs3", "OPTIONS": "defaults,nofail,noatime", "TARGET": DRIVE},
        live={"SOURCE": KERNEL, "FSTYPE": "ntfs3", "OPTIONS": "rw,noatime", "UUID": UUID, "FSROOT": "/", "TARGET": DRIVE},
        uuids=["OS-PARTITION", UUID], device_uuid=UUID, mounted=True, present=True,
        mounted_dev=2049, node_mode=stat.S_IFBLK, writable=True, failed=None, writes=[],
    )

    def error_if(name):
        if env.failed == name:
            raise OSError("simulated private failure")

    class DevicePath(type(Path())):
        def resolve(self, strict=False):
            if str(self) in (BY_UUID, BY_ID, KERNEL):
                error_if("resolve")
                if not env.present and strict:
                    raise FileNotFoundError
                return DevicePath(KERNEL)
            return self

        def exists(self):
            return str(self) not in (BY_UUID, BY_ID, KERNEL) or env.present

        def stat(self, **kwargs):
            error_if("stat")
            if not self.exists():
                raise FileNotFoundError
            if str(self) == DRIVE:
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_dev=env.mounted_dev if env.mounted else 101)
            if str(self) in (KERNEL, BY_UUID, BY_ID):
                return SimpleNamespace(st_mode=env.node_mode, st_rdev=2049)
            if str(self) == "/dev/sdc1":
                return SimpleNamespace(st_mode=stat.S_IFBLK, st_rdev=2065)
            raise AssertionError("Unexpected stat of " + str(self))

        def is_mount(self):
            assert str(self) == DRIVE
            error_if("mount")
            return env.mounted

        def is_file(self):
            return str(self) in ("/usr/bin/ntfsfix", "/usr/sbin/e2fsck")

    def properties(unit, *names):
        if unit == UNIT:
            error_if("unit")
            return {key: env.unit[key] for key in names if key in env.unit}
        return {"ActiveState": "inactive"}

    def run(*args):
        command = Path(args[0]).name
        if command == "systemd-escape":
            assert args[-1] == DRIVE
            return UNIT
        if command == "findmnt":
            assert DRIVE in args
            fstab = "--fstab" in args
            error_if("fstab" if fstab else "findmnt")
            data = env.fstab if fstab else env.live
            fields = next((a[9:] for a in args if a.startswith("--output=")), None) or args[-1]
            if "-o" in args:
                fields = args[args.index("-o")+1]
            if "--output" in args:
                fields = args[args.index("--output")+1]
            return " ".join(data[key] for key in fields.split(","))
        if command == "lsblk":
            error_if("lsblk")
            assert "UUID" in args
            if any(str(a).startswith("/dev/") for a in args):
                return env.device_uuid
            return "\n".join(env.uuids)
        env.writes.append(args)
        raise AssertionError("Unexpected maintenance command")

    def process(args, **kwargs):
        command = Path(args[0]).name
        if command == "runuser":
            # Actual restricted helper has no effective CAP_SETUID.
            return SimpleNamespace(returncode=1, stderr=b"cannot set user id")
        if command == "systemd-run":
            assert args == ["/usr/bin/systemd-run", "--quiet", "--wait", "--pipe", "--collect",
                            "-p", "User=xr18-studio", "-p", "Group=xr18-studio",
                            "-p", "NoNewPrivileges=yes", "-p", "RuntimeMaxSec=3s",
                            "/usr/bin/test", "-w", DRIVE]
            assert kwargs == {"timeout": 4, "capture_output": True}
            if env.failed == "launcher":
                return SimpleNamespace(returncode=1, stderr=b"simulated private failure")
            if env.failed == "user":
                return SimpleNamespace(returncode=217, stderr=b"")
            if env.failed == "timeout":
                raise subprocess.TimeoutExpired(args, 4)
            return SimpleNamespace(returncode=0 if env.writable else 1, stderr=b"")
        if command == "journalctl":
            return SimpleNamespace(stdout="")
        if command == "systemctl" and args[1] == "is-active":
            return SimpleNamespace(returncode=1)
        if command in ("lsblk", "findmnt"):
            return SimpleNamespace(stdout=run(*args), returncode=0)
        raise AssertionError("Unexpected subprocess")

    monkeypatch.setattr(helper, "Path", DevicePath)
    monkeypatch.setattr(helper, "run", run)
    monkeypatch.setattr(helper, "unit_properties", properties)
    monkeypatch.setattr(helper, "studio_config", lambda: env.config)
    monkeypatch.setattr(helper, "network_status", lambda: {"links": None, "network": []})
    monkeypatch.setattr(helper, "subprocess", SimpleNamespace(
        run=process, SubprocessError=subprocess.SubprocessError, CalledProcessError=subprocess.CalledProcessError,
        TimeoutExpired=subprocess.TimeoutExpired))
    monkeypatch.setattr(helper, "os", SimpleNamespace(open=lambda *a: pytest.fail("Unexpected device open")))
    monkeypatch.setattr(helper.urllib.request, "urlopen", lambda *a, **k: pytest.fail("Unexpected service access"))
    return env


def assert_state(rig, expected):
    status = rig.helper.recovery_status()
    assert status["ok"] and status["drive"]["state"] == expected, status["drive"]
    assert status["drive"]["message"] and "private" not in status["drive"]["message"]
    assert not status["can_retry"] and not status["can_check"] and not rig.writes


@pytest.mark.parametrize("what", [KERNEL, BY_ID, BY_UUID])
@pytest.mark.parametrize("fstype", ["ntfs3", "ext4"])
def test_verified_systemd_and_uuid_aliases_agree_with_the_live_mount(rig, what, fstype):
    rig.unit.update(What=what, Type=fstype)
    rig.fstab["FSTYPE"] = rig.live["FSTYPE"] = fstype
    drive, device, unit, filesystem = rig.helper.recording_mount(rig.config)
    assert (str(drive), str(device), unit, filesystem) == (DRIVE, BY_UUID, UNIT, fstype)
    assert rig.helper.inspect_mount(drive, device, filesystem)[0] == "ready"
    assert_state(rig, "ready")


@pytest.mark.parametrize("field,value", [
    ("Where", "/mnt/other"), ("Type", "ext3"), ("SourcePath", "/etc/other"),
    ("What", "/tmp/sdb1"), ("What", "/dev/../tmp/sdb1"),
])
def test_kernel_alias_requires_the_intended_unit(rig, field, value):
    rig.unit[field] = value
    assert_state(rig, "unsafe-config")


@pytest.mark.parametrize("key,value", [
    ("SOURCE", "UUID=ANOTHER"), ("SOURCE", KERNEL), ("FSTYPE", "ext4"),
    ("OPTIONS", "defaults,force"), ("OPTIONS", "ro,nofail"),
])
def test_a_live_kernel_name_cannot_override_the_persistent_fstab_identity(rig, key, value):
    rig.fstab[key] = value
    assert_state(rig, "unsafe-config")


@pytest.mark.parametrize("layer", ["unit", "live"])
@pytest.mark.parametrize("option", ["force", "remove_hiberfile", "bind", "rbind", "remount", "loop=/dev/loop0"])
def test_unsafe_options_block_even_a_matched_alias(rig, layer, option):
    if layer == "unit":
        rig.unit["Options"] += "," + option
    else:
        rig.live["OPTIONS"] += "," + option
    assert_state(rig, "unsafe-config")


@pytest.mark.parametrize("change,state", [
    ("wrong-unit-device", "wrong-volume"), ("wrong-mount-device", "wrong-volume"),
    ("wrong-filesystem", "wrong-volume"), ("wrong-uuid", "wrong-volume"),
    ("stale-uuid-alias", "wrong-volume"), ("regular-file", "wrong-volume"),
    ("subdirectory", "unsafe-config"), ("duplicate", "ambiguous"),
    ("read-only", "read-only"), ("not-writable", "read-only"),
])
def test_mounted_disk_failures_are_distinguishable_and_block_actions(rig, change, state):
    if change == "wrong-unit-device": rig.unit["What"] = "/dev/sdc1"
    if change == "wrong-mount-device": rig.mounted_dev = 2065
    if change == "wrong-filesystem": rig.live["FSTYPE"] = "ext4"
    if change == "wrong-uuid": rig.live["UUID"] = "ABCDE"
    if change == "stale-uuid-alias": rig.device_uuid = "ABCDE"
    if change == "regular-file": rig.node_mode = stat.S_IFREG
    if change == "subdirectory": rig.live["FSROOT"] = "/subdirectory"
    if change == "duplicate": rig.uuids.append(UUID.lower())
    if change == "read-only": rig.live["OPTIONS"] = "ro,noatime"
    if change == "not-writable": rig.writable = False
    assert_state(rig, state)
    with pytest.raises(ValueError):
        rig.helper.eject_drive(rig.config)
    assert not rig.writes


@pytest.mark.parametrize("failed", [
    "unit", "fstab", "resolve", "stat", "mount", "lsblk", "findmnt", "launcher", "user", "timeout",
])
def test_inspection_failure_never_offers_maintenance_or_leaks_diagnostics(rig, failed):
    rig.failed = failed
    assert_state(rig, "unverified")


@pytest.mark.parametrize("change,state", [
    ("absent", "missing"), ("duplicate", "ambiguous"),
    ("wrong-device", "wrong-volume"), ("unsafe", "unsafe-config")
])
def test_direct_unmounted_maintenance_cannot_bypass_identity_checks(rig, change, state):
    rig.mounted = False
    if change == "absent":
        rig.present = False
        rig.uuids = ["OS-PARTITION"]
        rig.unit["What"] = BY_UUID
    if change == "duplicate": rig.uuids.append(UUID)
    if change == "wrong-device": rig.unit["What"] = "/dev/sdc1"
    if change == "unsafe": rig.unit["Options"] = "force,rw"
    assert_state(rig, state)
    for operation in (rig.helper.check_drive, rig.helper.retry_drive):
        with pytest.raises(ValueError):
            operation()
    assert not rig.writes


def test_retry_rechecks_the_disk_after_waiting_for_studio(rig, monkeypatch):
    rig.unit["What"] = BY_UUID
    rig.mounted = False

    def idle(*args, **kwargs):
        rig.uuids.append(UUID)
        return io.StringIO('{"state":"idle"}')

    monkeypatch.setattr(rig.helper.urllib.request, "urlopen", idle)
    with pytest.raises(ValueError, match="Multiple drives"):
        rig.helper.retry_drive()
    assert not rig.writes


def test_check_rechecks_the_disk_after_opening_the_descriptor(rig, monkeypatch):
    rig.unit["What"] = BY_UUID
    rig.mounted = False
    closed = []

    def open_device(*args):
        rig.uuids.append(UUID)
        return 17

    monkeypatch.setattr(rig.helper, "os", SimpleNamespace(
        O_RDONLY=0, O_EXCL=1, O_NOFOLLOW=2, open=open_device,
        fstat=lambda fd: SimpleNamespace(st_mode=stat.S_IFBLK, st_rdev=2049),
        close=closed.append))
    with pytest.raises(ValueError, match="Multiple drives"):
        rig.helper.check_drive()
    assert closed == [17] and not rig.writes


def test_verified_unmounted_disk_keeps_independent_recovery_actions(rig):
    rig.mounted = False
    rig.unit["What"] = BY_UUID
    status = rig.helper.recovery_status()
    assert status["drive"]["state"] == "unmounted"
    assert status["can_retry"] and status["can_check"] and not rig.writes
