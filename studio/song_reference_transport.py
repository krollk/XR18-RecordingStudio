"""Reference editing transport using the native, buffered WAV playback path."""
import asyncio
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path
import copy
import contextlib
import json
import math
import time
from uuid import uuid4
from .storage import StudioError
from .song_reference_store import ReferenceStore
from . import reference_alignment as alignment
from . import reference_verification as verification
from . import reference_waveform


def native_audio(source, plan, padding):
    if isinstance(source, tuple):
        tracks = [{'path': str(path), 'outputs': [index * 2 + 1, index * 2 + 2]}
                  for index, path in enumerate(source)]
    else:
        tracks = [{'path': str(source), 'outputs': list(range(1, 13)) if plan.get('stem_sources') else [17, 18]}]
    return {'tracks': tracks, **({'reference_padding_frames': padding} if padding else {})}


@dataclass
class PreparedReference:
    path: Path | tuple
    frames: int
    mapping: dict
    plan: dict
    saved: dict
    revision: str | None
    padding: int
    count_in: dict | None
    source: tuple
    virtual_padding: bool
    rate: int
    warnings: list

    def files(self):
        paths = []
        for source in (self.path, self.source[0]):
            paths.extend(source if isinstance(source, tuple) else (source,))
        paths.extend(cue['path'] for cue in self.plan['cues'])
        return paths


class ReferenceTransport:
    def __init__(self, songs):
        self.songs=songs
        self.studio=songs.studio
        self.store=ReferenceStore(self.studio.storage,self.studio.config.routing_backup.parent)
        self.run=None
        self._preparing_timeline = None
        self._status_cache = {}
        self._status_lock = asyncio.Lock()
        self._waveform_lock = asyncio.Lock()

    def _saved_status(self, payload):
        from .songs import check_record
        from .edits import digest
        song = self.songs.saved_song(payload['song_id']) if payload.get('song_id') else payload.get('song')
        if not isinstance(song, dict): check_record(song)
        paths = []
        try:
            folder, _ = self.store.asset(song)
            path = self.store.map_path(song)
            paths = [folder/'reference.webm', path, path.with_suffix('.alignment.json'),
                     path.with_suffix('.verification.json'), verification.record_path(self.store, song)]
        except StudioError:
            pass
        def stamp(path):
            try:
                s = path.stat()
                return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
            except FileNotFoundError:
                return None
        key = digest([song, [stamp(path) for path in paths]])
        if key not in self._status_cache:
            song = check_record(copy.deepcopy(song))
            result = self.store.status(song)
            if result.get('timing') == 'unverified':
                from .reference_beats import section_gaps
                result['section_gaps'] = section_gaps(song, result)
                saved, _ = alignment.load(self.store, song, result)
                result.update(alignment=saved, saved_alignment=saved, base_bpm=song['bpm'], alignment_dirty=False)
            result['verification'] = verification.status(self.store, song, result)
            if result.get('alignment'):
                result['anchors'] = alignment.adjusted(result, saved, song['bpm'])['anchors']
            result['status_revision'] = key
            # Bounded by count and bytes; never accumulate historical maps.
            if len(json.dumps(result)) < 1024*1024:
                if len(self._status_cache) >= 16:
                    self._status_cache.pop(next(iter(self._status_cache)))
                self._status_cache[key] = result
            return copy.deepcopy(result)
        return copy.deepcopy(self._status_cache[key])

    def _active(self):
        return (self.run and self.studio.state == 'songs' and self.songs.session
                and self.songs.session.get('run_id') == self.run['id'] and self.songs.session.get('reference'))

    def _timeline(self, request_id):
        if self._active() and self.run.get('timeline', {}).get('request_id') == request_id:
            return self.run.get('timeline')
        return None

    def timeline_expired(self):
        return bool(self._active() and 'timeline' in self.run
                    and time.monotonic() - self.run['timeline']['last_seen'] > 15)

    def _timeline_position(self, timeline):
        status = self.studio.engine_status
        return {'seconds': min(timeline['end'], status.get('reference_frame', 0) / self.run['rate']),
                'paused': status.get('mode') == 'paused', 'pending': status.get('reference_pending', False)}

    async def _timeline_command(self, action, payload):
        request_id = payload.get('request_id')
        timeline = self._timeline(request_id)
        if action == 'timeline-stop':
            if not timeline:
                return {'position': None}
            position = self._timeline_position(timeline)
            await self.studio._stop()
            self.run = None
            return {'position': position}
        if not timeline:
            raise StudioError('Timeline playback has ended. Press Play to start again.', 409)
        timeline['last_seen'] = time.monotonic()
        if action == 'timeline-seek':
            seconds = payload.get('seconds')
            if (type(seconds) not in (float, int) or not math.isfinite(seconds)
                    or not timeline['start'] <= seconds < timeline['end']):
                raise StudioError('Seek inside the active listening range.', 422)
            self.studio.engine_status = await self.studio.engine.call('seek', seconds=seconds)
        elif action in ('timeline-pause', 'timeline-resume'):
            self.studio.engine_status = await self.studio.engine.call(action.removeprefix('timeline-'))
        elif action == 'timeline-mix':
            from .reference_mix import mix_options
            supplied = payload.get('options')
            if not isinstance(supplied, dict):
                raise StudioError('Invalid timeline stem controls.', 400)
            options = mix_options({**self.run['options'], **supplied}, allow_silent=True)
            if options['reference_source'] == 'stems' and not self.run['plan'].get('stem_sources'):
                raise StudioError('No stems are loaded for this reference.', 409)
            self.studio.engine_status = await self.studio.engine.call('reference-update',
                settings=alignment.settings(options, self.run['alignment'], self.run['song']['bpm']))
            self.run['options'] = options
        else:
            raise StudioError('Unsupported timeline playback command.', 400)
        return {'position': self._timeline_position(timeline), 'stems_available': bool(self.run['plan'].get('stem_sources'))}

    def position(self):
        if not self._active() or 'timeline' in self.run:
            return None
        status=self.studio.engine_status
        frame=status.get('reference_frame',0)-self.run.get('padding',0)
        seconds=frame/self.run['rate']
        mapping=alignment.adjusted(self.run['map'],self.run['alignment'],self.run['song']['bpm']) if 'alignment' in self.run else self.run['map']
        anchors=mapping['anchors']
        # Seek and render both quantise anchors to samples. Comparing the rounded
        # cursor with fractional seconds can otherwise report the previous beat.
        index=bisect_right([round(a['seconds']*self.run['rate']) for a in anchors],frame)-1
        anchor=anchors[index] if 0<=index<len(anchors)-1 else None
        if any(r['start']<=seconds<r['end'] for r in mapping.get('review',{}).get('unmapped_ranges',[])):
            anchor=None
        count_in=self.run.get('count_in');count_position=None
        if count_in and round(count_in['start']*self.run['rate'])<=frame<round(count_in['end']*self.run['rate']):
            tick=max(0,int((seconds-count_in['start'])/count_in['interval']))
            count_position={**count_in,'bar':min(count_in['bars'],tick//count_in['beats']+1),'beat':tick%count_in['beats']+1}
            if self.run.get('section_lead_in'):
                anchor=None
        elif count_in and self.run.get('section_lead_in') and frame>=round(count_in['end']*self.run['rate']):
            self.run.update(count_in=None,section_lead_in=False)
        return {'run_id':self.run['id'],'seconds':seconds,'paused':status.get('mode')=='paused','count_in':count_position,
                'anchor':anchor,'epoch':status.get('reference_epoch',0),
                'pending':status.get('reference_pending',False),'song_id':self.run['song']['id']}

    def prepare_audio(self, song, options, count_bars, marker_map=None, marker_alignment=None):
        from . import reference_stems
        from .reference_count_in import prepare as prepare_count_in

        rate = self.studio.config.sample_rate
        virtual = self.studio.engine_status.get('reference_direct_audio') is True
        arrangement = song.get('arrangement') or {'sections': [], 'cues': []}
        phrases = ([s.get('spoken_label') or s['name'] for s in arrangement['sections']]
                   + [c['text'] for c in arrangement['cues']])
        clips, warnings = self.songs.speech.prepare(phrases, rate)
        if virtual and rate == reference_stems.RATE:
            stem_source = reference_stems.playback_sources(self.store, song)
        else:
            stem_source = reference_stems.playback(self.store, song, rate)
        if stem_source and not self.studio.engine_status.get('reference_stems'):
            raise StudioError('Update the audio engine before playing this stem generation.', 503)
        if not stem_source and options['reference_source'] == 'stems':
            raise StudioError('Split this saved reference before selecting Stems.', 422)
        path, frames, mapping, plan = self.store.prepare_live(song, rate, clips, source=stem_source,
            **({'mapping': marker_map} if marker_map is not None else {}))
        if stem_source:
            plan['stem_sources'] = True
        saved, revision = ((marker_alignment, None) if marker_map is not None
                           else alignment.load(self.store, song, mapping))
        warnings += mapping.get('playback_warnings', [])
        source = (path, frames, plan)
        path, frames, plan, padding, count_in = prepare_count_in(
            path, frames, mapping, plan, song, saved, rate, count_bars, clips, virtual=virtual)
        if count_in:
            warnings = [w for w in warnings if not w.startswith('The first section announcement')]
        return PreparedReference(path, frames, mapping, plan, saved, revision, padding, count_in,
                                 source, virtual, rate, warnings)

    async def command(self,payload,*,showtime_guard=None, showtime_prepared=None):
        from .songs import check_record
        action=payload['action'].removeprefix('reference-')
        if action == 'stems-status':
            song = await asyncio.to_thread(self.songs.saved_song, payload.get('song_id'))
            from .reference_stems import load
            try:
                loaded = await asyncio.to_thread(load, self.store, song)
                available = bool(loaded)
                issue = ''
            except StudioError as error:
                available, issue = False, str(error)
            job = self.songs.stems.status(song['id'])
            return {'available': available, 'generation': song.get('_reference_stems'),
                    'job': job, 'error': issue,
                    'waiting_for_idle': bool(job and job['status'] == 'converting' and self.studio.state != 'idle')}
        if action == 'summaries':
            identifiers = payload.get('song_ids')
            if not isinstance(identifiers, list) or len(identifiers) > 500 or any(not isinstance(i, str) for i in identifiers):
                raise StudioError('Choose up to 500 saved songs.', 400)
            result = {}
            for identifier in dict.fromkeys(identifiers):
                try:
                    result[identifier] = await self.command({'action': 'reference-summary', 'song_id': identifier})
                except StudioError as error:
                    result[identifier] = {'error': str(error)}
            return {'summaries': result}
        if action in ('start', 'mix') and (payload.get('options') or {}).get('bypass_section_bpm'):
            raise StudioError("Turn off section BPM bypass before reference playback.", 400)
        if action == 'timeline-position':
            timeline = self._timeline(payload.get('request_id'))
            if timeline:
                timeline['last_seen'] = time.monotonic()
            return {'position': self._timeline_position(timeline) if timeline else None,
                    'stems_available': bool(timeline and self.run['plan'].get('stem_sources'))}
        if action == 'timeline-stop':
            # Claim a queued start before waiting for a potentially slow audio prepare.
            request_id = payload.get('request_id')
            self.songs.remember_reference_start(request_id)
            preparing = self._preparing_timeline
            if preparing and preparing['request_id'] == request_id:
                preparing['cancelled'] = True
        if action=='position': return {'position':self.position()}
        if action == 'waveform':
            song = check_record(copy.deepcopy(payload.get('song')))
            async with self._waveform_lock:
                position = self.position()
                if position and position['song_id'] == song['id']:
                    song = self.run['song']
                elif self.studio.state != 'idle':
                    raise StudioError('Stop the current transport before loading this reference waveform.', 409)
                return await asyncio.to_thread(reference_waveform.load, self.store, song)
        if action in ('status', 'summary'):
            async with self._status_lock:
                result = await asyncio.to_thread(self._saved_status, payload)
            song = payload.get('song') or {'id': payload.get('song_id')}
            position=self.position()
            if not position and payload.get('if_revision') == result.get('status_revision'):
                return {'unchanged': True, 'status_revision': result['status_revision']}
            if action == 'summary':
                summary = {key: value for key, value in result.items() if key in
                    ('asset', 'timing', 'message', 'status_revision')}
                summary['verification'] = {key: value for key, value in result['verification'].items()
                    if key in ('basis', 'sections', 'needs_review', 'available')}
                return summary | {'anchors': [], 'position': position if position and position['song_id'] == song['id'] else None}
            if position and position['song_id']==song['id']:
                result['anchors']=alignment.adjusted(self.run['map'],self.run['alignment'],self.run['song']['bpm'])['anchors'] if 'alignment' in self.run else self.run['map']['anchors']
                result['audio_sha256']=self.run['map']['audio_sha256']
                result['review']=self.run['map'].get('review',{})
                result['message']='Playing the frozen, unverified timing map. Arrangement edits apply to the next run.'
                if 'alignment' in self.run:result.update(alignment=self.run['alignment'],saved_alignment=self.run['saved_alignment'],
                    base_bpm=self.run['song']['bpm'],alignment_dirty=self.run['alignment']!=self.run['saved_alignment'],live_options=self.run['options'])
            warnings=list(self.run.get('warnings',[])) if position else []
            if result.get('saved_alignment',{}).get('stale'):warnings.append('Saved alignment belongs to an older timing map or BPM. Original alignment is loaded; review and save a new alignment.')
            if position and 'plan' in self.run:
                run=self.run;origin=run['map']['anchors'][0]['seconds'];scale=run['song']['bpm']/run['alignment']['bpm']
                duration=self.store.asset(run['song'])[1]['decoded_duration_seconds']
                for cue in run['plan']['cues']:
                    if cue.get('fixed'):continue
                    start=origin+(cue['seconds']-run.get('padding',0)/run['rate']-origin)*scale+run['alignment']['offset_seconds']
                    if cue['duration_seconds']>(cue['end_seconds']-cue['seconds'])*scale or start<0 or start+cue['duration_seconds']>duration:
                        warnings.append(f'“{cue["text"]}” is omitted at this alignment: it cannot fit its bar or the reference audio.')
            return {**result,'position':position,'warnings':warnings}
        async with self.studio.lock:
            check_access = await showtime_guard() if showtime_guard else None
            if action in ('start', 'stop', 'jump-section', 'mix', 'align', 'revert-alignment', 'pause', 'resume', 'seek'):
                self.songs.transport_revision = getattr(self.songs, 'transport_revision', 0) + 1
            if action in ('timeline-stop', 'timeline-seek', 'timeline-pause', 'timeline-resume', 'timeline-mix'):
                return await self._timeline_command(action, payload)
            marker_map = marker_alignment = None
            if action in ('marker-snapshot', 'marker-preview', 'marker-save', 'marker-calibrate',
                          'marker-prepare-grid', 'marker-audition'):
                from .section_markers import calculate, spans
                self.songs.require_processing()
                if action != 'marker-snapshot':
                    self.studio._require_idle()
                if action in ('marker-save', 'marker-prepare-grid', 'marker-calibrate', 'marker-audition') and (
                        self.studio.armed or self.studio._live_candidate()):
                    raise StudioError('Disarm and Return Live before editing or auditioning.', 409)
                async with self.songs.io_lock:
                    result = await asyncio.to_thread(calculate, self, payload)
                if action != 'marker-audition':
                    return result
                draft, marker_map, marker_alignment = result
                chart = spans(draft)
                target = next((s for s in chart[1:] if s.row['id'] == payload.get('section_id')), None)
                if not target:
                    raise StudioError('Select an interior section to audition.', 422)
                first, end = target.start - 1, min(target.start + 2, chart[-1].end)
                if not isinstance(payload.get('options', {}), dict):
                    raise StudioError('Invalid audition playback settings.', 422)
                options = {**payload.get('options', {}), 'count_in': 'off', 'stop_at_end': True,
                           'record_tail_seconds': 0, 'bypass_section_bpm': False}
                if marker_map.get('asset') != 'retained':
                    if not self.studio.engine_status.get('song_audition_ranges'):
                        raise StudioError('Update the audio engine to audition a chart section.', 503)
                    prepared = await self.songs.prepare({'song': draft, 'options': options})
                    entry = self.songs.prepared[prepared['token']]
                    entry['timeline']['audition_range'] = [first + 1, end]
                    entry['marker_revision'] = (payload['revision'], payload['status_revision'])
                    return prepared
                if not marker_alignment or not self.studio.engine_status.get('reference_ranges'):
                    raise StudioError('A reference grid and range-capable engine are required to audition.', 422)
                times = alignment.adjusted(marker_map, marker_alignment, draft['bpm'])
                offsets = {s.row['id']: s.start for s in chart}
                downbeats = {offsets[a['section_id']] + a['bar'] - 1: a['seconds'] for a in times['anchors'] if a['beat'] == 1}
                duration = self.store.asset(draft)[1]['decoded_duration_seconds']
                lower, upper = downbeats.get(first), downbeats.get(end)
                if upper is None and end == chart[-1].end:
                    last = chart[-1]
                    tail = [a for a in times['anchors'] if a['section_id'] == last.row['id'] and a['bar'] == last.row['bars']]
                    if len(tail) == last.pulses and len(tail) >= 2:
                        upper = min(duration, 2*tail[-1]['seconds'] - tail[-2]['seconds'])
                expected = sum(max(0, min(s.end, end) - max(s.start, first)) * s.pulses for s in chart)
                present = sum(first <= offsets[a['section_id']] + a['bar'] - 1 < end for a in times['anchors'])
                if (lower is None or upper is None or present != expected or not 0 <= lower < upper <= duration or
                        any(g['start'] < upper and g['end'] > lower for g in times['review']['unmapped_ranges'])):
                    raise StudioError('The audition needs continuous mapped bars around this boundary.', 422)
                marker_range = {'seconds': lower, 'end_seconds': upper}
                payload = {**payload, 'song': draft, 'options': {**options, 'reference': True}, 'accept_unverified': True}
            if action in ('recovery-preview', 'recovery-apply'):
                from .edits import EditConflict
                from .reference_recovery import command

                self.studio._require_idle()
                if action == 'recovery-apply' and (self.studio.armed or self.studio._live_candidate()):
                    raise StudioError('Disarm and Return Live before applying reference timing.', 409)
                async with self.songs.io_lock:
                    current = self.songs.document.read()
                    if current['revision'] != payload.get('revision'):
                        raise EditConflict()
                    song = self.songs.saved_song(payload.get('song_id'))
                    saved = await asyncio.to_thread(self._saved_status, {'song_id': song['id']})
                    status_revision = saved['status_revision']
                    if action == 'recovery-apply' and payload.get('status_revision') != status_revision:
                        raise StudioError('The reference changed. Preview recovery again.', 409)
                    # A preview starts from the server's saved song. General reference
                    # status can be based on an editor draft or a browser JSON round trip.
                    recovery = {**payload, 'status_revision': status_revision}
                    return await asyncio.to_thread(command, self.songs, recovery, current, song)
            if action == 'estimate-edited-grid':
                from .edits import EditConflict
                from .reference_song_save import estimate

                self.studio._require_idle()
                if self.studio.armed or self.studio._live_candidate():
                    raise StudioError('Disarm and Return Live before estimating reference timing.', 409)
                current = self.songs.document.read()
                if current['revision'] != payload.get('revision'):
                    raise EditConflict()
                song = self.songs.saved_song(payload.get('song_id'))
                saved = await asyncio.to_thread(self._saved_status, {'song_id': song['id']})
                if saved['status_revision'] != payload.get('status_revision'):
                    raise StudioError('The reference changed. Reopen alignment before estimating.', 409)
                await asyncio.to_thread(
                    estimate, self.store, song, payload.get('seconds'),
                    self.songs.versions.recent_reference_maps(current, song['id']),
                    reuse_only=payload.get('reuse_only') is True,
                )
                return await asyncio.to_thread(self._saved_status, {'song_id': song['id']})
            if action=='verify-section':
                self.songs.require_processing()
                song=check_record(copy.deepcopy(payload.get('song')))
                mapping=self.store.status(song)
                if mapping.get('timing')!='unverified':
                    raise StudioError('Retain the reference and prepare its timing map before checking by ear.',422)
                saved,_=alignment.load(self.store,song,mapping)
                if self.position() and self.run['song']['id']==song['id']:
                    if self.run['alignment']!=saved or alignment.fingerprint(self.run['map'])!=alignment.fingerprint(mapping):
                        raise StudioError('Save or revert the current alignment before checking by ear.',409)
                verification.check(self.store,song,mapping,payload.get('section_id'),payload.get('checked'),payload.get('basis'))
                return {'ok':True}
            if action in ('retain','map','prepare','start','timeline-start','marker-audition'):
                self.studio._require_idle()
                if self.studio.armed or self.studio._live_candidate():
                    raise StudioError('Disarm and Return Live before preparing reference playback.')
                request_id = payload.get('request_id')
                timeline = None
                playback = marker_range if marker_map is not None else {}
                if (action in ('timeline-start', 'marker-audition') or action == 'start' and request_id is not None) and not self.songs.remember_reference_start(request_id):
                    raise StudioError('This reference start was already handled. Choose Play again to start a new run.',409)
                if action == 'timeline-start':
                    if not self.studio.engine_status.get('reference_ranges'):
                        raise StudioError('Update the audio engine to play the timeline through the mixer.', 503)
                    from .timing_timeline import section_grid
                    repair = self.songs.timing_repair
                    job, song = repair.ready_job(payload, self.songs.document.read())
                    _, _, segments = section_grid(job, payload.get('section_id'))
                    lower, upper = repair.timeline_bounds(song, segments)
                    start, end = payload.get('seconds'), payload.get('end_seconds')
                    floor = payload.get('start_seconds', lower)
                    loop = payload.get('loop', False)
                    if (any(type(t) not in (float, int) or not math.isfinite(t) for t in (floor, start, end))
                            or not lower <= floor <= start < end <= upper or type(loop) is not bool
                            or loop and end - floor < .05):
                        raise StudioError('Choose a playback range inside the timeline excerpt.', 422)
                    timeline = {'request_id': request_id, 'start': floor, 'end': end}
                    playback = {'seconds': start, 'end_seconds': end,
                                'loop': {'enabled': loop, 'start': floor, 'end': end}}
                else:
                    song = payload['song'] if showtime_prepared else check_record(copy.deepcopy(payload.get('song')))
                if action=='retain':
                    await asyncio.to_thread(self.store.retain,song)
                    return self.store.status(song)
                # Editor drafts and earlier timing jobs may predate stem
                # completion. Adopt only the current saved binding for the SAME
                # source; the chart, timing map and alignment remain untouched.
                try:
                    latest = song if showtime_prepared else self.songs.saved_song(song['id'])
                    if (latest.get('_reference_stems') and self.store.asset(latest)[1]['audio_sha256'] ==
                            self.store.asset(song)[1]['audio_sha256']):
                        song['_reference_stems'] = latest['_reference_stems']
                except StudioError:
                    pass
                if action=='map':
                    return await asyncio.to_thread(self.store.import_map,song,payload.get('map'))
                if payload.get('accept_unverified') is not True:
                    raise StudioError('Acknowledge the unverified timing map before reference playback.',422)
                if payload.get('use_bpm_grid') is True and not self.store.map_path(song).exists():
                    await asyncio.to_thread(self.store.create_bpm_grid,song)
                if not self.studio.console.ip: raise StudioError('Connect the XR18 first.')
                if self.studio.stereo_return.active or self.studio.room_exports.routing.active:
                    raise StudioError('Return Live before reference playback.')
                from .reference_mix import mix_options
                options=mix_options(payload.get('options',{'reference':payload.get('reference',True),'click':payload.get('click',True)}))
                # Prepare even initially muted speech so it can be enabled live.
                if showtime_prepared is None and marker_map is None and self.store.status(song)['timing'] != 'unverified':
                    raise StudioError('A matching timing map is required for reference cues.', 422)
                self._preparing_timeline = timeline
                try:
                    count_bars = 'off' if timeline else (payload.get('options') or {}).get('count_in', 'off')
                    prepared = showtime_prepared or await asyncio.to_thread(
                        self.prepare_audio, song, options, count_bars, marker_map, marker_alignment)
                    rate, plan, path, frames = prepared.rate, prepared.plan, prepared.path, prepared.frames
                    saved, padding, warnings = prepared.saved, prepared.padding, prepared.warnings
                    if showtime_prepared and (rate != self.studio.config.sample_rate or
                            prepared.virtual_padding != (self.studio.engine_status.get('reference_direct_audio') is True)
                            or plan.get('stem_sources') and not self.studio.engine_status.get('reference_stems')):
                        raise StudioError('Audio engine capabilities changed. Queue the song again.', 409)
                    if timeline:
                        limit = min(timeline['end'], frames / self.studio.config.sample_rate)
                        timeline['end'] = playback['end_seconds'] = playback['loop']['end'] = limit
                        if timeline.get('cancelled'):
                            raise StudioError('Timeline playback was cancelled.', 409)
                    if action=='prepare':return {**self.store.status(song),'prepared':True,'frames':frames,'warnings':warnings,'sample_rate':self.studio.config.sample_rate}
                    playback_metadata = {'draft': False} if showtime_prepared else self.songs.playback_metadata(song)
                    identifier=uuid4().hex
                    try:
                        await self.studio._click_operation(self.studio.click_return.prepare)
                        if timeline and timeline.get('cancelled'):
                            raise StudioError('Timeline playback was cancelled.', 409)
                        if check_access:
                            check_access()
                        result=await self.studio.engine.call('play',rate=rate,
                            **native_audio(path, plan, padding if prepared.virtual_padding else 0),frames=frames,reference=True,
                            reference_plan=plan,reference_settings=alignment.settings(options,saved,song['bpm']), **playback)
                        if result.get('reference_playback') is not True or result.get('reference_live') is not True:
                            raise StudioError('Install the matching reference-capable audio engine before using this mode.',503)
                    except BaseException:
                        with contextlib.suppress(Exception): await self.studio.engine.call('stop')
                        await self.studio._restore_returns()
                        raise
                finally:
                    self._preparing_timeline = None
                self.run={'id':identifier,'song':song,'map':prepared.mapping,'rate':rate,'warnings':warnings,
                    'alignment':saved.copy(),'saved_alignment':saved.copy(),'revision':prepared.revision,'options':options,'plan':plan,'padding':padding,'count_in':prepared.count_in,
                    'source':prepared.source,'virtual_padding':prepared.virtual_padding}
                self.songs.session={'run_id':identifier,'song':song,'capture':False,'preview':True,
                                    'reference':True,**playback_metadata,'warnings':['Unverified reference timing map',*warnings]}
                if marker_map is not None:
                    self.run['marker_audition'] = True
                if timeline:
                    timeline['last_seen'] = time.monotonic()
                    self.run['timeline'] = timeline
                    self.songs.session['timeline_preview'] = True
                self.studio.engine_status=result
                self.studio.state='songs'
                return ({'position': self._timeline_position(timeline), 'warnings': warnings if options['voice'] else [],
                         'stems_available': bool(plan.get('stem_sources'))}
                        if timeline else {'run_id':identifier})
            if not self.position() or payload.get('run_id')!=self.run['id']:
                raise StudioError('Reference playback ended or changed. Refresh its position.',409)
            if action=='stop':
                await self.studio._stop(); self.run=None
                return {'ok':True}
            if self.run.get('marker_audition') and action not in ('mix', 'pause', 'resume'):
                raise StudioError('Stop the boundary audition before adjusting the reference.', 409)
            if action=='jump-section':
                run=self.run
                section_id=payload.get('section_id')
                if not isinstance(section_id,str) or not section_id:
                    raise StudioError('Choose a section in the playing arrangement.',422)
                if self.position()['pending']:
                    raise StudioError('Wait for the previous seek to finish.',409)
                from .reference_count_in import prepare as prepare_count_in
                source,source_frames,source_plan=run['source']
                virtual_padding = run.get('virtual_padding', False)
                path,frames,plan,padding,count_in=await asyncio.to_thread(
                    prepare_count_in,source,source_frames,run['map'],source_plan,run['song'],
                    run['alignment'],run['rate'],'2',{},section_id,virtual=virtual_padding)
                try:
                    await self.studio.engine.call('stop')
                    result=await self.studio.engine.call('play',rate=run['rate'],seconds=plan['count_in']['start'],
                        **native_audio(path, plan, padding if virtual_padding else 0),frames=frames,reference=True,
                        reference_plan=plan,reference_settings=alignment.settings(run['options'],run['alignment'],run['song']['bpm']))
                    if not result.get('reference_live'):
                        raise StudioError('The reference engine did not start.',503)
                except Exception:
                    await self.studio._stop()
                    self.run=None
                    raise
                run.update(plan=plan,padding=padding,count_in=count_in,section_lead_in=True)
                self.studio.engine_status=result
                return {'position':self.position()}
            if action in ('mix','align','save-alignment','revert-alignment'):
                run=self.run
                next_alignment=run['alignment'].copy();next_options=run['options'].copy()
                if action=='mix':
                    from .reference_mix import mix_options
                    supplied=payload.get('options')
                    if not isinstance(supplied,dict):raise StudioError('Invalid live levels.',400)
                    # Muting every track is useful while comparing the three sources.
                    next_options=mix_options({**next_options,**supplied},allow_silent=True)
                    if next_options['reference_source'] == 'stems' and not run['plan'].get('stem_sources'):
                        raise StudioError('Restart reference playback to load the completed stems.', 409)
                elif action=='align':
                    if self.position().get('count_in'):raise StudioError('Wait until the count-in finishes before adjusting alignment.',409)
                    offset=next_alignment['offset_seconds']
                    if 'offset_seconds' in payload:
                        if 'delta_seconds' in payload:raise StudioError('Choose one way to adjust the alignment offset.',400)
                        offset=payload['offset_seconds']
                    else:
                        delta=payload.get('delta_seconds',0)
                        if type(delta) not in (int,float):raise StudioError('Invalid alignment nudge.',400)
                        offset+=delta
                    next_alignment=alignment.validate({'offset_seconds':offset,
                        'bpm':payload.get('bpm',next_alignment['bpm'])},run['song']['bpm'])
                elif action=='save-alignment':
                    saved,revision=alignment.save(self.store,run['song'],run['map'],next_alignment,run['revision'])
                    run.update(saved_alignment=saved,revision=revision)
                else:
                    saved,revision=alignment.load(self.store,run['song'],run['map']);next_alignment=saved.copy()
                    run.update(saved_alignment=saved,revision=revision)
                if action!='save-alignment':
                    self.studio.engine_status=await self.studio.engine.call('reference-update',settings=alignment.settings(next_options,next_alignment,run['song']['bpm']))
                    run.update(alignment=next_alignment,options=next_options)
                return {'position':self.position()}
            if action in ('pause','resume'):
                self.studio.engine_status=await self.studio.engine.call(action)
            elif action=='seek':
                if self.run.get('section_lead_in') and self.position()['count_in']:
                    raise StudioError('Wait for the two-bar lead-in to finish before seeking by beat.',409)
                mapping=alignment.adjusted(self.run['map'],self.run['alignment'],self.run['song']['bpm']) if 'alignment' in self.run else self.run['map']
                target=next((a for a in mapping['anchors'] if
                    all(a[k]==payload.get(k) for k in ('section_id','bar','beat'))),None)
                if not target: raise StudioError('This musical position has no reference anchor.',422)
                if not 0<=target['seconds']<self.store.asset(self.run['song'])[1]['decoded_duration_seconds']:
                    raise StudioError('This adjusted beat falls outside the reference audio.',422)
                seconds=(round(target['seconds']*self.run['rate'])+self.run.get('padding',0))/self.run['rate']
                self.studio.engine_status=await self.studio.engine.call('seek',seconds=seconds)
            else: raise StudioError('Unsupported reference command.',400)
            return {'position':self.position()}
