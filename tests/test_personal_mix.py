import copy
import json
import ssl
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
from pathlib import Path

import pytest
from aiohttp import TCPConnector
from aiohttp.test_utils import TestClient, TestServer
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from studio.edits import EditConflict
from studio.output_eq import TYPES, output_eq_values
from studio.personal_mix import PersonalMixes, validate_mix
from studio.room import level_paths, master_path
from studio.room_math import wire
from studio.storage import StudioError
from studio.web import STUDIO, certificate_pairing_origins, create_app, pairing_origin
from test_room_control import room  # Shared loopback OSC simulator fixture.


def mix_value():
    return json.loads((Path(__file__).parent / "fixtures/personal-mix-v1.json").read_text())


async def member(manager):
    profile = await manager.manage({"action": "create", "name": "Kelvin"})
    code = await manager.manage({"action": "pair-code", "profile": profile["id"]})
    paired = await manager.pair({"code": code["code"], "device": "Test phone"}, "local")
    return profile, paired


async def saved(manager, value=None):
    profile, paired = await member(manager)
    profile = await manager.member(profile["id"], {"action": "save", "revision": profile["revision"], "id": "test-mix", "name": "Rehearsal", "mix": mix_value() if value is None else value})
    return profile, paired


def eq_mix(source_bus=2):
    frequencies = [0., .125, .25, .5, .75, 1.]
    return {**mix_value(), "outputEq": {
        "sourceBus": source_bus, "enabled": True, "mode": "TEQ",
        "bands": [{"type": kind, "f": frequency, "g": .625, "q": .5}
                  for kind, frequency in zip(TYPES, frequencies)],
        "graphic": [.5, .5, .625, *([.5] * 27), .3125],
    }}


def install_eq(peer, *buses):
    current = {**eq_mix()["outputEq"], "enabled": False, "mode": "PEQ",
               "bands": [{"type": "PEQ", "f": .5, "g": .5, "q": .5}] * 6, "graphic": [.5] * 31}
    for bus in buses:
        values = output_eq_values(bus, current)
        peer.writable_eq.update(values)
        peer.values.update({path: [val] for path, val in values.items()})


def test_versioned_fixture_and_layers():
    value = mix_value()
    result = validate_mix(value)
    assert result == value
    assert result["levels"][:5] == [-15, -19, -39, -90, -90]
    assert result["controls"]["groupRestoreGains"] == {"off": -4}
    rows = (Path(__file__).parent / "fixtures/personal-mix-v1.tsv").read_text().splitlines()[1:]
    for row in rows:
        index, base, gain, selected, balance, expected, encoded = row.split("\t")
        i = int(index)
        assert result["controls"]["baseLevels"][i] == float(base)
        assert result["levels"][i] == float(expected)
        assert wire(float(expected), True) == pytest.approx(float(encoded), abs=1e-7)


def test_empty_mobile_groups_are_preserved_without_changing_sends():
    value = mix_value()
    value["groups"].append({"id": "empty", "name": "Unassigned", "members": [], "icon": "auto"})
    assert validate_mix(value)["groups"][-1] == value["groups"][-1]
    assert validate_mix(value)["levels"] == value["levels"]
    value["source"]["name"] = "Test console "
    assert validate_mix(value)["source"]["name"] == "Test console "


@pytest.mark.parametrize("change", [
    lambda v: v.update(version=2),
    lambda v: v["source"].update(model="X32"),
    lambda v: v["controls"]["baseLevels"].__setitem__(0, float("nan")),
    lambda v: v["controls"].update(balance=2),
    lambda v: v["controls"]["groupRestoreGains"].update(off=-60),
    lambda v: v["groups"][0].update(members=[0, 17]),
    lambda v: v["groups"][1].update(members=[0]),
    lambda v: v.update(meGroups=["missing"]),
    lambda v: v["levels"].__setitem__(0, 10),
    lambda v: v["inputIcons"].update({"17": "vocals"}),
    lambda v: v["inputIcons"].update({"0": "strings"}),
])
def test_invalid_mix_rejected(change):
    value = mix_value(); change(value)
    with pytest.raises(StudioError): validate_mix(value)


@pytest.mark.parametrize("change", [
    lambda eq: eq.update(sourceBus=0),
    lambda eq: eq.update(enabled=1),
    lambda eq: eq.update(mode="Unknown"),
    lambda eq: eq["bands"].pop(),
    lambda eq: eq["bands"][0].update(type="Unknown"),
    lambda eq: eq["bands"][0].update(f=float("nan")),
    lambda eq: eq["bands"][0].update(q=10**500),
    lambda eq: eq["graphic"].__setitem__(0, 1.1),
    lambda eq: eq["graphic"].pop(),
])
def test_invalid_output_eq_is_rejected(change):
    value = eq_mix()
    change(value["outputEq"])
    with pytest.raises(StudioError):
        validate_mix(value)


async def test_pair_single_use_expiry_rate_limit_restart_and_revocation(room):
    r, peer = room; manager = r.studio.personal_mixes
    profile, paired = await member(manager)
    assert manager.authenticate(paired["token"]) == profile["id"]
    credentials = json.loads(manager.credentials_path.read_text())
    assert paired["token"] not in manager.credentials_path.read_text()
    assert len(credentials["tokens"]) == 1
    restarted = PersonalMixes(r.studio)
    assert restarted.authenticate(paired["token"]) == profile["id"]
    code = await manager.manage({"action": "pair-code", "profile": profile["id"]})
    manager.codes[code["code"]] = (profile["id"], time.monotonic() - 1)
    with pytest.raises(StudioError, match="expired"): await manager.pair({"code": code["code"]}, "expiry")
    code = await manager.manage({"action": "pair-code", "profile": profile["id"]})
    await manager.pair({"code": code["code"]}, "second")
    with pytest.raises(StudioError): await manager.pair({"code": code["code"]}, "second")
    for _ in range(5):
        with pytest.raises(StudioError): await manager.pair({"code": "bad"}, "brute")
    with pytest.raises(StudioError) as error: await manager.pair({"code": "bad"}, "brute")
    assert error.value.status == 429
    await manager.manage({"action": "revoke", "profile": profile["id"]})
    with pytest.raises(StudioError): restarted.authenticate(paired["token"])
    assert not peer.writes


async def test_round_trip_revision_and_backup_excludes_credentials(room):
    r, peer = room; manager = r.studio.personal_mixes
    profile, paired = await saved(manager)
    restarted = PersonalMixes(r.studio)
    retrieved = await restarted.member(restarted.authenticate(paired["token"]), {})
    assert retrieved["mixes"][0]["mix"] == validate_mix(mix_value())
    with pytest.raises(EditConflict): await manager.member(profile["id"], {"action": "delete", "id": "test-mix", "revision": "stale"})
    files, _ = r.studio.backups.inventory()
    assert f".personal-mixes/{profile['id']}.json" in files
    assert f".personal-mixes/.{profile['id']}.history.json" in files
    assert all("credentials" not in name for name in files)
    assert not peer.writes


def recall_args(profile, action="preview", **extra):
    return {"action": action, "profile": profile["id"], "revision": profile["revision"], "id": "test-mix", "destination": "2", "owner": "personal-phone-one", **extra}


async def test_output_eq_save_survives_restart_and_legacy_upload(room):
    r, peer = room
    value = eq_mix()
    profile, paired = await saved(r.studio.personal_mixes, value)
    manager = PersonalMixes(r.studio)
    assert manager.capabilities()["output_eq"] == 1
    key = manager.authenticate(paired["token"])
    retrieved = await manager.member(key, {})
    assert retrieved["mixes"][0]["mix"] == value
    uploaded = await manager.member(key, {"action": "save", "revision": profile["revision"],
                                          "id": "test-mix", "name": "New name", "mix": mix_value()})
    assert uploaded["mixes"][0]["mix"]["outputEq"] == value["outputEq"]
    assert uploaded["mixes"][0]["name"] == "New name"
    assert not peer.writes


@pytest.mark.parametrize(("source_bus", "apply_eq", "mode", "mode_index", "enabled"), [
    (2, True, "PEQ", 0, True), (1, False, "TEQ", 2, True),
    (1, True, "GEQ", 1, False), (2, None, "TEQ", 2, True), (2, True, "TEQ", 2, True),
])
async def test_recall_output_eq_only_when_requested_and_only_to_destination(room, source_bus, apply_eq, mode, mode_index, enabled):
    r, peer = room
    manager = r.studio.personal_mixes
    install_eq(peer, 1, 2)
    value = eq_mix(source_bus)
    value["outputEq"].update(mode=mode, enabled=enabled)
    profile, _ = await saved(manager, value)
    before = copy.deepcopy(peer.values)
    preview = await manager.manage(recall_args(profile))
    assert preview["output_eq"] == {"sourceBus": source_bus, "enabled": enabled, "mode": mode, "available": True}
    assert not peer.writes
    option = {} if apply_eq is None else {"apply_eq": apply_eq}
    result = await manager.manage(recall_args(profile, "apply", token=preview["token"], **option))
    assert result.get("eq_applied", False) is bool(apply_eq)
    assert ("eq_applied" in result) is (apply_eq is not None)
    selected_eq = output_eq_values(2, value["outputEq"])
    selected_levels = level_paths("2")
    assert all(path in selected_levels or (apply_eq and path in selected_eq) for path, _ in peer.writes)
    for path, original in before.items():
        if path in selected_eq and apply_eq:
            assert peer.values[path] == pytest.approx([selected_eq[path]])
        elif path not in selected_levels:
            assert peer.values[path] == original
    assert peer.values["/bus/2/eq/6/type"] == ([5] if apply_eq else [2])
    assert peer.values["/bus/2/geq/31.5"] == ([.625] if apply_eq else [.5])
    assert peer.values["/bus/2/eq/mode"] == ([mode_index] if apply_eq else [0])
    assert peer.values["/bus/2/eq/on"] == [int(bool(apply_eq) and enabled)]


async def test_levels_recall_remains_available_if_output_eq_cannot_be_read(room):
    r, peer = room
    manager = r.studio.personal_mixes
    install_eq(peer, 2)
    profile, _ = await saved(manager, eq_mix())
    peer.missing = "/bus/2/eq/on"
    preview = await manager.manage(recall_args(profile))
    assert not preview["output_eq"]["available"]
    assert not peer.writes
    result = await manager.manage(recall_args(profile, "apply", token=preview["token"], apply_eq=False))
    assert result["applied"] and not result["eq_applied"]
    assert all(path in level_paths("2") for path, _ in peer.writes)


async def test_eq_recall_detects_external_edits_and_rejected_writes(room):
    r, peer = room
    manager = r.studio.personal_mixes
    install_eq(peer, 2)
    profile, _ = await saved(manager, eq_mix())
    preview = await manager.manage(recall_args(profile))
    path = "/bus/2/eq/6/g"
    peer.values[path] = [.25]
    with pytest.raises(EditConflict):
        await manager.manage(recall_args(profile, "apply", token=preview["token"], apply_eq=True))
    assert not peer.writes

    preview = await manager.manage(recall_args(profile))
    peer.reject = path
    with pytest.raises(StudioError, match="matched 56 of 57 saved parameters"):
        await manager.manage(recall_args(profile, "apply", token=preview["token"], apply_eq=True))
    assert peer.values[path] == [.25]
    assert not r.client.pending
    writes = list(peer.writes)
    peer.reject = None
    await r.command({"destination": "2", "refresh": True})
    assert peer.writes == writes


async def test_eq_recall_verifies_mixer_identity_before_writing(room):
    r, peer = room
    manager = r.studio.personal_mixes
    install_eq(peer, 2)
    r.last_identity = time.monotonic()
    profile, _ = await saved(manager, eq_mix())
    preview = await manager.manage(recall_args(profile))
    peer.values["/xinfo"][1] = "Different XR18 at the same address"
    with pytest.raises(StudioError, match="connected mixer changed"):
        await manager.manage(recall_args(profile, "apply", token=preview["token"], apply_eq=True))
    assert not peer.writes


async def test_recall_only_selected_sends_preserves_master_and_full_setup(room):
    r, peer = room; manager = r.studio.personal_mixes
    profile, _ = await saved(manager)
    before = copy.deepcopy(peer.values)
    p = await manager.manage(recall_args(profile))
    assert not peer.writes and p["label"] == "Monitor 2"
    result = await manager.manage(recall_args(profile, "apply", token=p["token"]))
    assert result["applied"]
    for i, path in enumerate(level_paths("2")):
        assert peer.values[path][0] == pytest.approx(wire(mix_value()["levels"][i], True), abs=1e-6)
    assert set(path for path, _ in peer.writes) <= set(level_paths("2"))
    for path, value in before.items():
        if path not in level_paths("2"): assert peer.values[path] == value
    assert peer.values[master_path("2")] == before[master_path("2")]
    assert r.view("2")["value"]["groups"] == []
    assert manager.view(profile["id"])["mixes"][0]["mix"] == validate_mix(mix_value())
    with pytest.raises(EditConflict): await manager.manage(recall_args(profile, "apply", token=p["token"]))


async def test_stale_names_levels_and_profile_invalidate_previews(room):
    r, peer = room; manager = r.studio.personal_mixes
    profile, _ = await saved(manager)
    p = await manager.manage(recall_args(profile))
    peer.values[level_paths("2")[0]] = [.75]
    with pytest.raises(EditConflict): await manager.manage(recall_args(profile, "apply", token=p["token"]))
    assert not peer.writes
    p = await manager.manage(recall_args(profile))
    peer.values["/ch/01/config/name"] = ["Changed"]
    with pytest.raises(EditConflict): await manager.manage(recall_args(profile, "apply", token=p["token"]))
    p = await manager.manage(recall_args(profile))
    await manager.manage({"action": "rename", "profile": profile["id"], "revision": profile["revision"], "id": "test-mix", "name": "New"})
    with pytest.raises(EditConflict): await manager.manage(recall_args(profile, "apply", token=p["token"]))
    assert not peer.writes


async def test_recall_guards_partial_failure_and_never_replays(room):
    r, peer = room; manager = r.studio.personal_mixes
    profile, _ = await saved(manager)
    peer.values["/config/buslink/1-2"] = [1]
    with pytest.raises(StudioError, match="stereo"): await manager.manage(recall_args(profile))
    peer.values["/config/buslink/1-2"] = [0]
    await r.command({"destination": "2", "refresh": True})
    r.leases.items["2"] = ("other-phone", time.monotonic() + 2)
    with pytest.raises(StudioError, match="adjusting"): await manager.manage(recall_args(profile))
    r.leases.clear()
    p = await manager.manage(recall_args(profile))
    peer.reject = level_paths("2")[0]
    with pytest.raises(StudioError, match="confirm"): await manager.manage(recall_args(profile, "apply", token=p["token"]))
    assert not r.view("2")["ready"] and not r.client.pending
    writes = len(peer.writes)
    peer.reject = None
    await r.command({"destination": "2", "refresh": True})
    assert len(peer.writes) == writes


async def test_http_member_isolation_origin_and_capabilities(config, fake_engine):
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        manager = client.server.app[STUDIO].personal_mixes
        profile, paired = await saved(manager)
        other = await manager.manage({"action": "create", "name": "Other"})
        headers = {"X-Studio-Client": "1", "Authorization": "Bearer " + paired["token"]}
        response = await client.get("/api/personal-mix/v1/capabilities")
        capabilities = await response.json()
        assert capabilities["version"] == 1
        response = await client.post("/api/personal-mix/v1/manage", json={"action": "pair-code", "profile": other["id"]},
                                     headers={"X-Studio-Client": "1"})
        invite = await response.json()
        assert invite["origins"] == [] and invite["studio_id"] == capabilities["studio_id"]
        response = await client.post("/api/personal-mix/v1/member", json={"profile": other["id"]}, headers=headers)
        assert (await response.json())["id"] == profile["id"]
        response = await client.post("/api/personal-mix/v1/manage", json={"action": "create", "name": "Forbidden"}, headers=headers)
        assert response.status == 403
        response = await client.post("/api/stop", json={}, headers=headers)
        assert response.status == 403
        response = await client.post("/api/personal-mix/v1/member", json={}, headers={**headers, "Origin": "https://untrusted.example"})
        assert response.status == 403
        await manager.manage({"action": "revoke", "profile": profile["id"]})
        response = await client.post("/api/personal-mix/v1/member", json={}, headers=headers)
        assert response.status == 401


async def test_https_pairing_invite_uses_current_origin_and_certificate_addresses(config, fake_engine, tmp_path, monkeypatch):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "studio.local")])
    now = datetime.now(timezone.utc)
    certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                   .public_key(key.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(days=1))
                   .add_extension(x509.SubjectAlternativeName([
                       x509.DNSName("studio.local"), x509.DNSName("*.other.local"),
                       *(x509.IPAddress(ip_address(ip)) for ip in ("127.0.0.1", "192.168.1.63", "192.168.0.163")),
                   ]), critical=False).sign(key, hashes.SHA256()))
    cert_path = tmp_path / "server.crt"
    key_path = tmp_path / "server.key"
    cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    config = replace(config, tls_cert=str(cert_path), tls_key=str(key_path))
    assert certificate_pairing_origins(config) == (
        "https://192.168.1.63:8443", "https://192.168.0.163:8443", "https://studio.local:8443",
    )
    assert pairing_origin("[fd00::1]:8443") == "https://[fd00::1]:8443"
    assert pairing_origin("user@studio.local:8443") is None
    server_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_tls.load_cert_chain(cert_path, key_path)
    client_tls = ssl.create_default_context(cafile=str(cert_path))
    server = TestServer(create_app(config, fake_engine))
    await server.start_server(ssl=server_tls)
    headers = {"X-Studio-Client": "1", "Host": "studio.local:8443"}
    async with TestClient(server, connector=TCPConnector(ssl=client_tls)) as client:
        manager = server.app[STUDIO].personal_mixes
        profile = await manager.manage({"action": "create", "name": "Scan test"})
        random_codes = iter([12345, 12345, 67890])
        monkeypatch.setattr("studio.personal_mix.secrets.randbelow", lambda _: next(random_codes))
        create_invite = {"action": "pair-code", "profile": profile["id"]}
        response = await client.post("/api/personal-mix/v1/manage", headers=headers, json=create_invite)
        assert response.status == 200
        invite = await response.json()
        assert invite["origins"] == ["https://studio.local:8443", "https://192.168.1.63:8443", "https://192.168.0.163:8443"]
        assert invite["studio_id"] == manager.capabilities()["studio_id"]
        assert invite["code"] == "012345"
        response = await client.post("/api/personal-mix/v1/manage", headers=headers, json=create_invite)
        replacement = await response.json()
        assert replacement["code"] == "067890"
        response = await client.post("/api/personal-mix/v1/pair", headers=headers, json={"code": invite["code"]})
        assert response.status == 401
        response = await client.post("/api/personal-mix/v1/pair", headers=headers, json={"code": replacement["code"]})
        assert response.status == 200 and (await response.json())["profile"]["id"] == profile["id"]
        response = await client.post("/api/personal-mix/v1/pair", headers=headers, json={"code": replacement["code"]})
        assert response.status == 401


async def test_expired_preview_and_wrong_mixer_never_write(room):
    r, peer = room; manager = r.studio.personal_mixes
    profile, _ = await saved(manager)
    preview = await manager.manage(recall_args(profile))
    manager.previews[preview["token"]]["expires"] = time.monotonic() - 1
    with pytest.raises(EditConflict): await manager.manage(recall_args(profile, "apply", token=preview["token"]))
    value = mix_value(); value["source"]["name"] = "Another XR18"
    profile = await manager.member(profile["id"], {"action": "save", "revision": profile["revision"], "id": "test-mix", "name": "Other mixer", "mix": value})
    with pytest.raises(StudioError, match="different XR18"): await manager.manage(recall_args(profile))
    assert not peer.writes


async def test_interrupted_upload_keeps_previous_document(room, monkeypatch):
    from studio import edits
    r, peer = room; manager = r.studio.personal_mixes
    profile, _ = await saved(manager)
    def fail_write(path, value, **kwargs): raise OSError("Interrupted storage write")
    monkeypatch.setattr(edits, "atomic_json", fail_write)
    with pytest.raises(OSError):
        await manager.member(profile["id"], {"action": "rename", "revision": profile["revision"], "id": "test-mix", "name": "Interrupted"})
    assert PersonalMixes(r.studio).view(profile["id"]) == profile
    assert not peer.writes
