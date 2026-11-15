import asyncio
import copy
from dataclasses import replace

import pytest

from studio.service import Studio
from studio.stereo_return import ClickReturn, PREFIX, TARGET
from studio.storage import StudioError
from test_stereo_return import stereo_peer
from test_songs import CaptureEngine, song
from test_room_control import room, request


async def start(studio, **options):
    prepared = await studio.command("songs", {"action": "prepare", "song": song(), "options": {"voice": False, **options}})
    return await studio.command("songs", {"action": "start", "token": prepared["token"]})


@pytest.mark.parametrize("level", [0., .43, .75])
def test_click_enables_aux_only_preserves_level_and_recovers_after_restart(config, stereo_peer, level):
    stereo_peer["values"][PREFIX+"mix/fader"] = level
    before = copy.deepcopy(stereo_peer["values"])
    path = config.routing_backup.with_name("click-return.json")
    route = ClickReturn(path)
    route.prepare("127.0.0.1", "Stereo-test")
    assert stereo_peer["values"][PREFIX+"mix/fader"] == pytest.approx(level)
    assert all(stereo_peer["values"][p] == pytest.approx(before[p]) for p in TARGET if p not in route.write_scope)
    assert all(stereo_peer["values"][p] == v for p, v in before.items() if p not in TARGET)
    assert all(p.startswith(PREFIX) for p, _ in stereo_peer["writes"])
    ClickReturn(path).restore("127.0.0.1", "Stereo-test")
    assert stereo_peer["values"] == pytest.approx(before)


@pytest.mark.parametrize("path,value", [("/lr/mix/on", 0), ("/lr/mix/fader", 0.)])
async def test_muted_main_does_not_block_independent_monitor_click(config, stereo_peer, path, value):
    stereo_peer["values"][path] = value
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), CaptureEngine())
    stereo_peer['values'][PREFIX+'mix/05/level'] = .4
    run = await start(studio)
    assert studio.state == "songs" and studio.click_return.active
    assert stereo_peer['values'][path] == value
    assert stereo_peer['values'][PREFIX+'mix/05/level'] == pytest.approx(.4)
    await studio.command('songs',{'action':'stop','run_id':run['run_id']})


def test_monitor_adjustments_survive_stop_restart_and_recovery(config, stereo_peer):
    route=ClickReturn(config.routing_backup.with_name('click-return.json'))
    stereo_peer['values'][PREFIX+'mix/lr']=0
    stereo_peer['values'][PREFIX+'mix/05/level']=.45
    route.prepare('127.0.0.1','Stereo-test')
    assert stereo_peer['values'][PREFIX+'mix/lr']==0
    stereo_peer['values'][PREFIX+'mix/05/level']=.6
    stereo_peer['values'][PREFIX+'mix/fader']=.2
    ClickReturn(route.path).restore('127.0.0.1','Stereo-test')
    assert stereo_peer['values'][PREFIX+'mix/05/level']==pytest.approx(.6)
    assert stereo_peer['values'][PREFIX+'mix/fader']==pytest.approx(.2)
    route=ClickReturn(route.path);route.prepare('127.0.0.1','Stereo-test')
    assert stereo_peer['values'][PREFIX+'mix/05/level']==pytest.approx(.6)
    assert all(p in route.write_scope for p,_ in stereo_peer['writes'])
    route.restore('127.0.0.1','Stereo-test')


async def test_each_start_verifies_route_before_audio_and_stop_restores(config, stereo_peer):
    class CheckingEngine(CaptureEngine):
        async def call(self, action, **values):
            if action == "song-start":
                assert stereo_peer["values"][PREFIX+"preamp/rtnsw"] == 1
                assert stereo_peer["values"][PREFIX+"mix/on"] == 1
                assert stereo_peer["values"][PREFIX+"mix/lr"] == 1
            return await super().call(action, **values)
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), CheckingEngine())
    before = copy.deepcopy(stereo_peer["values"])
    for _ in range(2):
        run = await start(studio)
        assert studio.snapshot()["click_return_active"] and not studio.stereo_return.active
        await studio.command("songs", {"action": "stop", "run_id": run["run_id"]})
        assert not studio.snapshot()["click_return_active"]
        assert stereo_peer["values"] == pytest.approx(before)


async def test_unconfirmed_route_never_starts_audio(config, stereo_peer):
    stereo_peer["reject"] = (PREFIX+"preamp/rtnsw", 1)
    before = copy.deepcopy(stereo_peer["values"])
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), CaptureEngine())
    with pytest.raises(StudioError, match="routing failed"):
        await start(studio)
    assert studio.engine.mode == "idle" and not studio.click_return.active
    assert stereo_peer["values"] == pytest.approx(before)


async def test_engine_start_failure_stops_then_restores(config, stereo_peer):
    before = copy.deepcopy(stereo_peer["values"])
    class FailedEngine(CaptureEngine):
        async def call(self, action, **values):
            result = await super().call(action, **values)
            if action == "song-start": raise StudioError("USB unavailable")
            return result
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), FailedEngine())
    with pytest.raises(StudioError, match="USB unavailable"): await start(studio)
    assert studio.engine.mode == "idle" and not studio.click_return.active
    assert stereo_peer["values"] == pytest.approx(before)


async def test_failed_restore_blocks_new_audio_and_return_live_recovers(config, stereo_peer):
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), CaptureEngine())
    before = copy.deepcopy(stereo_peer["values"])
    run = await start(studio)
    stereo_peer["reject"] = (PREFIX+"preamp/rtnsw", 0)
    with pytest.raises(StudioError):
        await studio.command("songs", {"action": "stop", "run_id": run["run_id"]})
    assert studio.state == "idle" and studio.click_return.active
    with pytest.raises(StudioError, match="Return Live"): await start(studio)
    assert not (await studio.room.command({"action": "get"}))["ready"]
    stereo_peer["reject"] = None
    await studio.command("return-live", {})
    assert not studio.click_return.active and stereo_peer["values"] == pytest.approx(before)


async def test_unexpected_engine_end_restores_click_return(config, stereo_peer):
    studio = Studio(replace(config, mixer_ip="127.0.0.1"), CaptureEngine())
    before = copy.deepcopy(stereo_peer["values"])
    await start(studio)
    studio.engine.mode = "idle"
    task = asyncio.create_task(studio._monitor())
    try:
        for _ in range(60):
            if not studio.click_return.active: break
            await asyncio.sleep(.05)
        assert not studio.click_return.active and studio.state == "idle"
        assert stereo_peer["values"] == pytest.approx(before)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError): await task


@pytest.mark.parametrize('mode',['songs','playing','paused'])
async def test_room_controls_remain_available_in_click_mode(room,mode):
    controls, peer = room
    controls.studio.click_return.backup = {"device": "test", "values": dict(TARGET)}
    controls.studio.state = mode
    view = await controls.command({"action": "get"})
    assert view["ready"]
    # The same verified gesture path used by all Room input/group sliders stays live.
    changed = await controls.command(request(view, action="level", kind="input", target=17, db=-18., commit=True))
    assert changed["actual_db"][16] == pytest.approx(-18., abs=.1)
    assert changed["ready"]


async def test_stop_flushes_pending_room_edits_before_restoring_aux(room):
    controls, peer = room
    studio = controls.studio
    studio.click_return.backup = {"device": "test", "values": dict(TARGET)}
    studio.state = "songs"
    view = await controls.command({"action": "get"})
    await controls.command(request(view, action="level", kind="input", target=2, db=-14.))
    assert controls.rooms["main"]["dirty"]
    observed = []
    def restore(host, expected):
        observed.append(peer.values["/ch/02/mix/fader"][0])
        return {}
    await studio._click_operation(restore)
    from studio.room_math import wire
    assert observed == pytest.approx([wire(-14., False)], abs=.0015)
    assert not controls.rooms["main"]["dirty"]


async def test_recorded_click_playback_resume_preserves_independent_sends(config,fake_engine,fake_mixer,stereo_peer):
    from test_storage import saved,armed
    studio=Studio(replace(config,mixer_ip='127.0.0.1'),fake_engine)
    fake_mixer['device']='Stereo-test'
    target={**armed(),'song_run_id':'recorded-click','song':{},'channels':[{'input':17,'name':'Click L'},{'input':18,'name':'Click R'}]}
    saved(studio.storage,target)
    stereo_peer['values'][PREFIX+'mix/05/level']=.425
    await studio.command('play',{'session':'Rehearsal','take':'take-0001'})
    assert studio.state=='playing' and studio.click_return.active
    stereo_peer['values'][PREFIX+'mix/05/level']=.55
    await studio.command('pause',{})
    await studio.command('play',{})
    assert studio.state=='playing' and studio.click_return.active
    assert stereo_peer['values'][PREFIX+'mix/05/level']==pytest.approx(.55)
    await studio.command('stop',{})
    assert not studio.click_return.active
    assert stereo_peer['values'][PREFIX+'mix/05/level']==pytest.approx(.55)
