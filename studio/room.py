"""Server-owned room mixes. Console changes and document history stay separate."""
import asyncio
import contextlib
import copy
import hashlib
import math
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from .console import CONTROL_TIMEOUT
from .edits import Document, EditConflict
from .gestures import Leases
from .storage import StudioError
from .room_transport import RoomTransport
from .room_library import ACTIONS as LIBRARY_ACTIONS, change_library
from .room_math import from_wire, wire, same, effective, edit, regroup, validate_groups, validate_controls, ICONS, number


def input_path(i): return f"/ch/{i:02d}" if i<=16 else "/rtn/aux"
def level_paths(destination):
    return [input_path(i)+(f"/mix/{int(destination):02d}/level" if destination!="main" else "/mix/fader") for i in range(1,18)]
def master_path(destination): return "/lr/mix/fader" if destination=="main" else f"/bus/{int(destination)}/mix/fader"
def destination(value):
    if value not in ("main","1","2","3","4","5","6"): raise StudioError("Choose Main LR or Aux 1–6",400)
    return value


class Room:
    HISTORY_TIMEOUT = 2.0

    def __init__(self, studio, factory=RoomTransport):
        self.studio=studio; self.factory=factory
        self.directory=studio.config.routing_backup.parent/"room-control"
        self.client=None; self.task=None; self.lock=asyncio.Lock(); self.leases=Leases()
        self.rooms={}; self.error=None; self.epoch=0
        self.last_poll=0; self.verified_device=None
        self.verified_model = self.last_identity = None
        self.requested = {}
        self.retry_after = self.failures = 0
        self._history_pool = self._history_job = None

    async def close(self):
        if self.task:
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError): await self.task
        self.suspend()
        if self.client: self.client.close()
        if self._history_pool is not None:
            self._history_pool.shutdown(wait=False, cancel_futures=True)
            self._history_pool = None

    def suspend(self):
        self.epoch+=1; self.leases.clear()
        if self.client: self.client.pending.clear(); self.client.epoch+=1
        for r in self.rooms.values(): r["ready"]=False

    def disconnected(self,client,reason):
        if client is self.client:
            if client.last_identity:
                self.last_identity = client.last_identity
            self.error=reason
            self.suspend()

    def console_status(self):
        status = self.studio.console.observation()
        client = self.client
        if not client:
            return status
        now = time.monotonic()
        last = client.last_identity or self.last_identity
        age = None if last is None else max(0, int((now - last) * 1000))
        status.update(last_read_age_ms=age, retry_seconds=max(0, math.ceil(self.retry_after - now)))
        if not client.transport or client.host != self.studio.console.ip or not client.device:
            status.update(state="offline" if self.error else "checking", error=self.error)
        elif age is None or age >= CONTROL_TIMEOUT * 1000:
            status.update(state="stale", error="Waiting for a fresh XR18 identity check.")
        else:
            status.update(state="online", device=client.device, error=None)
        return status

    def _fresh(self, r):
        c = self.client
        return bool(c and c.transport and c.host == self.studio.console.ip and c.device
                    and time.monotonic() - min(c.last_identity, r["read_at"]) < CONTROL_TIMEOUT)

    def _checked(self, guards):
        # Only a verified read of this destination's guards can keep a long
        # drag fresh while its lease prevents the normal polling pass.
        for r in self.rooms.values():
            if r["guards"] is guards and r["ready"] and self._fresh(r):
                r["read_at"] = time.monotonic()
                return
        raise StudioError("Room Control expired. Read the current mix before adjusting it.", 409)

    def _backoff(self):
        self.retry_after = time.monotonic() + min(30, 2 ** min(self.failures, 5))
        self.failures += 1

    async def connect(self):
        console=self.studio.console
        if not console.ip: raise StudioError("Connect the XR18 in Setup first")
        expected=console.expected or self.verified_device
        if (self.client and self.client.host == console.ip and self.client.transport
                and self.client.device == expected and time.monotonic() - self.client.last_identity < CONTROL_TIMEOUT):
            return
        if time.monotonic() < self.retry_after:
            raise StudioError(self.error or "Waiting to reconnect to the XR18.", 503)
        if self.client:
            self.suspend()
            self.client.close()
        self.client=self.factory(console.ip,expected)
        self.client.model = self.verified_model
        self.client.on_invalid=self.disconnected
        self.client.on_checked = self._checked
        if not self.task or self.task.done(): self.task=asyncio.create_task(self.poll())
        try:
            await self.client.open()
            console.online(self.client.device)
        except OSError as error:
            self.error = str(error)
            self.client.close()
            self._backoff()
            raise StudioError(self.error) from error
        self.verified_device=self.client.device
        self.verified_model = self.client.model
        self.last_identity = self.client.last_identity
        self.rooms={}; self.error=None

    def document(self,dest,default=None):
        key=hashlib.sha256(self.client.device.encode()).hexdigest()[:24]
        return Document(self.directory/f"{key}-{dest}.json",default or {})

    async def snapshot_room(self,dest):
        old=self.rooms.get(dest)
        # A browser refresh cannot erase a gesture owned by another browser.
        if old and old.get("dirty") and old.get("ready"):
            if self.leases.active(dest): return old
            await self.verify(dest,old)
            await self.save_async(old,"Complete interrupted room gesture")
        c=self.client
        levels=level_paths(dest)
        links=[f"/config/chlink/{i}-{i+1}" for i in range(1,16,2)]
        paths=levels+[master_path(dest),"/config/linkcfg/fdrmute"]+links
        paths += [input_path(i)+suffix for i in range(1,18) for suffix in ("/config/name","/config/color")]
        paths += [f"/bus/{i}/config/name" for i in range(1,7)]
        if dest!="main":
            a=(int(dest)-1)//2*2+1
            paths += [f"/config/buslink/{a}-{a+1}",f"/routing/aux/{int(dest):02d}"]
        guards=[p for p in paths if p.startswith("/config/") or p.startswith("/routing/")]
        try:
            raw=await c.read(paths)
        except OSError as error:
            self.disconnected(c, str(error))
            c.close()
            self._backoff()
            raise
        read_at = time.monotonic()
        actual=[number(raw[p][0],0,1) for p in levels]
        pairs=[(i,i+1) for i in range(1,16,2) if raw[links[(i-1)//2]][0]==1 and raw["/config/linkcfg/fdrmute"][0]==1] if dest=="main" else []
        problem=None
        if dest!="main":
            routing=raw[f"/routing/aux/{int(dest):02d}"]
            if raw[f"/config/buslink/{a}-{a+1}"][0]!=0: problem="This Aux is stereo linked. Use an unlinked mono Aux in Room Control."
            elif len(routing)<2 or routing[:2]!=[25+int(dest),10]: problem="This Aux output is not routed from its bus post-fader. Review routing in X AIR."
        names=[str(raw[input_path(i)+"/config/name"][0]).strip()[:80] or (f"Input {i}" if i<=16 else "Aux 17/18") for i in range(1,18)]
        colors=[raw[input_path(i)+"/config/color"][0] for i in range(1,18)]
        labels={"main":"Main LR",**{str(i):str(raw[f"/bus/{i}/config/name"][0]).strip() or f"Aux {i}" for i in range(1,7)}}
        old=self.rooms.get(dest)
        if old and old.get("dirty") and old.get("ready"):
            value=old["value"]; doc=old["doc"]; history=old["history"]
        else:
            initial={"bases":[from_wire(v) for v in actual],"groups":[],"gains":{},"icons":{},"presets":[]}
            doc=self.document(dest,initial)
            history=await self._history(doc,doc.read)
            value=history["value"]
            if not value:
                value={"bases":[from_wire(v) for v in actual],"groups":[],"gains":{},"icons":{},"presets":[]}
            else:
                validate_controls(value)
                # X AIR may have linked channels since this document was saved.
                # Adopt its current faders and join the pair's membership, without
                # sending levels or discarding the other saved groups.
                reconciled=copy.deepcopy(value)
                for a,b in pairs:
                    left=next((g["id"] for g in reconciled["groups"] if a in g["members"]),None)
                    for g in reconciled["groups"]:
                        g["members"]=[i for i in g["members"] if i!=b]
                        if g["id"]==left: g["members"].append(b)
                reconciled["groups"]=[g for g in reconciled["groups"] if g["members"]]
                linked_changed=reconciled["groups"]!=value["groups"] or any(abs(value["bases"][a-1]-value["bases"][b-1])>.1 for a,b in pairs)
                if linked_changed:
                    value=regroup(reconciled,reconciled["groups"],pairs)
                wanted=[wire(v,dest!="main") for v in effective(value)]
                if linked_changed or not same(actual,wanted):
                    # Reading external state never writes audio back to the console.
                    value={**value,"bases":[from_wire(v) for v in actual],"gains":{},"restore_gains":{}}
                    updated = {"doc": doc, "history": history, "value": value}
                    await self.save_async(updated,"Read current console levels")
                    history = updated["history"]
                if any(abs(value["bases"][a-1]-value["bases"][b-1])>.1 for a,b in pairs):
                    problem="Linked input faders differ. Match the linked pair in X AIR, then read console again."
        self.rooms[dest]={"value":value,"history":history,"doc":doc,"actual":actual,"master":from_wire(number(raw[master_path(dest)][0],0,1)),
                          "names":names,"colors":colors,"labels":labels,"pairs":pairs,"ready":not problem,"error":problem,
                          "touch":time.monotonic(),"read_at":read_at,"full_at":read_at,"dirty":False,"candidate":None,"guards":{p:raw[p] for p in guards}}
        self.retry_after = self.failures = 0
        if old and old.get("preview") and old["history"]["revision"]==history["revision"]:
            self.rooms[dest]["preview"]=old["preview"]
        return self.rooms[dest]

    def view(self,dest):
        r=self.rooms.get(dest)
        if not r: return {"destination":dest,"ready":False,"read_age_ms":None,"error":self.error or "Reading console…"}
        c=self.client
        return {**r["history"],"value":copy.deepcopy(r["value"]),"destination":dest,"identity":c.device,"epoch":self.epoch,
                **self._readiness(r), "error":r["error"] or self.error,
                "names":r["names"],"colors":r["colors"],"labels":r["labels"],"pairs":r["pairs"],"master_db":r["master"],
                "actual_db":[from_wire(v) for v in r["actual"]],"meters":c.meters if time.monotonic()-c.meter_at<2 else [0.]*17,
                "editing":self.leases.active(dest)}

    def _readiness(self, r):
        return {"ready": r["ready"] and self._fresh(r) and self.studio.state not in ("routing","maintenance","backing-up"),
                "read_age_ms": max(0, int((time.monotonic() - r["read_at"]) * 1000))}

    def brief(self):
        return {d:{"revision":r["history"]["revision"],**self._readiness(r),"epoch":self.epoch} for d,r in self.rooms.items()}

    def meter_frame(self):
        # Read the latest UDP sample without taking a control/readback lock.
        # Identity and epoch prevent a reconnect from displaying another desk's data.
        c=self.client
        if not c: return None
        fresh=bool(c.transport and c.device and c.meter_at and time.monotonic()-c.meter_at<1)
        return {"type":"room-meters","identity":c.device,"epoch":self.epoch,
                "sequence":c.meter_sequence,"fresh":fresh,"levels":c.meters if fresh else [0.]*17}

    def require(self,dest,payload):
        r=self.rooms[dest]
        if not r["ready"] or not self._fresh(r) or self.studio.state in ("routing","maintenance","backing-up"): raise StudioError(r["error"] or "Wait for a fresh console read")
        if payload.get("identity")!=self.client.device or payload.get("epoch")!=self.epoch: raise StudioError("Console connection changed. Reload Room Control.",409)
        self.leases.claim(dest,payload,r["history"]["revision"])
        return r

    def targets(self,dest,r,*,before=None):
        wanted=[wire(v,dest!="main") for v in effective(r["value"])]
        # A fader gesture owns only the differences produced by that edit.
        # Never resend a retained base just because a different strip moved.
        previous = ([wire(v, dest!="main") for v in effective(before)]
                    if before is not None else r.get("targets", r["actual"]))
        paths = level_paths(dest)
        sent = r.setdefault("sent", dict(zip(paths, r["actual"])))
        for path,a,b in zip(paths,previous,wanted):
            if abs(a-b)>1e-7:
                self.client.queue(path, b, guards=r["guards"], sent=sent)
        r["targets"]=wanted

    def invalidate_edit(self,dest,r):
        # A failed gesture must never be replayed over an external console edit.
        # The next read adopts actual levels and makes the destination usable again.
        r["ready"]=False; r["dirty"]=False; r["candidate"]=None
        r.pop("targets",None); r.pop("preview",None); r.pop("sent",None)
        self.client.pending.clear(); self.leases.release(dest)

    async def verify(self,dest,r,*,master_only=False):
        try:
            await self._verify(dest,r,master_only)
        except (OSError,StudioError,ValueError,KeyError,IndexError):
            self.invalidate_edit(dest,r)
            raise

    async def _verify(self,dest,r,master_only):
        epoch=self.epoch
        await self.client.flush()
        paths=level_paths(dest)
        for _ in range(2):
            values=await self.client.read(paths+list(r["guards"]))
            if any(values[p]!=v for p,v in r["guards"].items()):
                r["ready"]=False; self.client.pending.clear()
                raise StudioError("Console links or routing changed. Read console again.",409)
            actual=[number(values[p][0],0,1) for p in paths]
            if epoch!=self.epoch: raise StudioError("Console routing changed during the edit",409)
            if not master_only and not same(actual,r.get("targets",actual)):
                r["ready"]=False;r["dirty"]=False;self.client.pending.clear()
                raise StudioError("XR18 did not confirm all room levels. Reload to read its current mix.")
            await asyncio.sleep(.05)
        await self.client.verify_identity()
        r["read_at"] = time.monotonic()
        if master_only:
            # A master write owns no inputs. Adopt independent external moves
            # without guessing how to undo a group trim or a split stereo pair.
            value = r["value"]
            wanted = [wire(db, dest != "main") for db in effective(value)]
            changed = [i for i,(a,b) in enumerate(zip(actual,wanted)) if not same([a],[b])]
            if changed:
                bases = list(value["bases"])
                for i in changed:
                    group = next((g["id"] for g in value["groups"] if i+1 in g["members"]), "ungrouped")
                    if value["gains"].get(group,0):
                        raise StudioError("A grouped input changed at the console. Read the mix again.",409)
                    bases[i] = from_wire(actual[i])
                if any(abs(bases[a-1]-bases[b-1]) > .1 for a,b in r["pairs"]):
                    raise StudioError("Linked inputs changed at the console. Read the mix again.",409)
                r["value"] = {**value,"bases":bases}
                r["dirty"] = True
                r["candidate"] = None
            r.pop("targets",None)
        r.pop("sent",None)
        r["actual"]=actual

    async def _history(self, doc, operation, *args):
        """One outstanding disk job, including after timeout or cancellation."""
        if self._history_job is not None:
            raise StudioError("Room history storage is busy. Read the mix again shortly.", 503)
        if self._history_pool is None:
            self._history_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="room-history")
        epoch = self.epoch
        job = asyncio.get_running_loop().run_in_executor(self._history_pool, operation, *args)
        self._history_job = job
        job.add_done_callback(self._history_done)
        try:
            # wait() leaves an in-flight filesystem operation running. Its slot
            # stays occupied until the worker actually exits, even on cancellation.
            done, _ = await asyncio.wait({job}, timeout=self.HISTORY_TIMEOUT)
            if not done:
                raise StudioError("Room history timed out. Changes may have reached disk. Read the mix again.", 503)
            result = job.result()
            if epoch != self.epoch:
                raise StudioError("Console connection changed. Read the mix again.")
            return result
        except BaseException:
            for dest, current in self.rooms.items():
                if current["doc"].path == doc.path:
                    self.invalidate_edit(dest, current)
            raise

    def _history_done(self, job):
        self._history_job = None
        if not job.cancelled():
            job.exception()  # Observe failures even if the original request is gone.

    def save(self, r, label, action="save"):
        self.directory.mkdir(parents=True, exist_ok=True)
        r["history"] = r["doc"].change(r["history"]["revision"], r["value"], label=label, action=action)
        r["dirty"] = False

    async def save_async(self, r, label, *, value=None, action="save"):
        # Never let a worker publish a late revision directly into the live room.
        pending = {"doc": r["doc"], "history": r["history"], "value": r["value"] if value is None else value}
        await self._history(r["doc"], self.save, pending, label, action)
        r["history"] = pending["history"]
        r["value"] = pending["history"]["value"]
        r["dirty"] = False

    async def command(self,payload):
        dest=destination(payload.get("destination","main")); action=payload.get("action","get")
        if self._history_job is not None:
            raise StudioError("Room history storage is busy. Read the mix again shortly.", 503)
        # The USB transaction holds the room lock through restoration. Reply to
        # browser reads immediately instead of queueing stale controls behind it.
        if self.studio.usb_audio.active or self.studio.state == "maintenance" or (self.studio.click_return.active and not self.studio.song_running and self.studio.state not in ('playing','paused')):
            message = "Use Return Live to restore the Aux click return." if self.studio.click_return.active else "Wait for USB audio checking or maintenance to finish."
            if action == "get": return {**self.view(dest), "ready":False, "error":message}
            raise StudioError(message)
        async with self.lock:
            if self.studio.stereo_return.active or self.studio.usb_audio.active or (self.studio.click_return.active and not self.studio.song_running and self.studio.state not in ('playing','paused')) or self.studio.state in ("routing", "maintenance"):
                message = "Wait for USB audio checking or maintenance to finish, or stop stereo playback before editing the console."
                if action == "get":
                    return {**self.view(dest), "ready":False, "error":message}
                raise StudioError(message)
            if action == "get":
                self.requested[dest] = time.monotonic()
            current = self.rooms.get(dest)
            if current and current["ready"] and not self._fresh(current):
                self.suspend()
            if action != "get" and (not current or not current["ready"] or payload.get("epoch") != self.epoch):
                raise StudioError("Console connection changed. Reload Room Control.", 409)
            await self.connect()
            if dest not in self.rooms or (action=="get" and (payload.get("refresh") or not self.rooms[dest]["ready"])):
                await self.snapshot_room(dest)
            r=self.rooms[dest]; r["touch"]=time.monotonic()
            if action=="get": return self.view(dest)
            if r["dirty"] and not self.leases.active(dest):
                await self.verify(dest,r); await self.save_async(r,"Complete interrupted room gesture")
            # Capture fresh console levels, including external X AIR adjustments.
            # A changed revision asks the browser to review and retry the save.
            if action in ("save-preset", "update-preset") and not self.leases.active(dest):
                r=await self.snapshot_room(dest)
            if action=="level" and (not self.leases.active(dest) or payload.get("commit")):
                await self.client.verify_identity()
            r=self.require(dest,payload)
            if action=="level":
                if payload.get("kind")=="master":
                    r["master"]=number(payload.get("db"),-90,10)
                    self.client.queue(master_path(dest),wire(r["master"],False),guards=r["guards"])
                else:
                    before = r["value"]
                    r["value"]=edit(before,payload.get("kind"),payload.get("target"),payload.get("db"),r["pairs"])
                    r["dirty"]=True; self.targets(dest,r,before=before)
                if payload.get("commit"):
                    await self.verify(dest,r,master_only=payload.get("kind")=="master" and not r["dirty"])
                    try:
                        raw=await self.client.read([master_path(dest)])
                        actual=from_wire(raw[master_path(dest)][0])
                        if abs(wire(actual,False)-wire(r["master"],False))>.0015:
                            raise StudioError("XR18 did not confirm the output master")
                    except (OSError,StudioError,ValueError,KeyError,IndexError):
                        self.invalidate_edit(dest,r)
                        raise
                    r["master"]=actual
                    if r["dirty"]: await self.save_async(r,"Adjust room level")
                    self.leases.release(dest)
            elif action=="groups":
                groups=validate_groups(payload.get("groups"),r["pairs"])
                prior={g["id"]:g for g in r["value"]["groups"]}
                if len(groups)==len(prior) and all(prior.get(g["id"])==g for g in groups):
                    # Strip order is document metadata. Preserve every audible
                    # layer exactly, and never resend faders for a layout edit.
                    if groups!=r["value"]["groups"]:
                        r["value"]={**r["value"],"groups":groups}
                        await self.save_async(r,"Reorder input groups")
                else:
                    r["value"]=regroup(r["value"],groups,r["pairs"])
                    r["dirty"]=True; self.targets(dest,r)
                    await self.verify(dest,r); await self.save_async(r,"Edit input groups")
                self.leases.release(dest)
            elif action=="icons":
                value={**r["value"],"icons":payload.get("icons")}
                r["value"]=validate_controls(value,r["pairs"])
                await self.save_async(r,"Change input pictures"); self.leases.release(dest)
            elif action in LIBRARY_ACTIONS:
                try:
                    value=change_library(r["value"],r["names"],payload)
                    label=action.replace("-"," ").replace("preset","scene").capitalize()
                    await self.save_async(r,label,value=value)
                finally:
                    self.leases.release(dest)
            elif action in ("preview","preview-main","preview-undo","preview-redo"):
                if action=="preview-main":
                    if dest=="main": raise StudioError("Choose an Aux to copy Main levels")
                    values=await self.client.read(level_paths("main"))
                    controls={**r["value"],"bases":[from_wire(values[p][0]) for p in level_paths("main")],"gains":{},"restore_gains":{}}
                    name="Main input faders"; names=r["names"]
                elif action in ("preview-undo","preview-redo"):
                    state=await self._history(r["doc"],r["doc"].state)
                    cursor=state["cursor"]+(-1 if action=="preview-undo" else 1)
                    if not 0<=cursor<len(state["entries"]): raise StudioError("No further history")
                    controls=state["entries"][cursor]["value"]; name=action.removeprefix("preview-").title(); names=r["names"]
                else:
                    p=next((p for p in r["value"]["presets"] if p["id"]==payload.get("id")),None)
                    if not p: raise StudioError("Saved mix no longer exists",404)
                    controls=p["controls"]; name=p["name"]; names=p["names"]
                controls=validate_controls(controls,r["pairs"])
                token=uuid4().hex
                r["preview"]={"token":token,"revision":r["history"]["revision"],"controls":controls,"epoch":self.epoch,"action":action,"expires":time.monotonic()+120}
                self.leases.release(dest)
                return {"token":token,"name":name,"names":names,"levels":effective(controls),"current":r["names"],"before":[from_wire(v) for v in r["actual"]]}
            elif action=="apply":
                p=r.get("preview")
                if not p or p["token"]!=payload.get("token") or p["revision"]!=r["history"]["revision"] or p["epoch"]!=self.epoch or p["expires"]<time.monotonic(): raise EditConflict()
                before=copy.deepcopy(r["value"])
                r["value"]={**p["controls"],"presets":r["value"]["presets"],"scenarios":r["value"].get("scenarios",[])}
                self.targets(dest,r)
                try: await self.verify(dest,r)
                except BaseException:
                    r["value"]=before; r["ready"]=False
                    raise
                if p["action"] in ("preview-undo","preview-redo"):
                    await self.save_async(r,"Edit",action=p["action"].removeprefix("preview-"))
                else: await self.save_async(r,"Apply saved room mix")
                r.pop("preview",None); self.leases.release(dest)
            else: raise StudioError("Unknown Room Control action",400)
            return self.view(dest)

    async def poll(self):
        while True:
            await asyncio.sleep(.03)
            # Routing and the USB check own the queue until suspend(). During
            # Stop the final guarded read can span several poll intervals.
            usb_check = self.studio.usb_check_task
            if self.studio.state == "routing" or (self.studio.state == "maintenance" and usb_check and not usb_check.done()):
                continue
            if self.studio.stereo_return.active or (self.studio.click_return.active and not self.studio.song_running and self.studio.state not in ('playing','paused')) or self.studio.state in ("maintenance","backing-up"):
                self.client.pending.clear(); continue
            try:
                client=self.client
                now = time.monotonic()
                if not client.transport or not client.device or client.host != self.studio.console.ip or now - client.last_identity >= CONTROL_TIMEOUT:
                    if self.lock.locked() or self._history_job is not None or now < self.retry_after: continue
                    active = [d for d, touched in self.requested.items() if now - touched <= 120]
                    # Keep checking identity after destination polling lapses.
                    # An idle browser will get fresh levels on its next read.
                    async with self.lock:
                        await self.connect()
                        client = self.client
                        if not active:
                            self.retry_after = self.failures = 0
                        for dest in active:
                            await self.snapshot_room(dest)
                    continue
                client.subscribe()
                await client.flush()
                if now-client.last_identity>1:
                    await client.verify_identity()
                if client is not self.client: continue
                if self.lock.locked() or self._history_job is not None: continue
                if now-self.last_poll<1 or now-self.client.last_write<.6: continue
                self.last_poll=now
                async with self.lock:
                    if self.studio.stereo_return.active or (self.studio.click_return.active and not self.studio.song_running and self.studio.state not in ('playing','paused')) or self.studio.state == "routing": continue
                    for dest,r in list(self.rooms.items()):
                        if now-r["touch"]>120 or self.leases.active(dest): continue
                        if r["ready"] and not self._fresh(r):
                            self.suspend()
                        if not r["ready"] or (now-r["full_at"]>10 and not r["dirty"] and r["candidate"] is None):
                            await self.snapshot_room(dest); continue
                        if r["dirty"]:
                            await self.verify(dest,r); await self.save_async(r,"Complete interrupted room gesture")
                        paths=level_paths(dest)+[master_path(dest)]
                        raw=await self.client.read(paths+list(r["guards"]))
                        if any(raw[p]!=v for p,v in r["guards"].items()):
                            r["ready"]=False; self.client.pending.clear(); self.leases.release(dest)
                            continue
                        r["read_at"] = time.monotonic()
                        actual=[number(raw[p][0],0,1) for p in paths[:-1]]
                        r["master"]=from_wire(raw[paths[-1]][0])
                        expected=[wire(v,dest!="main") for v in effective(r["value"])]
                        if not same(actual,expected):
                            if r["candidate"] is not None and same(r["candidate"],actual):
                                r["value"]={**r["value"],"bases":[from_wire(v) for v in actual],"gains":{},"restore_gains":{}}
                                r["actual"]=actual; r.pop("targets",None)
                                await self.save_async(r,"Read external console adjustment"); r["candidate"]=None
                            else: r["candidate"]=actual
                        else: r["actual"]=actual; r["candidate"]=None
            except (OSError,StudioError,ValueError,KeyError,IndexError) as error:
                if client is not self.client: continue
                if client.transport:
                    self.disconnected(client,str(error))
                    client.close()
                continue
