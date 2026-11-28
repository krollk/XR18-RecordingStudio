"""Shared playback and practice assets for paired Studio devices."""

import asyncio
import json
import math
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from .edits import Document, digest
from .reference_alignment import adjusted, load
from .reference_stems import load as load_stems
from .practice_opus import FORMAT as OPUS_FORMAT, chunks as opus_chunks
from .song_reference_store import digest as file_digest
from .songs import CATALOG_TIMING_FIELDS, issues
from .storage import StudioError
from .timing_cache import file_stamp


def now_ms():
    return time.monotonic_ns() / 1_000_000


def fields(value, names):
    return {key: value[key] for key in names if key in value}


def chart(song):
    return fields(song, (
        'id', 'title', 'artist', 'recording', 'bpm', 'key', 'meter', 'pulse',
        'arrangement', 'first_downbeat_seconds',
    ))


def preview_chart(song):
    value = chart(song)
    arrangement = value.get('arrangement')
    if arrangement is not None:
        sections = []
        for original in arrangement.get('sections', []):
            section = fields(original, ('id', 'name', 'spoken_label', 'bars', 'bpm', 'meter',
                                        'start_bar', 'bar_count', 'start_seconds', 'end_seconds'))
            for lane, timing_keys in CATALOG_TIMING_FIELDS.items():
                if lane not in original:
                    continue
                rows = []
                for source in original[lane]:
                    row = fields(source, (*timing_keys, 'cue_bar', 'repair_position'))
                    if source.get('timing_review'):
                        row['timing_review'] = fields(source['timing_review'], ('status', 'reasons'))
                    rows.append(row)
                section[lane] = rows
            sections.append(section)
        value['arrangement'] = {'sections': sections, 'cues': [
            fields(cue, ('id', 'section_id', 'bar', 'text')) for cue in arrangement.get('cues', [])
        ]}
    return value


def mapped_reference(mapping, alignment, bpm):
    result = adjusted(mapping, alignment, bpm)
    anchors = [fields(anchor, ('seconds', 'section_id', 'bar', 'beat')) for anchor in result['anchors']]
    reference = {'asset': 'retained', 'timing': 'unverified', 'anchors': anchors, 'review': result['review']}
    return digest([anchors, reference['review']]), reference


def live_run(studio):
    session = studio.songs.session
    if studio.song_running and session and not session.get('capture') and (
        not session.get('preview') or session.get('reference')
    ):
        return session
    return None


def catalog_audio_availability(store, song):
    quality = song.get('audio_quality')
    if quality is None or (isinstance(quality, dict) and quality.get('source_manifest') is None):
        return 'none' if not song.get('_reference_stems') else None
    try:
        _, asset = store.retained_source(song)
    except (StudioError, OSError, ValueError, OverflowError):
        return None
    if asset == 'missing':
        return 'none'
    try:
        return 'reference_and_stems' if load_stems(store, song) else 'reference'
    except StudioError as error:
        if isinstance(error.__cause__, OSError) and not isinstance(error.__cause__, FileNotFoundError):
            return None
        return 'reference'
    except OSError:
        return None


DEFAULTS = {
    'count_in': '4', 'route': 'mono', 'click': True, 'voice': True,
    'reference': True, 'click_volume': .5, 'voice_volume': .75, 'reference_volume': .65,
}


@dataclass(frozen=True)
class ReadySong:
    summary: dict
    chart: dict
    song: dict
    source_revision: str
    transport_generation: int


class Showtime:
    def __init__(self, studio):
        self.studio = studio
        self.instance = uuid4().hex
        self.sequence = 0
        self.commands = {}
        self.command_lock = asyncio.Lock()
        self.pack_lock = asyncio.Lock()
        self.packs = {}
        self.presets = Document(studio.config.routing_backup.with_name('showtime-presets.json'), {})
        self.chart_cache = None
        self.reference_cache = None
        self.ready = None
        self.latest = None
        self.closing = False

    def settings(self, mode):
        return {**DEFAULTS, **self.presets.read()['value'].get(mode, {})}

    def save_settings(self, mode, value):
        from .reference_mix import mix_options

        if mode not in ('band', 'reference') or not isinstance(value, dict):
            raise StudioError('Choose a playback mode and its options.', 400)
        options = {**DEFAULTS, **value}
        sound = mix_options(options, allow_silent=True)
        count = options['count_in']
        if count not in ('off', '1', '2', '4'):
            raise StudioError('Choose Off, 1, 2 or 4 count-in bars.', 400)
        current = self.presets.read()
        self.presets.change(current['revision'], {**current['value'], mode: {**sound, 'count_in': count}},
                            label='Change Showtime playback defaults')
        return self.settings(mode)

    def current_chart(self, session):
        if self.chart_cache is None or self.chart_cache[0] != session['run_id']:
            value = chart(session['song'])
            self.chart_cache = session['run_id'], digest(value), value
        return self.chart_cache

    def reference_info(self, run):
        key = (run['id'], run['alignment']['offset_seconds'], run['alignment']['bpm'])
        if self.reference_cache is None or self.reference_cache[0] != key:
            result = adjusted(run['map'], run['alignment'], run['song']['bpm'])
            revision = digest([result['anchors'], result['review']])
            self.reference_cache = key, revision, {'asset': 'retained', 'timing': 'unverified',
                                                   'anchors': result['anchors'], 'review': result['review']}
        return self.reference_cache[1:]

    def advance_revision(self):
        songs = self.studio.songs
        songs.transport_revision = getattr(songs, 'transport_revision', 0) + 1

    def current_ready(self):
        if self.ready and self.ready.transport_generation != self.studio.transport_generation:
            self.ready = None
            self.advance_revision()
        return self.ready

    def snapshot(self):
        studio = self.studio
        session = live_run(studio)
        ready = self.current_ready()
        base = {'instance': self.instance, 'revision': getattr(studio.songs, 'transport_revision', 0),
                'run_id': None, 'available': studio.state == 'idle' and studio.engine_online,
                'ready': ready.summary if ready else None}
        if not session:
            return base
        run_id, revision, _ = self.current_chart(session)
        engine = studio.engine_status
        common = {**base, 'run_id': run_id, 'chart_revision': revision,
                  'bypass_section_bpm': session.get('bypass_section_bpm', False),
                  'controllable': studio.state == 'songs', 'warnings': session['warnings'],
                  'sampled_ms': studio.engine_sample_at_ms}
        if session.get('reference'):
            run = studio.songs.reference.run
            if run and run['id'] == run_id:
                revision, _ = self.reference_info(run)
                cursor = studio.songs.reference.position()
                return {**common, 'mode': 'reference', 'map_revision': revision,
                        'stem_mix': {k: run['options'].get(k) for k in ('reference_source', 'stems')},
                        'stems_available': bool(run['plan'].get('stem_sources')),
                        'cursor': cursor, 'gains': {name: run['options'][name+'_volume'] if run['options'][name] else 0
                                                    for name in ('click', 'voice', 'reference')}}
        clock = studio.song_clock_frame()
        if clock.get('run_id'):
            clock['planned'] = engine.get('song_planned', [])
        return {**common, 'mode': 'band', 'clock': clock,
                'jump_pending': engine.get('song_jump_pending', False), 'gains': session.get('gains', {})}

    async def publish(self):
        while True:
            self.sequence += 1
            self.latest = {'type': 'state', 'sequence': self.sequence, **self.snapshot()}
            await asyncio.sleep(.04)

    async def events(self, request, token):
        from aiohttp import web

        manager = self.studio.personal_mixes
        pairing = manager.pairing(token, check_profile=True)
        response = web.StreamResponse(headers={'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store'})
        await response.prepare(request)
        try:
            sequence, last_state, checked = -1, None, 0
            while not self.closing and request.transport and not request.transport.is_closing():
                latest = self.latest
                time_now = time.monotonic()
                renewed = time_now - checked >= 1
                if renewed:
                    pairing = manager.pairing(token)
                    checked = time_now
                if latest and latest['sequence'] != sequence:
                    sequence = latest['sequence']
                    state = {**latest, 'controller': pairing.get('showtime_control') is True}
                    comparable = {k: v for k, v in state.items() if k != 'sequence'}
                    if renewed or comparable != last_state:
                        async with asyncio.timeout(.5):
                            await response.write(('data: ' + json.dumps(state, separators=(',', ':')) + '\n\n').encode())
                        last_state = comparable
                await asyncio.sleep(.02)
        except (ConnectionError, TimeoutError, StudioError):
            pass
        return response

    def catalogue(self):
        songs = []
        store = self.studio.songs.reference.store
        for song in self.studio.songs.showtime_sources():
            listing = {key: song[key] for key in ('id', 'title', 'artist', 'bpm', 'meter') if key in song}
            availability = catalog_audio_availability(store, song)
            if availability is not None:
                listing['audio_availability'] = availability
            songs.append(listing)
        return {'songs': songs}

    def saved_chart(self, song):
        value = preview_chart(song)
        result = {'revision': digest(value), 'map_revision': None, 'song': value}
        store = self.studio.songs.reference.store
        mapping = store.status(song)
        if mapping['asset'] == 'retained' and mapping['timing'] == 'unverified':
            try:
                store.storage.safe(store.map_path(song).with_suffix('.alignment.json'))
                alignment, _ = load(store, song, mapping)
                result['map_revision'], result['reference'] = mapped_reference(mapping, alignment, song['bpm'])
            except (StudioError, ValueError, TypeError, AttributeError, OSError):
                pass
        return result

    def catalog_chart(self, song_id):
        return self.saved_chart(self.studio.songs.saved_song(song_id))

    def running_chart(self, run_id):
        ready = self.current_ready()
        if ready and ready.summary['id'] == run_id:
            return ready.chart
        session = live_run(self.studio)
        if not session or session['run_id'] != run_id:
            raise StudioError('The Pi has moved to a different song.', 409)
        _, revision, song = self.current_chart(session)
        result = {'revision': revision, 'song': song}
        if session.get('reference'):
            result['map_revision'], result['reference'] = self.reference_info(self.studio.songs.reference.run)
        return result

    def ready_inputs(self, song_id, *, require_reference=False):
        song = self.studio.songs.saved_song(song_id)
        preview = self.saved_chart(song)
        store = self.studio.songs.reference.store
        quality = song.get('audio_quality')
        manifest = quality.get('source_manifest') if isinstance(quality, dict) else None
        stamps = []
        retained = None
        try:
            folder, _ = store.asset(song)
            map_path = store.map_path(song)
        except StudioError:
            pass
        else:
            retained = folder / 'reference.webm'
            for path in (retained, map_path, map_path.with_suffix('.alignment.json')):
                path = store.storage.safe(path)
                try:
                    info = path.stat()
                except FileNotFoundError:
                    stamps.append(None)
                else:
                    stamps.append(file_stamp(info) if stat.S_ISREG(info.st_mode) else None)
        if require_reference:
            if preview['map_revision'] is None or retained is None or not stamps[0]:
                raise StudioError('A retained reference and matching timing map are required before preparing Reference.', 422)
            # Band uses the source revision without reading the retained audio.
            if not isinstance(manifest, dict) or file_digest(retained) != manifest.get('audio_sha256'):
                raise StudioError('Retained reference failed its fingerprint check.', 422)
        revision = digest([chart(song), preview['map_revision'], manifest, stamps,
                           song.get('_reference_workspace'), song.get('_reference_stems'), issues(song)])
        return song, preview, revision

    def require_ready(self, ready_id):
        ready = self.current_ready()
        if ready is None or ready_id != ready.summary['id']:
            raise StudioError('The prepared song changed. Check what is ready and try again.', 409)
        return ready

    async def prepare_ready(self, payload, check):
        mode = payload.get('mode')
        if mode not in ('band', 'reference'):
            raise StudioError('Choose Live band or Reference.', 400)
        song_id = payload.get('song_id')
        if not isinstance(song_id, str) or not song_id:
            raise StudioError('Choose a saved song.', 400)
        try:
            song, preview, source_revision = await asyncio.to_thread(
                self.ready_inputs, song_id, require_reference=mode == 'reference')
        except OSError as error:
            raise StudioError('The prepared song files could not be read.', 503) from error
        check()
        if mode == 'band':
            errors = issues(song)
            if errors:
                raise StudioError('Cannot prepare this song: ' + ' '.join(errors), 400)
        summary = {'id': uuid4().hex, 'song_id': song_id, 'mode': mode, 'chart_revision': preview['revision'],
                   'map_revision': preview['map_revision']}
        self.ready = ReadySong(summary, preview, song, source_revision, self.studio.transport_generation)

    def build_pack(self, song, source_key, audio_format):
        songs = self.studio.songs
        assets = {}
        storage = {}

        def include(path, content_type):
            path = Path(path)
            if not path.is_file() or path.is_symlink():
                raise StudioError('A practice asset is unavailable.', 503)
            sha = file_digest(path)
            assets[sha] = {'sha256': sha, 'bytes': path.stat().st_size, 'type': content_type}
            storage[sha] = path
            return sha

        arrangement = song.get('arrangement') or {'sections': [], 'cues': []}
        phrases = list(dict.fromkeys([s.get('spoken_label') or s['name'] for s in arrangement['sections']]
                                     + [c['text'] for c in arrangement['cues']]))
        clips, warnings = songs.speech.prepare(phrases, self.studio.config.sample_rate) if phrases else ({}, [])
        voice = {name: include(clip['path'], 'audio/wav') for name, clip in clips.items()}
        reference = None
        store = songs.reference.store
        info = store.status(song)
        if info['asset'] == 'retained':
            folder, _ = store.asset(song)
            sha = include(folder / 'reference.webm', 'audio/webm')
            if sha != info['audio_sha256']:
                raise StudioError('Retained reference failed its fingerprint check.', 422)
            reference = {'asset': sha, 'anchors': [], 'review': {}}
            if info['timing'] == 'unverified':
                alignment, _ = load(store, song, info)
                mapping = adjusted(info, alignment, song['bpm'])
                reference.update(anchors=mapping['anchors'], review=mapping['review'])
            stems = load_stems(store, song, verify=True)
            if stems:
                root, stem_manifest = stems
                chunks = stem_manifest['chunks']
                if audio_format == OPUS_FORMAT:
                    def idle():
                        if self.studio.state != 'idle':
                            raise StudioError('Practice downloads will update when Studio is idle.', 409)

                    root, chunks = opus_chunks(store.storage, root, stem_manifest, idle)
                timing_keys = ('start_frame', 'frames', 'trim_start', 'encoded_frames')
                reference['pcm'] = {'generation': stem_manifest['generation'], 'sample_rate': stem_manifest['sample_rate'],
                    'frames': stem_manifest['frames'], 'gain': stem_manifest['pcm_gain'], 'channels': 12,
                    'chunks': [{'asset': include(root / chunk['name'], 'application/octet-stream'),
                                **{key: chunk[key] for key in timing_keys if key in chunk}} for chunk in chunks]}
                if audio_format == OPUS_FORMAT:
                    reference['pcm']['encoding'] = OPUS_FORMAT
        manifest = {'version': 1, 'song': chart(song), 'voice': voice, 'reference': reference,
                    'assets': assets, 'warnings': warnings}
        if reference and reference.get('pcm'):
            manifest['version'] = 3 if audio_format == OPUS_FORMAT else 2
            manifest['stem_generation'] = song['_reference_stems']
        manifest['revision'] = digest(manifest)
        return source_key, manifest, storage

    def pack_key(self, song):
        try:
            store = self.studio.songs.reference.store
            folder, _ = store.asset(song)
            map_path = store.map_path(song)
            paths = [folder / 'reference.webm', map_path, map_path.with_suffix('.alignment.json')]
            stamps = [(path.stat().st_mtime_ns, path.stat().st_size) if path.is_file() else None for path in paths]
        except StudioError:
            stamps = []
        return digest([chart(song), song.get('_reference_stems'), (song.get('audio_quality') or {}).get('source_manifest'), stamps])

    async def pack(self, song_id, audio_format=None):
        cache_key = (song_id, audio_format)
        async with self.pack_lock:
            song = await asyncio.to_thread(self.studio.songs.saved_song, song_id)
            key = await asyncio.to_thread(self.pack_key, song)
            cached = self.packs.get(cache_key)
            if cached is None or cached[0] != key:
                if self.studio.state != 'idle':
                    raise StudioError('Practice downloads will update when Studio is idle.', 409)
                build = asyncio.create_task(asyncio.to_thread(self.build_pack, song, key, audio_format))
                try:
                    cached = await asyncio.shield(build)
                except asyncio.CancelledError:
                    await asyncio.gather(build, return_exceptions=True)
                    raise
                if len(self.packs) >= 64 and cache_key not in self.packs:
                    self.packs.pop(next(iter(self.packs)))
                self.packs[cache_key] = cached
            return cached[1:]

    async def control(self, payload, token):
        manager = self.studio.personal_mixes
        action, command_id = payload.get('action'), payload.get('id')
        if not isinstance(command_id, str) or not 1 <= len(command_id) <= 64:
            raise StudioError('Choose a valid Showtime request identifier.', 400)
        async with self.command_lock:
            pairing = manager.pairing(token, check_profile=True)
            if pairing.get('showtime_control') is not True:
                raise StudioError('This device can follow Showtime.', 403)
            key = pairing['id'], command_id
            signature = digest(payload)
            if key in self.commands:
                original, result = self.commands[key]
                if signature != original:
                    raise StudioError('This request identifier has already been used.', 409)
                return result

            def check():
                if manager.pairing(token).get('showtime_control') is not True:
                    raise StudioError('Showtime control was removed for this device.', 403)
                state = self.snapshot()
                if any(payload.get(k) != state[k] for k in ('instance', 'revision', 'run_id')):
                    raise StudioError('Playback changed. Check the current song and try again.', 409)
                if action in ('prepare', 'play'):
                    if not state['available']:
                        raise StudioError('Studio must be idle before preparing or playing a song.', 409)
                elif action != 'clear_ready' and not state.get('controllable'):
                    raise StudioError('This playback can be followed from this device.', 409)

            songs = self.studio.songs
            ready = None

            async def check_transport():
                check()
                if ready:
                    try:
                        _, _, revision = await asyncio.to_thread(
                            self.ready_inputs, ready.summary['song_id'], require_reference=ready.summary['mode'] == 'reference')
                    except (StudioError, OSError) as error:
                        raise StudioError('The prepared song changed or is unavailable. Prepare it again.', 409) from error
                    if revision != ready.source_revision:
                        raise StudioError('The prepared song changed or is unavailable. Prepare it again.', 409)
                    check()

            if action in ('prepare', 'clear_ready'):
                async with self.studio.lock:
                    check()
                    if action == 'prepare':
                        await self.prepare_ready(payload, check)
                    else:
                        self.require_ready(payload.get('ready_id'))
                        self.ready = None
                    self.advance_revision()
            elif action == 'play':
                check()
                if 'ready_id' in payload or self.current_ready():
                    ready = self.require_ready(payload.get('ready_id'))
                    mode = ready.summary['mode']
                    song = ready.song
                else:
                    mode = payload.get('mode')
                    if mode not in ('band', 'reference'):
                        raise StudioError('Choose Live band or Reference.', 400)
                    song = await asyncio.to_thread(songs.saved_song, payload.get('song_id'))
                options = self.settings(mode)
                if mode == 'reference':
                    if payload.get('accept_unverified') is not True:
                        raise StudioError('Acknowledge the unverified timing map before reference playback.', 422)
                    return_value = {'action': 'reference-start', 'song': song, 'options': options, 'accept_unverified': True}
                else:
                    prepared = await songs.command({'action': 'prepare', 'song': song, 'options': options,
                                                    'prepare_muted_voice': True})
                    return_value = {'action': 'start', 'token': prepared['token']}
            else:
                reference = self.snapshot().get('mode') == 'reference'
                names = {'stop': 'stop', 'jump': 'jump-section'}
                names.update({'pause': 'pause', 'resume': 'resume', 'gains': 'mix', 'stems': 'mix'} if reference
                             else {'nudge': 'nudge', 'gains': 'live-gains'})
                if action not in names:
                    raise StudioError('This control is unavailable in the current playback mode.', 400)
                return_value = {'action': ('reference-' if reference else '') + names[action],
                                'run_id': payload.get('run_id')}
                if action == 'jump':
                    return_value['section_id'] = payload.get('section_id')
                if action == 'nudge':
                    return_value['delta'] = payload.get('delta')
                if action == 'stems':
                    options = payload.get('options')
                    if not isinstance(options, dict) or options.keys() - {'reference_source', 'stems'}:
                        raise StudioError('Invalid stem mix controls.', 400)
                    return_value['options'] = options
                if action == 'gains':
                    gains = payload.get('gains')
                    allowed = {'click', 'voice', 'reference'} if reference else {'click', 'voice'}
                    if not isinstance(gains, dict) or not gains or gains.keys() - allowed or any(
                        type(level) not in (int, float) or not math.isfinite(level) or not 0 <= level <= 1
                        for level in gains.values()
                    ):
                        raise StudioError('Choose levels between zero and one.', 400)
                    if reference:
                        return_value['options'] = {k: v for name, level in gains.items()
                                                   for k, v in ((name, level > 0), (name+'_volume', level))}
                    else:
                        return_value['gains'] = gains
            if action not in ('prepare', 'clear_ready'):
                try:
                    await songs.command(return_value, showtime_guard=check_transport)
                finally:
                    if action == 'play' and 'token' in return_value:
                        songs.prepared.pop(return_value['token'], None)
            result = {'state': self.snapshot()}
            self.commands[key] = signature, result
            if len(self.commands) > 256:
                self.commands.pop(next(iter(self.commands)))
            return result
