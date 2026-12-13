import asyncio
import contextlib
import copy
import struct
import time
from dataclasses import replace
import pytest
from studio.service import Studio
from studio.room import Room, level_paths, master_path, input_path
from studio.room_transport import RoomTransport
from studio.room_math import effective, edit, regroup, wire, from_wire, to_wire, same, validate_controls
from studio.mixer import osc_string
from studio.routing import parse
from studio.storage import StudioError
from studio.edits import EditConflict


def controls():
    return {"bases":[-20.,-10.]+[-90.]*15,"groups":[{"id":"drums","name":"Drums","members":[1,2],"icon":"drums"}],"gains":{},"icons":{},"presets":[]}


def meter_packet(db):
    blob=struct.pack("<I",len(db))+struct.pack("<"+"h"*len(db),*(round(v*256) for v in db))
    return osc_string("/meters/1")+osc_string(",b")+struct.pack(">I",len(blob))+blob


async def test_meter_frames_are_independent_of_room_controls_and_expire(room):
    room,peer=room
    assert room.meter_frame() is None
    v=await room.command({"destination":"main"})
    c=room.client
    async with room.lock:
        async with c.read_lock:
            c.receive(meter_packet([-12]*16+[-18,-6]))
            f=room.meter_frame()
            assert f["type"]=="room-meters" and f["identity"]==v["identity"] and f["epoch"]==v["epoch"]
            assert f["sequence"]==1 and f["fresh"]
            assert f["levels"]==pytest.approx([10**(-12/20)]*16+[10**(-6/20)])
            c.receive(meter_packet([-24]*18))
            assert room.meter_frame()["sequence"]==2
            c.receive(meter_packet([-2]*18)[:-1])
            assert room.meter_frame()["sequence"]==2
            c.meter_at=time.monotonic()-1.1
            assert not room.meter_frame()["fresh"] and room.meter_frame()["levels"]==[0]*17
            c.receive(meter_packet([-1]*18));c.close()
            assert not room.meter_frame()["fresh"] and c.meter_at==0 and c.meters==[0]*17
    assert not peer.writes


def test_independent_group_balance_off_and_headroom():
    c=controls(); raised=edit(c,"group","drums",12)
    assert raised["bases"]==c["bases"] and effective(raised)[:2]==[-8,2]
    off=edit(raised,"group","drums",-60)
    assert effective(off)[:2]==[-90,-90]
    altered=edit(off,"input",1,-25)
    restored=edit(altered,"group","drums",6)
    assert effective(restored)[:2]==[-19,-4] and effective(restored)[2]==-90
    loud=edit(restored,"input",2,10)
    assert loud["bases"][1]==4 and effective(loud)[1]==10
    capped=edit(loud,"group","drums",12)
    assert capped["gains"]["drums"]==6


@pytest.mark.parametrize("base", [-9.8, -89.999])
def test_group_reaches_console_ceiling_from_quiet_bases(base):
    c=controls(); c["bases"][:2]=[base, -90]
    raised=edit(c,"group","drums",10-base)
    assert raised["bases"]==c["bases"]
    assert effective(validate_controls(raised))[:2]==pytest.approx([10,-90])
    capped=edit(c,"group","drums",100)
    assert capped["gains"]["drums"]==pytest.approx(10-base)
    off=edit(raised,"group","drums",-60)
    assert validate_controls(off)["restore_gains"]["drums"]==pytest.approx(10-base)
    restored=edit(off,"group","drums",off["restore_gains"]["drums"])
    assert effective(restored)==effective(raised)
    # Individual edits still respect finite base and console headroom limits.
    lowered=edit(raised,"input",1,-90)
    assert effective(lowered)[0]==-90
    assert effective(edit(raised,"input",1,10))[0]==pytest.approx(10)
    with pytest.raises(StudioError): validate_controls({**raised,"gains":{"drums":101}})
    with pytest.raises(StudioError): validate_controls({**raised,"gains":{"drums":10-base+.1}})


def test_groups_move_delete_and_linked_inputs():
    c=edit(controls(),"group","drums",-4)
    d=regroup(c,[{"id":"solo","name":"First","members":[1],"icon":"auto"}])
    assert d["bases"]==c["bases"] and effective(d)[:2]==[-20,-10]
    with pytest.raises(StudioError,match="Linked"): regroup(c,d["groups"],[(1,2)])
    d=edit(c,"input",1,-14,[(1,2)])
    assert d["bases"][:2]==[-14,-14]
    with pytest.raises(StudioError): regroup(c,[c["groups"][0],{"id":"x","name":"X","members":[2]}])


def test_group_restore_remembers_adjustment_and_all_off_inputs_stay_off():
    c=edit(controls(),"group","drums",-4)
    off=edit(c,"group","drums",-60)
    off=edit(off,"group","drums",-60)
    assert off["restore_gains"]=={"drums":-4}
    restored=edit(off,"group","drums",off["restore_gains"]["drums"])
    assert effective(restored)==effective(c) and restored["bases"]==c["bases"]
    c["bases"]=[-90]*17
    assert effective(edit(c,"group","drums",12))==[-90]*17
    moved=regroup(off,[])
    assert "drums" not in moved["restore_gains"]
    with pytest.raises(StudioError): validate_controls({**off,"restore_gains":{"drums":-60}})
    with pytest.raises(StudioError): validate_controls({**off,"restore_gains":{"missing":0}})


@pytest.mark.parametrize("gain", [-4, 19.8])
async def test_group_restore_survives_presets_history_and_readback(room, gain):
    room,peer=room
    v=await room.command({"destination":"main"})
    v=await room.command(request(v,action="groups",groups=controls()["groups"]))
    v=await room.command(request(v,action="level",kind="group",target="drums",db=gain,commit=True))
    assert v['actual_db'][:2]==pytest.approx([-10+gain]*2,abs=.1)
    v=await room.command(request(v,action="level",kind="group",target="drums",db=-60,commit=True))
    v=await room.command(request(v,action="save-preset",name="Off balance"))
    preset=v['value']['presets'][-1]
    assert preset['controls']['restore_gains']['drums']==gain
    v=await room.command({"destination":"main","refresh":True})
    assert v['value']['restore_gains']['drums']==gain
    v=await room.command(request(v,action="level",kind="group",target="drums",db=gain,commit=True))
    p=await room.command(request(v,action="preview",id=preset['id']))
    v=await room.command(request(v,action="apply",token=p['token']))
    assert v['value']['gains']['drums']==-60 and v['value']['restore_gains']['drums']==gain
    p=await room.command(request(v,action="preview-undo"))
    v=await room.command(request(v,action="apply",token=p['token']))
    assert v['value']['gains']['drums']==gain and v['value']['restore_gains']['drums']==gain


@pytest.mark.parametrize("db",[-90,-87,-60,-30,-10,0,10])
def test_wire_curve_and_sends(db):
    assert from_wire(to_wire(db))==pytest.approx(db)
    assert wire(db,True)*160==pytest.approx(round(wire(db,True)*160))
    if db>-90: assert wire(db,True)>0
    assert not same([0],[.001])


class Console(asyncio.DatagramProtocol):
    def __init__(self):
        self.values={"/xinfo":["127.0.0.1","Test console","XR18V2","1.26"],"/config/linkcfg/fdrmute":[1]}
        self.writes=[];self.reject=None;self.missing=None;self.writable_eq=set()
        for d in ["main","1","2","3","4","5","6"]:
            self.values.update({p:[.5] for p in level_paths(d)+[master_path(d)]})
        for i in range(1,18):
            self.values[input_path(i)+"/config/name"]=[f"Input {i}"]
            self.values[input_path(i)+"/config/color"]=[i%8]
        for i in range(1,16,2): self.values[f"/config/chlink/{i}-{i+1}"]=[0]
        for i in range(1,7):
            self.values[f"/bus/{i}/config/name"]=[f"Monitor {i}"]
            self.values[f"/routing/aux/{i:02d}"]=[25+i,10]
        for i in (1,3,5):self.values[f"/config/buslink/{i}-{i+1}"]=[0]
    def connection_made(self,transport): self.transport=transport
    def datagram_received(self,data,addr):
        path,args=parse(data)
        if path in ("/xremote","/meters"):return
        if path==self.missing:return
        if args:
            assert path in self.writable_eq or path in {p for d in ("main","1","2","3","4","5","6") for p in level_paths(d)+[master_path(d)]}
            self.writes.append((path,args[0]))
            if path!=self.reject:self.values[path]=args
            self.transport.sendto(data,addr)
        else:
            values=self.values[path]
            tags="".join("s" if isinstance(v,str) else "i" if type(v) is int else "f" for v in values)
            packet=osc_string(path)+osc_string(","+tags)
            for v,t in zip(values,tags): packet+=osc_string(v) if t=="s" else struct.pack(">"+t,v)
            self.transport.sendto(packet,addr)


@pytest.fixture
async def room(config,fake_engine):
    peer=Console()
    transport,_=await asyncio.get_running_loop().create_datagram_endpoint(lambda:peer,local_addr=("127.0.0.1",0))
    studio=Studio(replace(config,mixer_ip="127.0.0.1"),fake_engine)
    port=transport.get_extra_info("sockname")[1]
    studio.room=Room(studio,lambda host,expected:RoomTransport(host,expected,port))
    yield studio.room,peer
    await studio.room.close();transport.close()


def request(view,**action):
    return {"destination":view["destination"],"identity":view["identity"],"epoch":view["epoch"],"revision":view["revision"],"owner":"test-browser-one",**action}


async def test_scenario_scene_lifecycle_preserves_legacy_mixes_and_console(room):
    room, peer = room
    v = await room.command({"destination": "main"})
    # Existing flat presets have no scenario field and remain recallable.
    legacy = {"id": "legacy", "name": "Old mix", "names": v["names"], "controls": controls()}
    room.rooms["main"]["value"]["presets"].append(legacy)
    room.save(room.rooms["main"], "Legacy fixture")
    v = room.view("main")
    v = await room.command(request(v, action="create-scenario", name="Home"))
    home = v["value"]["scenarios"][0]["id"]
    v = await room.command(request(v, action="create-scenario", name="Pub gig", id=home))
    pub = v["value"]["scenarios"][1]["id"]
    v = await room.command(request(v, action="save-preset", name="Full band", scenario=home))
    scene = copy.deepcopy(v["value"]["presets"][-1])
    assert scene["scenario"] == home and scene["updated_at"]
    assert v["value"]["presets"][0] == legacy
    v = await room.command(request(v, action="duplicate-preset", id=scene["id"], name="Full band", scenario=pub))
    duplicate = v["value"]["presets"][-1]
    assert duplicate["id"] != scene["id"] and duplicate["controls"] == scene["controls"]
    v = await room.command(request(v, action="edit-preset", id=scene["id"], name="Acoustic", scenario=pub))
    v = await room.command(request(v, action="rename-scenario", id=pub, name="Local pub"))
    v = await room.command(request(v, action="delete-scenario", id=home))
    assert not peer.writes
    assert len(v["value"]["presets"]) == 3
    assert v["value"]["scenarios"] == [{"id": pub, "name": "Local pub"}]
    # Library survives reload and applying a legacy mix; output master and all Aux levels stay put.
    await room.close()
    v = await room.command({"destination": "main"})
    before = copy.deepcopy(peer.values)
    p = await room.command(request(v, action="preview", id="legacy"))
    v = await room.command(request(v, action="apply", token=p["token"]))
    assert len(v["value"]["presets"]) == 3 and v["value"]["scenarios"][0]["name"] == "Local pub"
    assert all(peer.values[path] == before[path] for d in ("1", "2", "3", "4", "5", "6") for path in level_paths(d) + [master_path(d)])
    assert peer.values[master_path("main")] == before[master_path("main")]
    aux = await room.command({"destination": "1"})
    assert not aux["value"]["presets"] and not aux["value"].get("scenarios")
    v = await room.command(request(v, action="delete-preset", id=scene["id"]))
    assert len(v["value"]["presets"]) == 2


async def test_scene_update_captures_current_mix_without_recall_and_rejects_stale_preview(room):
    room, peer = room
    v = await room.command({"destination": "main"})
    v = await room.command(request(v, action="save-preset", name="Balance"))
    scene = v["value"]["presets"][0]
    v = await room.command(request(v, action="groups", groups=controls()["groups"]))
    v = await room.command(request(v, action="level", kind="group", target="drums", db=-4, commit=True))
    p = await room.command(request(v, action="preview", id=scene["id"]))
    peer.writes.clear()
    with pytest.raises(StudioError, match="Confirm"):
        await room.command(request(v, action="update-preset", id=scene["id"]))
    assert room.view("main")["value"]["presets"][0] == scene
    v = await room.command(request(v, action="update-preset", id=scene["id"], confirmed=True))
    updated = v["value"]["presets"][0]
    assert updated["id"] == scene["id"] and updated["controls"]["gains"] == {"drums": -4}
    assert updated["controls"]["groups"] == controls()["groups"]
    assert not peer.writes
    with pytest.raises(EditConflict):
        await room.command(request(v, action="apply", token=p["token"]))


async def test_library_validation_is_atomic_and_releases_metadata_lease(room):
    room, peer = room
    v = await room.command({"destination": "main"})
    v = await room.command(request(v, action="create-scenario", name="Home"))
    home = v["value"]["scenarios"][0]["id"]
    v = await room.command(request(v, action="save-preset", name="Balance", scenario=home))
    scene = v["value"]["presets"][0]["id"]
    for operation in [
        {"action": "create-scenario", "name": " HOME "},
        {"action": "rename-scenario", "id": home, "name": " "},
        {"action": "delete-scenario", "id": home},
        {"action": "save-preset", "name": "balance", "scenario": home},
        {"action": "edit-preset", "id": scene, "name": "Changed", "scenario": "missing"},
        {"action": "duplicate-preset", "id": "missing", "name": "Copy"},
        {"action": "delete-preset", "id": "missing"},
    ]:
        with pytest.raises(StudioError):
            await room.command(request(v, **operation))
        assert room.view("main")["value"] == v["value"]
        assert room.view("main")["revision"] == v["revision"]
        assert not room.leases.active("main")
    old = copy.deepcopy(v)
    v = await room.command(request(v, action="rename-scenario", id=home, name="House"))
    with pytest.raises(EditConflict):
        await room.command(request(old, action="delete-preset", id=scene, owner="test-browser-two"))
    assert not peer.writes


async def test_save_scene_detects_external_console_changes_before_capture(room):
    room, peer = room
    v = await room.command({"destination": "main"})
    peer.values[level_paths("main")[0]] = [.4]
    with pytest.raises(EditConflict):
        await room.command(request(v, action="save-preset", name="Fresh"))
    v = await room.command({"destination": "main"})
    v = await room.command(request(v, action="save-preset", name="Fresh"))
    assert v["value"]["presets"][0]["controls"]["bases"][0] == pytest.approx(from_wire(.4), abs=.001)
    assert not peer.writes


async def test_room_read_groups_stream_commit_presets_and_other_destination(room):
    room,peer=room
    view=await room.command({"destination":"1"})
    assert view["ready"] and not peer.writes
    groups=controls()["groups"]
    view=await room.command(request(view,action="groups",groups=groups))
    old=copy.deepcopy(view)
    view=await room.command(request(view,action="level",kind="group",target="drums",db=-4))
    await asyncio.sleep(.3)
    assert peer.writes and view["value"]["bases"]==old["value"]["bases"]
    view=await room.command(request(view,action="level",kind="group",target="drums",db=-4,commit=True))
    assert view["revision"]!=old["revision"] and view["actual_db"][:2]==pytest.approx([-14,-14],abs=.25)
    assert peer.values[level_paths("2")[0]]==[.5]
    view=await room.command(request(view,action="save-preset",name="Drums"))
    p=await room.command(request(view,action="preview",id=view["value"]["presets"][0]["id"]))
    view=await room.command({"destination":"1","refresh":True})
    master=peer.values[master_path("1")]
    view=await room.command(request(view,action="apply",token=p["token"]))
    assert peer.values[master_path("1")]==master
    assert view["can_undo"]


async def test_group_order_is_shared_persistent_and_never_writes_levels(room):
    room,peer=room
    v=await room.command({"destination":"main"})
    groups=[{"id":"vocals","name":"Vocals","icon":"vocals","members":[1]},
            {"id":"guitars","name":"Guitars","icon":"guitar","members":[2]}]
    v=await room.command(request(v,action="groups",groups=groups))
    v=await room.command(request(v,action="level",kind="group",target="vocals",db=-4,commit=True))
    v=await room.command(request(v,action="level",kind="group",target="vocals",db=-60,commit=True))
    v=await room.command(request(v,action="save-preset",name="Before order change"))
    before=copy.deepcopy(v); console=copy.deepcopy(peer.values);peer.writes.clear()
    v=await room.command(request(v,action="groups",groups=list(reversed(v["value"]["groups"]))))
    assert v["revision"]!=before["revision"]
    assert v["value"]=={**before["value"],"groups":list(reversed(before["value"]["groups"]))}
    assert v["actual_db"]==before["actual_db"] and v["master_db"]==before["master_db"]
    assert peer.values==console and not peer.writes
    # Another browser sees server order; a service reconnect reloads the document.
    assert (await room.command({"destination":"main"}))["value"]["groups"]==v["value"]["groups"]
    await room.close()
    fresh=await room.command({"destination":"main"})
    assert fresh["value"]==v["value"] and not peer.writes
    aux=await room.command({"destination":"1"})
    assert aux["value"]["groups"]==[] and not peer.writes


async def test_group_order_noop_and_stale_browser_do_not_write_or_overwrite(room):
    room,peer=room;v=await room.command({"destination":"main"})
    groups=[{"id":"a","name":"A","members":[1]}, {"id":"b","name":"B","members":[2]}]
    v=await room.command(request(v,action="groups",groups=groups));peer.writes.clear()
    old=copy.deepcopy(v)
    same=await room.command(request(v,action="groups",groups=v["value"]["groups"]))
    assert same["revision"]==v["revision"] and not peer.writes
    v=await room.command(request(v,action="groups",groups=list(reversed(v["value"]["groups"]))))
    with pytest.raises(EditConflict):
        await room.command(request(old,action="groups",groups=old["value"]["groups"],owner="test-browser-two"))
    assert room.view("main")["value"]["groups"]==v["value"]["groups"] and not peer.writes


async def test_group_order_rejects_malformed_members_and_retains_delete_behaviour(room):
    room,peer=room;v=await room.command({"destination":"main"})
    v=await room.command(request(v,action="groups",groups=controls()["groups"]))
    v=await room.command(request(v,action="level",kind="group",target="drums",db=-4,commit=True));peer.writes.clear()
    before=copy.deepcopy(v["value"])
    with pytest.raises(StudioError):
        await room.command(request(v,action="groups",groups=[*v["value"]["groups"],*v["value"]["groups"]]))
    assert not peer.writes and room.view("main")["value"]==before
    v=await room.command(request(v,action="groups",groups=[]))
    assert v["value"]["groups"]==[] and "drums" not in v["value"]["gains"]


async def test_two_browser_leases_stale_revision_and_read_only_reconnect(room):
    room,peer=room; v=await room.command({"destination":"main"})
    await room.command(request(v,action="level",kind="input",target=1,db=-15))
    with pytest.raises(StudioError,match="Another browser"):
        await room.command(request(v,action="level",kind="input",target=2,db=-20,owner="test-browser-two"))
    newer=await room.command(request(v,action="level",kind="input",target=1,db=-15,commit=True))
    with pytest.raises(EditConflict):await room.command(request(v,action="save-preset",name="Old"))
    peer.writes.clear();room.suspend()
    refreshed=await room.command({"destination":"main","refresh":True})
    assert not peer.writes and refreshed["value"]["bases"][0]==-15
    with pytest.raises(StudioError,match="connection changed"):
        await room.command(request(newer,action="level",kind="input",target=1,db=-2))


async def test_unconfirmed_write_and_linked_aux_are_blocked(room):
    room,peer=room;v=await room.command({"destination":"1"})
    peer.reject=level_paths("1")[0]
    with pytest.raises(StudioError,match="confirm"):
        await room.command(request(v,action="level",kind="input",target=1,db=-20,commit=True))
    assert not room.view("1")["ready"]
    assert peer.values[level_paths("1")[0]]==[.5]
    peer.values["/config/buslink/3-4"]=[1]
    v=await room.command({"destination":"3"})
    assert not v["ready"] and "stereo" in v["error"]


async def test_external_change_reads_baseline_without_writing(room):
    room,peer=room;v=await room.command({"destination":"main"})
    v=await room.command(request(v,action="groups",groups=controls()["groups"]))
    v=await room.command(request(v,action="level",kind="group",target="drums",db=-4,commit=True))
    peer.writes.clear();peer.values[level_paths("main")[0]]=[.7]
    await asyncio.sleep(3)
    v=room.view("main")
    assert not peer.writes and not v["value"]["gains"]
    assert v["value"]["bases"][0]==pytest.approx(-2)


async def test_external_change_during_gesture_recovers_without_replaying(room):
    room,peer=room
    v=await room.command({"destination":"main"})
    v=await room.command(request(v,action="groups",groups=controls()["groups"]))
    v=await room.command(request(v,action="level",kind="input",target=1,db=-15))
    # A second controller moves another input before our gesture is committed.
    peer.values[level_paths("main")[1]]=[.7]
    with pytest.raises(StudioError,match="confirm"):
        await room.command(request(v,action="level",kind="input",target=1,db=-15,commit=True))
    r=room.rooms["main"]
    assert not r["ready"] and not r["dirty"] and not room.leases.active("main")
    assert "targets" not in r and not room.client.pending
    peer.writes.clear()
    # The normal browser poll is sufficient: no page reload or audio write.
    recovered=await room.command({"destination":"main"})
    assert recovered["ready"] and not peer.writes
    assert recovered["value"]["bases"][:2]==pytest.approx([-15,-2])
    assert recovered["value"]["groups"]==v["value"]["groups"]
    await room.command(request(recovered,action="level",kind="input",target=1,db=-16,commit=True))
    assert peer.values[level_paths("main")[1]]==[.7]
    assert {p for p,_ in peer.writes}=={level_paths("main")[0]}


@pytest.mark.parametrize("kind",["input","master"])
async def test_rejected_level_recovers_in_background_and_allows_other_browser(room,kind):
    room,peer=room;v=await room.command({"destination":"1"})
    peer.reject=master_path("1") if kind=="master" else level_paths("1")[0]
    with pytest.raises(StudioError,match="confirm"):
        await room.command(request(v,action="level",kind=kind,target=1,db=-20,commit=True))
    assert not room.leases.active("1") and not room.rooms["1"]["dirty"]
    peer.reject=None;peer.writes.clear()
    deadline=time.monotonic()+4
    while not room.view("1")["ready"] and time.monotonic()<deadline:
        await asyncio.sleep(.05)
    v=room.view("1")
    assert v["ready"] and not peer.writes
    await room.command(request(v,action="level",kind=kind,target=1,db=-18,commit=True,owner="test-browser-two"))
    assert peer.values[master_path("1") if kind=="master" else level_paths("1")[0]][0]==pytest.approx(wire(-18,kind!="master"))


async def test_missing_readback_discards_failed_gesture_before_fresh_read(room):
    room,peer=room;v=await room.command({"destination":"main"})
    # Inject the timeout into gesture verification, not a concurrent status poll.
    room.task.cancel()
    with contextlib.suppress(asyncio.CancelledError): await room.task
    peer.missing=level_paths("main")[0]
    with pytest.raises(OSError,match="did not answer"):
        await room.command(request(v,action="level",kind="input",target=1,db=-20,commit=True))
    assert not room.leases.active("main") and not room.rooms["main"]["dirty"]
    assert not room.client.pending and not room.view("main")["ready"]
    peer.missing=None;peer.writes.clear()
    v=await room.command({"destination":"main","refresh":True})
    assert v["ready"] and not peer.writes and v["value"]["bases"][0]==-10


async def test_main_import_preview_and_linked_input_pair(room):
    room,peer=room
    peer.values["/config/chlink/1-2"]=[1]
    v=await room.command({"destination":"main"})
    assert v["pairs"]==[(1,2)]
    v=await room.command(request(v,action="level",kind="input",target=1,db=-12,commit=True))
    assert peer.values[level_paths("main")[0]]==peer.values[level_paths("main")[1]]
    aux=await room.command({"destination":"2"})
    preview=await room.command(request(aux,action="preview-main"))
    assert preview["levels"][:2]==pytest.approx([-12,-12])
    assert peer.values[level_paths("2")[0]]==[.5]


async def test_refresh_preserves_active_gesture_and_link_change_adopts_console(room):
    room,peer=room
    v=await room.command({"destination":"main"})
    v=await room.command(request(v,action="groups",groups=[{"id":"left","name":"Left","members":[1],"icon":"auto"}]))
    v=await room.command(request(v,action="level",kind="input",target=1,db=-15))
    refreshed=await room.command({"destination":"main","refresh":True})
    assert refreshed["value"]["bases"][0]==-15 and room.rooms["main"]["dirty"]
    v=await room.command(request(v,action="level",kind="input",target=1,db=-15,commit=True))
    peer.values["/config/chlink/1-2"]=[1]
    peer.values[level_paths("main")[1]]=peer.values[level_paths("main")[0]]
    peer.writes.clear();room.suspend()
    v=await room.command({"destination":"main","refresh":True})
    assert v["ready"] and not peer.writes
    assert v["value"]["groups"][0]["members"]==[1,2]
    assert v["value"]["bases"][:2]==[-15,-15]


async def test_connection_identity_change_and_queued_write_discard(room):
    room,peer=room
    await room.command({"destination":"main"})
    client=room.client
    client.queue(level_paths('main')[0],.2)
    client.close()
    await client.open();await client.flush()
    assert not peer.writes and not client.pending
    client.close();client.expected='Test console'
    peer.values['/xinfo'][1]='Different console'
    with pytest.raises(OSError,match='different mixer'):await client.open()
    assert client.transport is None and not client.pending


async def test_unsupported_aux_routing_and_failed_recall_preserve_master(room):
    room,peer=room
    peer.values['/routing/aux/03']=[0,10]
    view=await room.command({'destination':'3'})
    assert not view['ready'] and 'routed' in view['error']
    v=await room.command({'destination':'1'})
    v=await room.command(request(v,action='save-preset',name='Original'))
    preset=v['value']['presets'][0]['id']
    v=await room.command(request(v,action='level',kind='input',target=1,db=-20,commit=True))
    p=await room.command(request(v,action='preview',id=preset))
    peer.reject=level_paths('1')[0];master=copy.deepcopy(peer.values[master_path('1')])
    with pytest.raises(StudioError,match='confirm'):
        await room.command(request(v,action='apply',token=p['token']))
    assert not room.view('1')['ready'] and peer.values[master_path('1')]==master


@pytest.mark.parametrize("dest", ["main","1","2","3","4","5","6"])
async def test_master_commit_preserves_external_cut_on_other_input(room, dest):
    control, peer = room
    v = await control.command({"destination":dest})
    first, second = level_paths(dest)[:2]
    peer.values[second] = [0.]
    v = await control.command(request(v, action="level", kind="master", target="master", db=-15, commit=True))
    assert v["actual_db"][1] == v["value"]["bases"][1] == -90
    v = await control.command(request(v, action="level", kind="input", target=1, db=-20, commit=True))
    assert v["ready"] and v["actual_db"][:2] == [-20,-90]
    assert [p for p,_ in peer.writes] == [master_path(dest),first]


@pytest.mark.parametrize("kind,target", [("input",1), ("group","pair")])
async def test_only_intended_link_or_group_members_written_after_master(room,kind,target):
    control, peer = room
    peer.values["/config/chlink/1-2"] = [1]
    v = await control.command({"destination":"main"})
    v = await control.command(request(v,action="groups",groups=[{"id":"pair","name":"Pair","members":[1,2]}]))
    peer.values[level_paths("main")[2]] = [0.]
    v = await control.command(request(v,action="level",kind="master",target="master",db=-15,commit=True))
    peer.writes.clear()
    v = await control.command(request(v,action="level",kind=kind,target=target,db=-8,commit=True))
    assert v["ready"] and v["actual_db"][2] == -90
    assert [p for p,_ in peer.writes] == level_paths("main")[:2]


async def test_master_rejects_partial_external_change_to_linked_pair(room):
    control, peer = room
    peer.values["/config/chlink/1-2"] = [1]
    v = await control.command({"destination":"main"})
    peer.values[level_paths("main")[1]] = [0.]
    with pytest.raises(StudioError):
        await control.command(request(v,action="level",kind="master",target="master",db=-12,commit=True))
    assert [p for p,_ in peer.writes] == [master_path("main")]
    assert not control.view("main")["ready"]


@pytest.mark.parametrize("event", ["first", "release", "flush", "missing"])
async def test_desk_change_never_receives_queued_gesture(room,event):
    control, peer = room
    v = await control.command({"destination":"main"})
    # Suppress the ordinary background poll to exercise the actual send boundary.
    control.task.cancel()
    await asyncio.gather(control.task,return_exceptions=True)
    if event!="first":
        await control.command(request(v,action="level",kind="input",target=1,db=-20))
    if event=="missing":
        peer.missing="/xinfo"
    else:
        peer.values["/xinfo"][1]="Replacement"
    with pytest.raises((StudioError,OSError)):
        if event=="flush":
            await control.client.flush()
        else:
            await control.command(request(v,action="level",kind="input",target=1,db=-19,commit=True))
    assert not peer.writes
    assert not control.client.pending and not control.leases.active("main")
    assert not control.view("main")["ready"] and control.epoch != v["epoch"]
    peer.missing=None
    peer.values["/xinfo"][1]=v["identity"]
    fresh=await control.command({"destination":"main"})
    assert fresh["ready"] and fresh["epoch"]!=v["epoch"]
    with pytest.raises(StudioError):
        await control.command(request(v,action="level",kind="master",target="master",db=-18,commit=True))
    assert not peer.writes


async def test_stream_of_drag_events_cannot_defer_identity_check(room):
    control,peer=room
    v=await control.command({"destination":"main"})
    await control.command(request(v,action="level",kind="input",target=1,db=-12))
    await control.client.flush()
    peer.writes.clear()
    peer.values["/xinfo"][1]="Replacement"
    for db in [-13,-14,-15,-16]:
        try:
            await control.command(request(v,action="level",kind="input",target=1,db=db))
        except (StudioError,OSError):
            break
        await asyncio.sleep(.06)
    await asyncio.sleep(.2)
    assert not peer.writes and not control.view("main")["ready"]
    assert not control.client.pending and not control.leases.active("main")


@pytest.mark.parametrize("change", ["unlink", "new-link", "split", "group-cut", "aux-cut", "aux-route"])
async def test_changed_link_group_or_route_blocks_batch_before_first_write(room, change):
    control, peer = room
    control.last_poll = time.monotonic()
    dest = "1" if change.startswith("aux") else "main"
    if change in ("unlink", "split"):
        peer.values["/config/chlink/1-2"] = [1]
    view = await control.command({"destination": dest})
    control.task.cancel()
    await asyncio.gather(control.task, return_exceptions=True)
    grouped = change in ("group-cut", "aux-cut")
    if grouped:
        view = await control.command(request(view, action="groups", groups=controls()["groups"]))
    peer.writes.clear()
    move = dict(action="level", kind="group" if grouped else "input",
                target="drums" if grouped else 1, db=-8)
    await control.command(request(view, **move))
    # External changes can arrive after enqueue, before the UDP sender runs.
    if change == "unlink":
        peer.values["/config/chlink/1-2"] = [0]
    elif change == "new-link":
        peer.values["/config/chlink/1-2"] = [1]
    elif change == "aux-route":
        peer.values["/routing/aux/01"] = [0, 10]
    second = level_paths(dest)[1]
    peer.values[second] = [0.]
    with pytest.raises(StudioError):
        await control.command(request(view, **move, commit=True))
    assert not peer.writes and peer.values[second] == [0.]
    assert not control.view(dest)["ready"] and not control.client.pending
    assert not control.leases.active(dest)
    if grouped:
        fresh = await control.command({"destination": dest, "refresh": True})
        assert fresh["ready"] and not fresh["error"] and fresh["actual_db"][1] == -90
        assert not peer.writes


async def test_group_drag_checks_last_sent_values_even_after_coalescing(room):
    control, peer = room
    view = await control.command({"destination": "main"})
    view = await control.command(request(view, action="groups", groups=controls()["groups"]))
    control.task.cancel()
    await asyncio.gather(control.task, return_exceptions=True)
    move = dict(action="level", kind="group", target="drums")
    for db in (-3, -4):
        await control.command(request(view, **move, db=db))
    await control.client.flush()
    await control.command(request(view, **move, db=-5))
    await control.client.flush()
    assert [p for p, _ in peer.writes] == level_paths("main")[:2] * 2
    peer.writes.clear()
    peer.values[level_paths("main")[1]] = [0.]
    with pytest.raises(StudioError):
        await control.command(request(view, **move, db=-6, commit=True))
    assert not peer.writes


async def test_closed_room_rejects_gesture_from_previous_connection(room):
    control, peer = room
    view = await control.command({"destination": "main"})
    await control.close()
    with pytest.raises(StudioError, match="connection changed"):
        await control.command(request(view, action="level", kind="input", target=1, db=-8, commit=True))
    assert not peer.writes and control.epoch != view["epoch"]
