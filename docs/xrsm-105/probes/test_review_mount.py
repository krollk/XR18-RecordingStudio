"""Isolate the Recovery mount-source string check without mounting anything."""
import pytest

from test_recovery import appliance  # noqa: F401  (fixture from the existing suite)


def test_same_configuration_different_systemd_spelling(appliance, monkeypatch):
    config = {"drive": "/mnt/xr18", "drive_uuid": "ABCD"}
    props = {"What": "/dev/disk/by-uuid/ABCD", "Where": "/mnt/xr18",
             "Type": "ntfs3", "Options": "rw,noatime,windows_names"}
    monkeypatch.setattr(appliance, "run", lambda *_: "mnt-xr18.mount")
    monkeypatch.setattr(appliance, "unit_properties", lambda *_: props)
    assert appliance.recording_mount(config)[3] == "ntfs3"
    # On the inspected boot systemd exposed the kernel path. The fixture
    # reproduces the predicate only. No real device is opened or created.
    props["What"] = "/dev/sda1"
    with pytest.raises(ValueError, match="systemd mount does not match"):
        appliance.recording_mount(config)
