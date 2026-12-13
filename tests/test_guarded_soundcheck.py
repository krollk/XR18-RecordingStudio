"""XRSM-110. Simulate XR18 packets in memory, including the writer's readback."""
from dataclasses import replace
import wave

import pytest

from studio import routing, service
from studio.library import rf64_header
from studio.routing import parse, profile, RoutingFailure
from studio.service import Studio
from studio.storage import StudioError, read_json, track_filename
from test_service import PAYLOAD
from test_storage import armed, saved

TAKE = {"session": "Rehearsal", "take": "take-0001"}
INPUT = "/ch/01/config/insrc"
RETURN = "/ch/09/config/rtnsrc"
AUX = "/rtn/aux/config/rtnsrc"
SEND = "/routing/usb/01/src"
TAP = "/routing/usb/18/pos"
CUSTOM = {INPUT: 3, RETURN: 5, AUX: 2, SEND: 8, TAP: 4}


class Desk:
    def __init__(self):
        self.device = "Test desk"
        self.values = profile("recording")
        self.writes = []
        self.reject = None

    def read(self, paths):
        return {p: (["127.0.0.1", self.device, "XR18"] if p == "/xinfo" else [self.values[p]])
                for p in paths}

    def sendto(self, packet, peer):
        path, (value,) = parse(packet)
        self.writes.append((path, value))
        if (path, value) != self.reject:
            self.values[path] = value

    def close(self):
        pass


@pytest.fixture
def desk(monkeypatch):
    desk = Desk()

    def connect(client):
        client.sock = desk
        return client

    monkeypatch.setattr(routing.RoutingClient, "__enter__", connect)
    monkeypatch.setattr(routing.RoutingClient, "read", lambda client, paths: desk.read(paths))
    return desk


@pytest.fixture
def studio(config, fake_engine, desk):
    return Studio(replace(config, mixer_ip="127.0.0.1"), fake_engine)


def last_track(studio):
    manifest = saved(studio.storage)
    directory = studio.storage.generation(**TAKE)
    return directory / track_filename(manifest["channels"][-1])


@pytest.mark.parametrize("fault", [
    "missing", "header", "truncated", "encoding", "alignment", "rate", "frames", "channels",
])
async def test_last_track_must_pass_before_any_switch(studio, desk, fault):
    track = last_track(studio)
    if fault == "missing":
        track.unlink()
    elif fault == "header":
        track.write_bytes(b"RIFF")
    elif fault == "truncated":
        track.write_bytes(track.read_bytes()[:-3])
    elif fault in ("encoding", "alignment"):
        header = bytearray(track.read_bytes())
        offset = 20 if fault == "encoding" else 32
        header[offset:offset + 2] = b"\xff\x7f" if fault == "encoding" else b"\0\0"
        track.write_bytes(header)
    else:
        channels = 2 if fault == "channels" else 1
        with wave.open(str(track), "wb") as wav:
            wav.setparams((channels, 3, 44100 if fault == "rate" else 48000, 0, "NONE", ""))
            wav.writeframes(bytes((4799 if fault == "frames" else 4800) * channels * 3))

    with pytest.raises(StudioError):
        await studio.command("play", TAKE)
    assert not desk.writes and not studio.live_path.exists()
    assert not any(op == "play" for op, _ in studio.engine.calls)


@pytest.mark.parametrize("mode", ["stereo", "audition"])
async def test_invalid_source_never_prepares_aux(studio, monkeypatch, mode):
    track = last_track(studio)
    if mode == "stereo":
        # The existing mono track is not a suitable stereo mix.
        monkeypatch.setattr(studio, "preview_path", lambda *a, **kw: track)
    else:
        track.unlink()
    monkeypatch.setattr(studio.stereo_return, "prepare", lambda *a: pytest.fail("Touched Aux routing"))
    with pytest.raises(StudioError):
        await studio.command("play", {**TAKE, "mode": mode})


def assert_recovery(studio):
    for instance in [studio, Studio(studio.config, studio.engine)]:
        soundcheck = instance.snapshot()["soundcheck"]
        assert soundcheck["recovery_required"] and soundcheck["error"]
        assert soundcheck["return_available"]


@pytest.mark.parametrize("live", [[], [1, 17, 18]])
async def test_rejected_play_restores_exact_selectors_and_keeps_changed_send(studio, desk, monkeypatch, live):
    saved(studio.storage)
    desk.values.update({INPUT: 3, RETURN: 5, AUX: 2})
    before = dict(desk.values)
    call = studio.engine.call

    async def refuse(op, **payload):
        if op == "play":
            assert read_json(studio.live_path)["values"] == before
            assert desk.values["/ch/02/preamp/rtnsw"] == 1
            desk.values[SEND] = 4  # An independent controller adjusted this send.
            raise StudioError("Playback rejected")
        return await call(op, **payload)

    monkeypatch.setattr(studio.engine, "call", refuse)
    with pytest.raises(StudioError, match="Playback rejected"):
        await studio.command("play", {**TAKE, "live_inputs": live})
    assert studio.state == studio.engine.mode == "idle"
    assert desk.values == {**before, SEND: 4}
    assert all(not path.startswith("/routing/usb/") for path, _ in desk.writes)
    assert not studio.snapshot()["soundcheck"]["return_available"]
    assert read_json(studio.live_path) is None


@pytest.mark.parametrize("failure", ["selector", "identity", "stop", "readback"])
async def test_uncertain_play_failure_stays_visible_until_verified_return(studio, desk, monkeypatch, failure):
    saved(studio.storage)
    desk.values[INPUT] = 3
    before = dict(desk.values)
    call = studio.engine.call

    async def reject(op, **payload):
        if op == "play":
            desk.writes.clear()
            if failure == "selector":
                desk.values[INPUT] = 9
            elif failure == "identity":
                desk.device = "Replacement"
            elif failure == "stop":
                await call(op, **payload)  # Playback actually started, both replies were lost.
            else:
                desk.reject = (INPUT, before[INPUT])
            raise StudioError("Playback acknowledgement missing")
        if op == "stop" and failure == "stop":
            raise StudioError("Stop acknowledgement missing")
        return await call(op, **payload)

    with monkeypatch.context() as patch:
        patch.setattr(studio.engine, "call", reject)
        with pytest.raises(StudioError):
            await studio.command("play", TAKE)
    if failure != "readback":
        assert not desk.writes
    assert read_json(studio.live_path)["values"] == before
    assert_recovery(studio)

    desk.device, desk.reject = "Test desk", None
    desk.values.update({INPUT: 0, SEND: 4})
    restarted = Studio(studio.config, studio.engine)
    await restarted.command("return-live", {})
    assert desk.values == {**before, SEND: 4}
    assert not restarted.snapshot()["soundcheck"]["recovery_required"]
    assert read_json(studio.live_path) is None


async def test_partial_switch_preserves_original_before_first_write(studio, desk, monkeypatch):
    saved(studio.storage)
    before = dict(desk.values)

    def interrupted(host, target, save, expected):
        save({"device": desk.device, "values": dict(desk.values)})
        assert read_json(studio.live_path)["values"] == before
        desk.values["/ch/01/preamp/rtnsw"] = 1
        raise RoutingFailure("Lost connection during switch")

    monkeypatch.setattr(service, "apply_routing", interrupted)
    with pytest.raises(StudioError):
        await studio.command("play", TAKE)
    assert not any(op == "play" for op, _ in studio.engine.calls)
    assert not desk.writes
    assert_recovery(studio)


async def test_restart_during_entry_finds_recovery_before_play(studio, desk, monkeypatch):
    saved(studio.storage)
    call = studio.engine.call

    async def observe(op, **payload):
        if op == "play":
            assert desk.values == profile("playback")
            restarted = Studio(studio.config, studio.engine)
            recovery = restarted.snapshot()["soundcheck"]
            assert recovery["recovery_required"] and recovery["error"] and recovery["return_available"]
        return await call(op, **payload)

    monkeypatch.setattr(studio.engine, "call", observe)
    await studio.command("play", TAKE)


async def test_corrupt_live_snapshot_cannot_be_silently_replaced(studio, desk):
    studio.live_path.write_text("{damaged", encoding="utf-8")
    restarted = Studio(studio.config, studio.engine)
    status = restarted.snapshot()["soundcheck"]
    assert status["recovery_required"] and status["error"]
    with pytest.raises(StudioError):
        await restarted.command("arm", PAYLOAD)
    assert studio.live_path.read_text() == "{damaged" and not desk.writes


async def test_return_live_never_rewrites_external_send_change_during_verification(studio, desk, monkeypatch):
    saved(studio.storage)
    await studio.command("play", TAKE)
    desk.writes.clear()
    send = desk.sendto

    def change_send(packet, peer):
        send(packet, peer)
        if len(desk.writes) == 1:
            desk.values[SEND] = 8

    monkeypatch.setattr(desk, "sendto", change_send)
    await studio.command("return-live", {})
    assert desk.values == {**profile("recording"), SEND: 8}
    assert all(not path.startswith("/routing/usb/") for path, _ in desk.writes)


async def test_click_preparation_failure_after_switch_is_recoverable(studio, desk, monkeypatch):
    channels = [{"input": n, "name": "Click"} for n in (17, 18)]
    saved(studio.storage, {**armed(), "channels": channels, "song_run_id": "click", "song": {}})
    before = dict(desk.values)

    def interrupted(*args):
        assert desk.values == profile("playback")
        raise RoutingFailure("Click return unavailable")

    monkeypatch.setattr(studio.click_return, "prepare", interrupted)
    with pytest.raises(StudioError, match="Click return unavailable"):
        await studio.command("play", TAKE)
    assert desk.values == before
    assert not studio.snapshot()["soundcheck"]["return_available"]


async def test_stop_keeps_usb_until_return_live_and_accepts_rf64(studio, desk):
    track = last_track(studio)
    data = bytes(4800 * 3)
    track.write_bytes(rf64_header(len(data), 48000) + data)
    desk.values[INPUT] = 3
    before = dict(desk.values)
    await studio.command("play", TAKE)
    stopped = await studio.command("stop", {})
    assert stopped["soundcheck"]["active"] and stopped["soundcheck"]["return_available"]
    assert not stopped["soundcheck"]["recovery_required"]
    assert desk.values == profile("playback")
    await studio.command("return-live", {})
    assert desk.values == before


async def test_arm_cannot_discard_a_custom_patch_hidden_by_usb_playback(studio, desk):
    saved(studio.storage)
    desk.values[INPUT] = 3
    before = dict(desk.values)
    await studio.command("play", TAKE)
    await studio.command("stop", {})
    assert desk.values == profile("playback")
    desk.writes.clear()
    for op in ("prepare-arm", "arm"):
        with pytest.raises(StudioError, match="Return Live"):
            await studio.command(op, PAYLOAD)
    assert not desk.writes and read_json(studio.live_path)["values"] == before
    await studio.command("return-live", {})
    preview = await studio.command("prepare-arm", PAYLOAD)
    assert preview["changes"] == [{"path": INPUT, "before": 3, "after": 0}]
    await studio.command("arm", {**PAYLOAD, "confirmed": True, "routing_token": preview["token"]})
    assert studio.state == "armed" and desk.values == profile("recording")


async def test_standard_patch_needs_no_approval(studio, desk):
    preview = await studio.command("prepare-arm", PAYLOAD)
    assert preview["changes"] == [] and preview["token"] is None
    await studio.command("arm", PAYLOAD)
    assert studio.state == "armed" and not desk.writes


async def test_unapproved_custom_arm_never_changes_patch_or_monitors(studio, desk):
    desk.values.update(CUSTOM)
    for approval in ({}, {"confirmed": True}, {"confirmed": True, "routing_token": "invented"}):
        with pytest.raises(StudioError):
            await studio.command("arm", {**PAYLOAD, **approval})
    assert not desk.writes and not studio.config.routing_backup.exists()
    assert not studio.armed and studio.engine.mode == "idle"


async def test_custom_arm_preview_is_read_only_and_approval_is_single_use(studio, desk):
    desk.values.update(CUSTOM)
    before = dict(desk.values)
    preview = await studio.command("prepare-arm", PAYLOAD)
    assert preview["device"] == desk.device and preview["token"]
    assert len(preview["changes"]) == len(CUSTOM)
    assert {d["path"]: (d["before"], d["after"]) for d in preview["changes"]} == {
        path: (value, profile("recording")[path]) for path, value in CUSTOM.items()}
    # Cancel simply closes the review. No command is needed to undo a preview.
    assert not desk.writes and not studio.config.routing_backup.exists()
    assert not studio.armed and studio.engine.mode == "idle"

    approval = {**PAYLOAD, "confirmed": True, "routing_token": preview["token"]}
    await studio.command("arm", approval)
    assert studio.state == "armed" and studio.engine.mode == "monitoring"
    assert desk.values == profile("recording")
    assert dict(desk.writes) == {p: desk.values[p] for p in CUSTOM}
    assert read_json(studio.config.routing_backup)["values"] == before
    await studio.command("disarm", {})
    desk.values, desk.writes = before, []
    with pytest.raises(StudioError):
        await studio.command("arm", approval)
    assert not desk.writes


@pytest.mark.parametrize("change", ["session", "channels", "patch", "device", "confirmation", "reject"])
async def test_custom_arm_binds_request_desk_and_verified_patch(studio, desk, change):
    desk.values.update(CUSTOM)
    preview = await studio.command("prepare-arm", PAYLOAD)
    approval = {**PAYLOAD, "confirmed": True, "routing_token": preview["token"]}
    if change == "session":
        approval["session"] = "Other band"
    elif change == "channels":
        approval["channels"] = PAYLOAD["channels"][:1]
    elif change == "patch":
        desk.values[SEND] += 1
    elif change == "device":
        desk.device = "Replacement"
    elif change == "confirmation":
        approval["confirmed"] = 1
    else:
        desk.reject = (SEND, 0)
    before = dict(desk.values)
    with pytest.raises(StudioError):
        await studio.command("arm", approval)
    assert desk.values == before
    if change != "reject":
        assert not desk.writes
    assert not studio.armed and studio.engine.mode == "idle"


async def test_patch_change_at_write_boundary_invalidates_approval(studio, desk, monkeypatch):
    desk.values.update(CUSTOM)
    preview = await studio.command("prepare-arm", PAYLOAD)
    apply = service.apply_routing

    def race(*args, **kwargs):
        desk.values[TAP] = 7
        return apply(*args, **kwargs)

    monkeypatch.setattr(service, "apply_routing", race)
    with pytest.raises(StudioError):
        await studio.command("arm", {**PAYLOAD, "confirmed": True, "routing_token": preview["token"]})
    assert desk.values[TAP] == 7 and not desk.writes
    assert not studio.armed and studio.engine.mode == "idle"


@pytest.mark.parametrize("op", ["play", "resume"])
async def test_idle_acknowledgement_is_not_playback(studio, desk, monkeypatch, op):
    saved(studio.storage)
    desk.values.update(CUSTOM)
    before = dict(desk.values)
    if op == "resume":
        await studio.command("play", TAKE)
        await studio.command("pause", {})
    call = studio.engine.call

    async def idle(action, **kwargs):
        if action == op:
            return {"ok": True, "mode": "idle", "error": ""}
        return await call(action, **kwargs)

    monkeypatch.setattr(studio.engine, "call", idle)
    with pytest.raises(StudioError):
        await studio.command("play", TAKE)
    assert studio.state == studio.engine.mode == "idle"
    assert desk.values == before and not studio.snapshot()["soundcheck"]["return_available"]


async def test_arm_preview_does_not_run_drive_recovery(studio, desk, monkeypatch):
    desk.values.update(CUSTOM)
    monkeypatch.setattr(studio.storage, "recover", lambda: pytest.fail("Preview ran disk recovery"))
    assert (await studio.command("prepare-arm", PAYLOAD))["token"]
    assert not studio.recovered and not desk.writes


async def test_return_live_preserves_a_new_custom_selector_until_operator_checks(studio, desk):
    saved(studio.storage)
    desk.values.update(CUSTOM)
    before = dict(desk.values)
    await studio.command("play", TAKE)
    await studio.command("stop", {})
    assert all(not path.startswith("/routing/usb/") for path, _ in desk.writes)
    desk.writes.clear()
    desk.values[INPUT] = 9
    with pytest.raises(StudioError):
        await studio.command("return-live", {})
    assert desk.values[INPUT] == 9 and not desk.writes
    assert_recovery(studio)
    desk.values[INPUT] = before[INPUT]  # Operator restored this selector in X AIR.
    await studio.command("return-live", {})
    assert desk.values == before and not studio.snapshot()["soundcheck"]["return_available"]


async def test_resume_rechecks_every_file_before_writing(studio, desk):
    track = last_track(studio)
    await studio.command("play", TAKE)
    await studio.command("pause", {})
    desk.writes.clear()
    track.unlink()
    with pytest.raises(StudioError):
        await studio.command("play", {})
    assert studio.state == "paused" and not desk.writes
    assert not any(op == "resume" for op, _ in studio.engine.calls)
    await studio.command("return-live", {})
