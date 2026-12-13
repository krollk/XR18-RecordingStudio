"""One-pass exports of the console's actual post-fader Main LR return."""
import asyncio
import copy
import json
import math
import os
import re
from uuid import uuid4
from .edits import annotations_document, annotation_view
from .main_lr_routing import MainLrRouting
from .library import verify_playback_tracks
from .routing import live_inputs
from .storage import StudioError, atomic_json, read_json, sync_dir, track_filename, utcnow

ID = re.compile(r'^[a-f0-9]{32}$')


def section(manifest, annotations, payload):
    if payload.get('annotations_revision') != annotations['revision']:
        raise StudioError('Soundcheck sections changed. Reopen the export to read the selected section.',409)
    chosen = payload.get('section')
    if not isinstance(chosen,dict): raise StudioError('Select a Soundcheck section first',400)
    duration = manifest['frames']/manifest['sample_rate']
    kind = chosen.get('kind')
    if kind == 'whole':
        name,start,end = 'Whole take',0,duration
    elif kind == 'marker':
        index = chosen.get('index')
        marks = annotations['markers']
        if type(index) is not int or not 0<=index<len(marks): raise StudioError('Soundcheck section no longer exists',409)
        mark = marks[index]
        if 'end_seconds' not in mark: raise StudioError('Choose a section with a start and end, rather than a point marker.',400)
        name,start,end = mark['name'],mark['seconds'],mark['end_seconds']
        if chosen.get('start') != start or chosen.get('end') != end:
            raise StudioError('Selected section boundaries changed. Select it again in Soundcheck.',409)
    elif kind == 'custom':
        name,start,end = 'Custom section',chosen.get('start'),chosen.get('end')
    else: raise StudioError('Select a Soundcheck section first',400)
    if any(type(v) not in (int,float) or not math.isfinite(v) for v in (start,end)) or not 0<=start<end<=duration or end-start<.05:
        raise StudioError('Choose a section of at least 50 milliseconds inside the take.',400)
    first,last = round(start*manifest['sample_rate']),round(end*manifest['sample_rate'])
    return {'kind':kind,'name':str(name)[:120],'start':start,'end':end,'start_frame':first,'end_frame':last}


class RoomExports:
    def __init__(self,studio):
        self.studio = studio
        self.routing = MainLrRouting(studio.config.routing_backup.with_name('main-lr-export-routing.json'))
        self.status = {'state':'idle'}
        self.task = None
        self.process = None
        self.cancelled = False
        self.owner_path = studio.config.routing_backup.with_name('main-lr-export-owner.json')

    @property
    def active(self):
        return bool(self.task and not self.task.done())

    async def recover(self):
        if self.routing.active:
            await asyncio.to_thread(self.routing.restore,self.studio.console.ip,self.studio.console.expected)
        if not self.active and self.owner_path.exists():
            owner = read_json(self.owner_path)
            if owner:
                if not isinstance(owner,dict) or not isinstance(owner.get('id'),str) or not ID.fullmatch(owner['id']):
                    raise StudioError('Invalid unfinished Main LR export owner')
                self.studio.storage.check()
                pending = self.root(owner['session'],owner['take'],{'generation':owner['generation']})/('.pending-'+owner['id'])
                self.studio.storage.cleanup(self.studio.storage.safe(pending))
                atomic_json(self.owner_path,None)

    def root(self,session,take,manifest=None):
        return self.studio.storage.safe(self.studio.storage.generation(session,take,manifest)/'room-exports')

    def listing(self,payload):
        session,take = payload.get('session'),payload.get('take')
        manifest = self.studio.storage.manifest(session,take)
        if payload.get('generation') != manifest['generation']: raise StudioError('Take changed. Choose it again.',409)
        root = self.root(session,take,manifest)
        result = []
        if root.is_dir():
            for path in root.iterdir():
                if not ID.fullmatch(path.name): continue
                meta = self.studio.storage.safe(path/'export.json')
                if meta.is_file(): result.append({**read_json(meta),'session':session,'take':take})
        return {'exports':sorted(result,key=lambda e:e['created_at'],reverse=True),'status':copy.deepcopy(self.status)}

    def download(self,session,take,generation,identifier,filename):
        if not ID.fullmatch(identifier) or filename not in ('main-lr.wav','main-lr.mp3'):
            raise StudioError('Export not found',404)
        # Validate the generation and path. Exports share their take generation's
        # lifetime; a pinned download can finish while an overwrite retires it.
        directory = self.root(session,take,{'generation':generation})/identifier
        meta = self.studio.storage.safe(directory/'export.json')
        if not meta.is_file(): raise StudioError('Export not found',404)
        value = read_json(meta)
        if value.get('generation') != generation: raise StudioError('Export generation differs',409)
        path = self.studio.storage.safe(directory/filename)
        if not path.is_file(): raise StudioError('Export file is unavailable',404)
        return path,{**value,'session':session,'take':take}

    async def cancel(self,identifier=None):
        if identifier and identifier != self.status.get('id'): raise StudioError('Another export is active',409)
        self.cancelled = True
        if self.process and self.process.returncode is None:
            try: self.process.terminate()
            except ProcessLookupError: pass
        if self.active: await asyncio.shield(self.task)
        return copy.deepcopy(self.status)

    async def start(self,payload):
        s = self.studio
        if payload.get('confirmed') is not True: raise StudioError('Confirm replaying the selected section through Main LR.',400)
        if self.active or self.routing.active: raise StudioError('Finish or recover the previous Main LR export first.')
        async with s.mixer_lock,s.lock,s.room.lock:
            s._require_routing_resolved()
            selected = {'session':payload.get('session'),'take':payload.get('take')}
            manifest = s.storage.manifest(**selected)
            if payload.get('generation') != manifest['generation']: raise StudioError('Take changed. Choose it again.',409)
            directory = s.storage.generation(**selected,manifest=manifest)
            annotations = annotation_view(annotations_document(s.storage,directory))
            chosen = section(manifest,annotations,payload)
            if s.state not in ('idle','playing','paused'): raise StudioError('Finish recording or maintenance before exporting.')
            if s.state in ('playing','paused') and (s.playback_mode!='multitrack' or s.loaded!=selected or s.playback_generation!=manifest['generation']):
                raise StudioError('Stop the other take or playback mode before exporting.')
            if s.render_request or (s.render_task and not s.render_task.done()) or s.usb_audio.active or s.stereo_return.active:
                raise StudioError('Finish rendering, stereo playback or USB checking before exporting.')
            if not s.console.ip: raise StudioError('Connect the XR18 before exporting Main LR.')
            await s.room.connect()
            if payload.get('identity')!=s.room.client.device or payload.get('epoch')!=s.room.epoch:
                raise StudioError('Console connection changed. Read Room Control again.',409)
            await asyncio.to_thread(self.routing.preflight,s.console.ip,s.console.expected)
            for dest,r in s.room.rooms.items():
                if s.room.leases.active(dest): raise StudioError('Finish the current room adjustment before exporting.')
                if r.get('dirty'):
                    await s.room.verify(dest,r);await s.room.save_async(r,'Complete room adjustment before export')
            try: requested_live = live_inputs(payload.get('live_inputs',[]))
            except ValueError as error: raise StudioError(str(error),400) from error
            existing = bool(s.loaded==selected and s.playback_generation==manifest['generation'] and s.playback_mode=='multitrack' and s._live_candidate())
            if existing: requested_live = list(s.live_inputs)
            tracks = [{'input':c['input'],'path':str(s.storage.safe(directory/track_filename(c)))}
                      for c in manifest['channels'] if c['input'] not in requested_live]
            if not tracks: raise StudioError('Keep at least one recorded input in this Soundcheck export.')
            await asyncio.to_thread(verify_playback_tracks, tracks, manifest)
            s.storage.check(s.config.reserve_bytes+(chosen['end_frame']-chosen['start_frame'])*16+manifest['sample_rate']*24)
            root = self.root(**selected,manifest=manifest);root.mkdir(exist_ok=True)
            identifier = uuid4().hex
            pending = s.storage.safe(root/('.pending-'+identifier));pending.mkdir()
            try: atomic_json(self.owner_path,{'id':identifier,**selected,'generation':manifest['generation']})
            except BaseException:
                s.storage.cleanup(pending)
                raise
            s.storage.pin(directory)
            self.cancelled = False
            self.status = {'state':'preparing','id':identifier,**selected,'generation':manifest['generation'],
                           'section':chosen,'frames':0,'total_frames':chosen['end_frame']-chosen['start_frame']}
            # All preflight validation is complete before stopping playback or
            # changing routing. The background transaction owns cleanup from here.
            previous_state = s.state
            s.state = 'exporting'
            self.task = asyncio.create_task(self._run(selected,manifest,chosen,tracks,requested_live,directory,pending,root,identifier,existing,previous_state))
            return copy.deepcopy(self.status)

    async def _run(self,selected,manifest,chosen,tracks,requested_live,directory,pending,root,identifier,existing,previous_state):
        s = self.studio
        result = None
        problem = None
        transport_stopped = False
        stderr_task = None
        try:
            async with s.mixer_lock,s.lock,s.room.lock:
                if self.cancelled: raise StudioError('Export cancelled')
                await asyncio.to_thread(self.routing.prepare,s.console.ip,s.console.expected,False)
                await s.engine.call('stop')
                transport_stopped = True
                s.room.suspend()
                previous_live = s.live_inputs
                s.live_inputs = requested_live
                try:
                    if not existing: await s._set_routing_locked('playback',dispatch=False,exporting=True)
                except BaseException:
                    s.live_inputs = previous_live
                    raise
                await asyncio.to_thread(self.routing.enable,s.console.ip,s.console.expected)
                s.loaded = selected;s.playback_generation = manifest['generation'];s.playback_mode = 'multitrack'
                s.playback_loop = {'enabled':chosen['kind']!='whole','start':chosen['start'],'end':chosen['end']}
            if self.cancelled: raise StudioError('Export cancelled')
            job = {'rate':manifest['sample_rate'],'frames':manifest['frames'],
                   'start_frame':chosen['start_frame'],'end_frame':chosen['end_frame'],
                   'tracks':tracks,'output':str(pending/'main-lr.wav'),'device':s.config.device,
                   'reserve_bytes':s.config.reserve_bytes,'simulate':bool(s.engine_status.get('simulated'))}
            atomic_json(pending/'job.json',job)
            self.process = await asyncio.create_subprocess_exec(s.config.engine,'--print-main-lr',str(pending/'job.json'),
                stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
            stderr_task = asyncio.create_task(self.process.stderr.read())
            self.status = {**self.status,'state':'capturing','simulated':job['simulate']}
            deadline = asyncio.get_running_loop().time()+chosen['end']-chosen['start']+20
            checked = 0
            while True:
                line = await asyncio.wait_for(self.process.stdout.readline(),max(.1,deadline-asyncio.get_running_loop().time()))
                if not line: break
                value = json.loads(line)
                if value.get('type')=='complete': result = value
                elif value.get('type')=='progress': self.status = {**self.status,'frames':value['frames']}
                now = asyncio.get_running_loop().time()
                if now-checked>1:
                    await asyncio.to_thread(self.routing.verify,s.console.ip,s.console.expected);checked=now
                s.storage.check(s.config.reserve_bytes)
            await asyncio.wait_for(self.process.wait(),max(.1,deadline-asyncio.get_running_loop().time()))
            message = (await stderr_task).decode(errors='replace').strip()
            if self.cancelled: raise StudioError('Export cancelled')
            if self.process.returncode or not result or result.get('frames') != chosen['end_frame']-chosen['start_frame']:
                raise StudioError(message[-1000:] or 'Main LR capture did not complete')
            await asyncio.to_thread(self.routing.verify,s.console.ip,s.console.expected)
            self.status = {**self.status,'state':'finalising'}
        except (Exception,asyncio.CancelledError) as error:
            problem = str(error) or 'Export interrupted'
        finally:
            if self.process and self.process.returncode is None:
                try: self.process.terminate()
                except ProcessLookupError: pass
                try: await asyncio.wait_for(self.process.wait(),3)
                except asyncio.TimeoutError:
                    self.process.kill();await self.process.wait()
            if stderr_task: await stderr_task
            try:
                async with s.mixer_lock,s.lock,s.room.lock:
                    await asyncio.to_thread(self.routing.restore,s.console.ip,s.console.expected)
                    s.room.suspend()
            except (OSError,ValueError,StudioError) as error:
                problem = f'USB routing restoration is unconfirmed: {error}. Use Return Live.'
            self.process = None
        try:
            if problem: raise StudioError(problem)
            if self.cancelled: raise StudioError('Export cancelled')
            self.process = await asyncio.create_subprocess_exec('ffmpeg','-nostdin','-v','error','-y','-i',str(pending/'main-lr.wav'),
                '-codec:a','libmp3lame','-b:a','192k',str(pending/'main-lr.mp3'),stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
            _,errors = await self.process.communicate()
            if self.cancelled: raise StudioError('Export cancelled')
            if self.process.returncode: raise StudioError(errors.decode(errors='replace')[-1000:] or 'MP3 encoding failed')
            def sync_mp3():
                with (pending/'main-lr.mp3').open('rb') as audio: os.fsync(audio.fileno())
            await asyncio.to_thread(sync_mp3)
            metadata = {'id':identifier,**selected,'generation':manifest['generation'],'section':chosen,
                        'created_at':utcnow(),'console_device':s.room.client.device,'source':'Main LR post-fader',
                        **{k:v for k,v in result.items() if k!='type'}}
            atomic_json(pending/'export.json',metadata)
            (pending/'job.json').unlink(missing_ok=True)
            pending.rename(root/identifier);sync_dir(root)
            self.status = {**self.status,'state':'complete','export':metadata,'frames':metadata['frames']}
        except (Exception,asyncio.CancelledError) as error:
            self.status = {**self.status,'state':'cancelled' if self.cancelled and not self.routing.active else 'error','error':str(error)}
        finally:
            if self.process and self.process.returncode is None:
                self.process.kill();await self.process.wait()
            self.process = None
            async with s.lock:
                s.state = 'idle' if transport_stopped else previous_state
                s.storage.unpin(directory)
                try:
                    if pending.exists(): s.storage.cleanup(pending)
                    atomic_json(self.owner_path,None)
                except (OSError,ValueError,StudioError) as error:
                    self.status = {**self.status,'state':'error','error':f'Export cleanup needs recovery: {error}'}
