"""XRSM-120. Exercise startup/configuration without changing a real service."""
import asyncio
import configparser
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from studio.sharing import Sharing
from test_recovery import load
from test_share_protection import UUID, sandbox


def test_direct_smb_uses_the_vendor_unit_and_preserves_the_mount_guard(sandbox):
    conf = sandbox.install()
    global_options = conf["global"]
    assert global_options.getboolean("disable netbios")
    assert global_options["smb ports"] == "445"
    assert global_options.getboolean("multicast dns register")
    assert not global_options.getboolean("bind interfaces only")
    actions = [a for a in sandbox.commands if a[0] == "systemctl"]
    assert ("systemctl", "disable", "--now", "nmbd.service") in actions
    assert not any("wait-online" in str(c) or "network-online.target" in c for c in actions)
    assert not any(c[1] in ("mask", "unmask") for c in actions)
    service = sandbox.root / "etc/systemd/system/xr18-share-control.service"
    assert "RestrictAddressFamilies=AF_UNIX AF_NETLINK" in service.read_text()
    system = sandbox.root / "etc/systemd/system"
    assert not (system / "smbd.service").exists()
    assert not (system / "nmbd.service").exists()
    units = configparser.ConfigParser(interpolation=None)
    units.read(system / "smbd.service.d/xr18-drive.conf")
    assert units["Unit"]["RequiresMountsFor"] == str(sandbox.drive)
    assert units["Unit"]["BindsTo"] == units["Unit"]["After"] == "mock-drive.mount"
    check = Path(conf["XR18-Drive"]["root preexec"]).read_text()
    assert "findmnt" in check and "--mountpoint" in check and UUID in check


def test_explicit_legacy_discovery_option_preserves_direct_smb(sandbox):
    conf = sandbox.install("--legacy-netbios")
    assert not conf["global"].getboolean("disable netbios")
    assert conf["global"]["smb ports"] == "445" and conf["XR18-Drive"].getboolean("read only")
    assert ("systemctl","enable","--now","nmbd.service") in sandbox.commands


def test_managed_refresh_keeps_the_known_acl_when_the_link_is_late(sandbox):
    original = sandbox.install()["XR18-Drive"]["hosts allow"]
    sandbox.links.clear()
    sandbox.commands.clear()
    refreshed = sandbox.install("--direct-only")
    assert refreshed["XR18-Drive"]["hosts allow"] == original
    assert not any(c[0] == "apt-get" for c in sandbox.commands)


def test_first_install_never_trusts_a_stale_address_without_carrier(sandbox):
    sandbox.links[0].update(flags=["UP", "NO-CARRIER"], operstate="DOWN")
    before = sandbox.config.read_bytes()
    with pytest.raises(SystemExit):
        sandbox.install()
    assert sandbox.config.read_bytes() == before


@pytest.fixture
def helper(monkeypatch, sandbox):
    module = load(Path("share-control.py"))
    state = SimpleNamespace(module=module, avahi="active", queries=[], enabled=True)

    def run(args, **kwargs):
        # Service start/stop has an 8-second budget. Four read-only
        # probes get at most a second each inside the 15-second client deadline.
        change = args[0] == "systemctl" and args[1] in ("enable", "disable")
        assert 0 < kwargs["timeout"] <= (8 if change else 1)
        state.queries.append(args)
        if args[0] == "systemctl":
            if args[1] in ("enable", "disable"):
                assert args[2:] == ["--now", "smbd.service"]
                state.enabled = args[1] == "enable"
                return SimpleNamespace(stdout="", stderr="", returncode=0)
            assert args[1] in ("is-enabled", "is-active")
            if args[-1] == "smbd.service":
                value = ("enabled" if state.enabled else "disabled") if args[1] == "is-enabled" else ("active" if state.enabled else "inactive")
            elif args[-1] == "avahi-daemon.service":
                value = state.avahi
            else:
                pytest.fail("Direct access must not depend on a legacy discovery probe")
        elif Path(args[0]).name == "ip":
            assert "-j" in args
            if sandbox.links is None:
                raise OSError("Test inspection failure")
            value = json.dumps(sandbox.links)
        else:
            pytest.fail(f"Unexpected share query {args}")
        return SimpleNamespace(stdout=value, stderr="", returncode=0)

    monkeypatch.setattr(module, "Path", sandbox.installer.Path, raising=False)
    monkeypatch.setattr(module.subprocess, "run", run)
    return state


def test_direct_service_reports_early_and_late_lan_readiness_without_a_restart(sandbox, helper):
    sandbox.install("--direct-only")
    first = helper.module.status()
    assert first["active"] and first["network"] == "ready" and first["addresses"] == ["192.168.4.7"]
    assert first["read_only"] and not first["legacy_discovery"]
    assert first["avahi"] == "active"
    link = sandbox.links[0]
    link.update(flags=["UP", "NO-CARRIER"], operstate="DOWN")
    waiting = helper.module.status()
    assert waiting["active"] and waiting["network"] == "waiting" and not waiting["addresses"]
    link.update(flags=["UP", "LOWER_UP"], operstate="UP")
    link["addr_info"][0]["local"] = "192.168.4.19"
    helper.avahi = "inactive"
    back = helper.module.status()
    assert back["active"] and back["network"] == "ready" and back["addresses"] == ["192.168.4.19"]
    assert back["avahi"] == "inactive"


def test_policy_allows_direct_start_with_no_carrier_or_name_service(sandbox, helper):
    sandbox.install()
    helper.avahi = "inactive"
    sandbox.links.clear()
    helper.enabled = False
    state = helper.module.handle({"op":"set", "enabled":True})
    assert state["ok"] and state["active"] and state["enabled"] and state["read_only"]
    assert state["network"] == "waiting" and not state["addresses"]
    assert state["avahi"] == "inactive"


def test_unapproved_or_unknown_network_is_never_advertised(sandbox, helper):
    sandbox.install("--direct-only")
    sandbox.links[0]["addr_info"][0]["local"] = "10.20.30.14"
    state = helper.module.status()
    assert state["network"] == "different-subnet" and state["addresses"] == []
    sandbox.links = None
    state = helper.module.status()
    assert state["network"] == "unknown" and state["addresses"] == []


@pytest.mark.parametrize("subnet", ["0.0.0.0/0", "127.0.0.0/8", "8.8.8.0/24", "ALL"])
def test_invalid_existing_guest_acl_is_never_broadened(sandbox, subnet):
    sandbox.config.write_text("# BEGIN XR18 STUDIO SHARE\n[XR18-Drive]\n"
                              f"    hosts allow = 127.0.0.1 {subnet}\n# END XR18 STUDIO SHARE\n")
    before = sandbox.config.read_bytes()
    with pytest.raises(SystemExit):
        sandbox.install()
    assert sandbox.config.read_bytes() == before
    assert all(args[0] in ("findmnt", "id", "runuser") for args in sandbox.commands)


def test_missing_managed_policy_never_claims_a_protected_share(helper):
    state = helper.module.status()
    assert state["active"] and state["read_only"] is None
    assert state["network"] == "unknown" and state["addresses"] == []


@pytest.mark.parametrize("target", ["config", "guard", "unit", "missing"])
def test_unknown_policy_cannot_be_enabled_but_can_be_switched_off(sandbox, helper, target):
    sandbox.install()
    if target == "missing":
        (sandbox.root / "etc/samba/xr18-share.json").unlink()
    if target == "config":
        sandbox.config.write_text(sandbox.config.read_text().replace("read only = yes", "read only = no"))
    if target == "guard":
        (sandbox.root / "usr/local/libexec/xr18-share-check").write_text("changed")
    if target == "unit":
        (sandbox.root / "etc/systemd/system/smbd.service.d/xr18-drive.conf").write_text("[Unit]\n")
    off = helper.module.handle({"op":"set", "enabled":False})
    assert off["ok"] and not off["active"]
    refused = helper.module.handle({"op":"set", "enabled":True})
    assert not refused["ok"] and not refused["active"] and refused["read_only"] is not True
    assert not any(args[1] == "enable" for args in helper.queries)


def test_same_network_required_when_reapplying_on_a_different_lan(sandbox, helper):
    first = sandbox.install()
    sandbox.links[0]["addr_info"][0]["local"] = "10.20.30.14"
    updated = sandbox.install()
    assert updated["XR18-Drive"]["hosts allow"] == first["XR18-Drive"]["hosts allow"]
    assert helper.module.status()["network"] == "different-subnet"


async def test_studio_forwards_the_observed_share_status_without_guessing(monkeypatch):
    observations = {"read_only":True, "legacy_discovery":False,
                    "avahi":"inactive", "network":"ready", "addresses":["192.168.4.11"]}
    reply = {"ok":True, "enabled":True, "active":True, **observations}

    async def noop():
        pass

    async def connect(*args, **kwargs):
        reader = asyncio.StreamReader()
        reader.feed_data(json.dumps(reply).encode() + b"\n")
        reader.feed_eof()
        return reader, SimpleNamespace(write=lambda _: None, drain=noop, close=lambda:None, wait_closed=noop)

    monkeypatch.setattr(asyncio, "open_unix_connection", connect)
    client = Sharing("simulated")
    await client.refresh()
    assert {key: client.state[key] for key in observations} == observations
    reply.clear()
    reply.update(ok=True, enabled=True, active=True)
    await client.refresh()
    assert client.state["read_only"] is None and client.state["network"] == "unknown"
    assert client.state["addresses"] == []
