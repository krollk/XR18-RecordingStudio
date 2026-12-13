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
from .practice_pcm import pcm_directory
from .song_reference_store import digest as file_digest
from .songs import CATALOG_TIMING_FIELDS, count_in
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
                    if lane == 'lyrics' and source.get('word_timings'):
                        row['word_timings'] = [fields(word, ('text', 'start', 'end', 'start_seconds', 'end_seconds'))
                                               for word in source['word_timings']]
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


@dataclass
class ReadySong:
    summary: dict
    chart: dict
    song: dict
    options: dict
    playback: object
    input_stamps: dict
    playback_stamps: dict
    transport_generation: int


def file_stamps(paths, *, required=False):
    result = {}
    for path in dict.fromkeys(Path(p) for p in paths):
        try:
            info = path.lstat()
        except FileNotFoundError:
            if required:
                raise StudioError('A prepared playback file is missing.', 409)
            result[path] = None
        else:
            if not stat.S_ISREG(info.st_mode):
                raise StudioError('A playback file is no longer a regular file.', 409)
            result[path] = file_stamp(info)
    return result


class Showtime:
    def __init__(self, studio):
        self.studio = studio
        self.instance = uuid4().hex
        self.sequence = 0
        self.commands = {}
        self.command_lock = asyncio.Lock()
        self.pack_lock = asyncio.Lock()
        self.packs = {}
        # Keep tiny revision receipts even when a large manifest leaves the 64-pack cache.
        self.pack_revisions = {}
        self.presets = Document(studio.config.routing_backup.with_name('showtime-presets.json'), {})
        self.chart_cache = None
        self.word_chart_cache = None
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
            self.reference_cache = (key, *mapped_reference(run['map'], run['alignment'], run['song']['bpm']))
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
        common = {**base, 'run_id': run_id, 'song_id': session['song']['id'], 'chart_revision': revision,
                  'bypass_section_bpm': session.get('bypass_section_bpm', False),
                  'controllable': studio.state == 'songs', 'warnings': session['warnings'],
                  'sampled_ms': studio.engine_sample_at_ms}
        if 'count_in_bars' in session:
            common['count_in_bars'] = session['count_in_bars']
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
        pairing = await manager.checked_pairing(token)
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

    def catalogue(self, audio_format=None):
        songs = []
        store = self.studio.songs.reference.store
        revisions = self.pack_revisions.copy()
        relevant = {song_id for song_id, fmt in revisions if fmt == audio_format}
        archives = self.studio.songs.word_archives.revision() if relevant else None
        sources = self.studio.songs.showtime_sources(relevant)
        song_ids = {song['id'] for song in sources}
        for key in revisions:
            if key[0] not in song_ids:
                self.pack_revisions.pop(key, None)
        for song in sources:
            listing = {key: song[key] for key in ('id', 'title', 'artist', 'bpm', 'meter') if key in song}
            availability = catalog_audio_availability(store, song)
            if availability is not None:
                listing['audio_availability'] = availability
            receipt = revisions.get((song['id'], audio_format))
            if receipt and archives is not None and receipt[0] == archives and receipt[1] == self.pack_key(song):
                listing['pack_revision'] = receipt[2]
            songs.append(listing)
        return {'songs': songs}

    def saved_chart(self, song, *, include_reference=True):
        songs = self.studio.songs
        value = preview_chart({**song, 'arrangement': songs.playback_arrangement(song)})
        result = {'revision': digest(value), 'map_revision': None, 'song': value}
        if not include_reference:
            return result
        store = songs.reference.store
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

    async def running_chart(self, run_id):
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
        cache_key = (run_id, result.get('map_revision'))
        if self.word_chart_cache is None or self.word_chart_cache[0] != cache_key:
            alignment = self.studio.songs.reference.run['alignment'].copy() if session.get('reference') else None
            arrangement = await asyncio.to_thread(self.studio.songs.playback_arrangement, session['song'], alignment)
            self.word_chart_cache = (cache_key, {**song, 'arrangement': arrangement})
        result['song'] = self.word_chart_cache[1]
        return result

    def input_paths(self, song, mode):
        store = self.studio.songs.reference.store
        try:
            folder, _ = store.asset(song)
        except StudioError:
            return []
        mapping = store.map_path(song)
        paths = [store.storage.safe(folder / 'reference.webm'), mapping,
                 store.storage.safe(mapping.with_suffix('.alignment.json'))]
        if mode == 'reference' and song.get('_reference_stems'):
            from .reference_stems import SOURCES, validate_binding
            binding = song['_reference_stems']
            validate_binding(binding)
            root = store.storage.safe(folder / 'stems' / binding['generation'])
            paths.extend(store.storage.safe(root / name) for name in ['manifest.json', *(n + '.wav' for n in SOURCES)])
        return paths

    def require_ready(self, ready_id):
        ready = self.current_ready()
        if ready is None or ready_id != ready.summary['id']:
            raise StudioError('The prepared song changed. Check what is ready and try again.', 409)
        return ready

    async def prepare_ready(self, payload, check):
        mode, song_id = payload.get('mode'), payload.get('song_id')
        if mode not in ('band', 'reference'):
            raise StudioError('Choose Live band or Reference.', 400)
        if not isinstance(song_id, str) or not song_id:
            raise StudioError('Choose a saved song.', 400)
        studio = self.studio
        songs = studio.songs
        studio._require_idle()
        if not studio.console.ip:
            raise StudioError('Connect the XR18 before preparing Showtime playback.', 409)
        if (studio._live_candidate() or studio.stereo_return.active or studio.room_exports.routing.active
                or mode == 'reference' and studio.armed):
            raise StudioError('Disarm and Return Live before preparing Showtime playback.', 409)
        options = self.settings(mode)
        song = await asyncio.to_thread(songs.saved_song, song_id)

        def initial_inputs():
            return file_stamps(self.input_paths(song, mode)), self.saved_chart(song, include_reference=mode == 'reference')

        inputs, preview = await asyncio.to_thread(initial_inputs)
        if mode == 'reference':
            if preview['map_revision'] is None:
                raise StudioError('A retained reference and matching timing map are required before preparing Reference.', 422)
            from .reference_mix import mix_options
            playback = await asyncio.to_thread(songs.reference.prepare_audio, song, mix_options(options), options['count_in'])
            files = playback.files()
        else:
            # The queue owns this timeline; the editor keeps its own bounded, expiring tokens.
            playback = await songs.prepare_timeline({'song': song, 'options': options, 'prepare_muted_voice': True})
            files = playback['timeline']['clips'].values()
        playback_stamps = await asyncio.to_thread(file_stamps, files, required=True)
        summary = {'id': uuid4().hex, 'song_id': song_id, 'mode': mode, 'count_in_bars': count_in(options['count_in']),
                   'chart_revision': preview['revision'], 'map_revision': preview['map_revision']}
        ready = ReadySong(summary, preview, song, options, playback, inputs, playback_stamps, studio.transport_generation)
        await asyncio.to_thread(self.verify_ready, ready)
        check()
        self.ready = ready

    def verify_ready(self, ready):
        songs = self.studio.songs
        try:
            paths = self.input_paths(ready.song, ready.summary['mode'])
            unchanged = (songs.saved_song(ready.song['id']) == ready.song and
                         file_stamps(paths) == ready.input_stamps and
                         file_stamps(ready.playback_stamps, required=True) == ready.playback_stamps)
        except (StudioError, OSError):
            unchanged = False
        if not unchanged:
            raise StudioError('The prepared song changed or is unavailable. Queue it again.', 409)

    def build_pack(self, song, source_key, audio_format):
        songs = self.studio.songs
        assets = {}
        storage = {}

        def idle():
            if self.studio.state != 'idle':
                raise StudioError('Practice downloads will update when Studio is idle.', 409)

        def include(path, content_type):
            idle()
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
        idle()
        clips, warnings = songs.speech.prepare(phrases, self.studio.config.sample_rate) if phrases else ({}, [])
        idle()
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
            idle()
            stems = load_stems(store, song, verify=True)
            if stems:
                root, stem_manifest = stems
                def include_chunks(pcm_root, chunks):
                    timing_keys = ('start_frame', 'frames', 'trim_start', 'encoded_frames')
                    return [{'asset': include(pcm_root / chunk['name'], 'application/octet-stream'),
                             **{key: chunk[key] for key in timing_keys if key in chunk}} for chunk in chunks]

                if audio_format == OPUS_FORMAT:
                    opus_root, chunks = opus_chunks(store.storage, root, stem_manifest, idle)
                    assets_for_chunks = include_chunks(opus_root, chunks)
                else:
                    with pcm_directory(store.storage, root, stem_manifest, idle, persist=True) as pcm_root:
                        assets_for_chunks = include_chunks(pcm_root, stem_manifest['chunks'])
                reference['pcm'] = {'generation': stem_manifest['generation'], 'sample_rate': stem_manifest['sample_rate'],
                    'frames': stem_manifest['frames'], 'gain': stem_manifest['pcm_gain'], 'channels': 12,
                    'chunks': assets_for_chunks}
                if audio_format == OPUS_FORMAT:
                    reference['pcm']['encoding'] = OPUS_FORMAT
        idle()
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
        except StudioError:
            paths = []
        else:
            paths = [folder / 'reference.webm', map_path, map_path.with_suffix('.alignment.json')]
        try:
            stamps = [(str(path), stamp) for path, stamp in file_stamps(paths).items()]
        except (OSError, StudioError):
            return None
        # Projection also consumes saved research evidence outside chart() and the source manifest.
        return digest([song, stamps])

    async def pack(self, song_id, audio_format=None, *, asset_request=False):
        cache_key = (song_id, audio_format)
        async with self.pack_lock:
            song = await asyncio.to_thread(self.studio.songs.saved_song, song_id)
            source_key = await asyncio.to_thread(self.pack_key, song)
            cached = self.packs.get(cache_key)
            if asset_request and source_key is not None and cached is not None and cached[0][0] == source_key:
                return cached[1:]
            archives = self.studio.songs.word_archives
            before = await asyncio.to_thread(archives.revision)
            arrangement = await asyncio.to_thread(self.studio.songs.playback_arrangement, song)
            key = (source_key, digest(arrangement))
            if source_key is None or cached is None or cached[0] != key:
                if self.studio.state != 'idle':
                    raise StudioError('Practice downloads will update when Studio is idle.', 409)
                projected = {**song, 'arrangement': arrangement}
                build = asyncio.create_task(asyncio.to_thread(self.build_pack, projected, key, audio_format))
                try:
                    cached = await asyncio.shield(build)
                except asyncio.CancelledError:
                    await asyncio.gather(build, return_exceptions=True)
                    raise
            # A changing input can yield a usable response but cannot certify a later catalogue check.
            # Refresh the receipt even on a manifest cache hit when the pack itself is identical.
            if (before is not None and source_key is not None and before == await asyncio.to_thread(archives.revision)
                    and source_key == await asyncio.to_thread(self.pack_key, song)):
                if len(self.packs) >= 64 and cache_key not in self.packs:
                    self.packs.pop(next(iter(self.packs)))
                self.packs[cache_key] = cached
                self.pack_revisions[cache_key] = (before, source_key, cached[1]['revision'])
            else:
                self.pack_revisions.pop(cache_key, None)
            return cached[1:]

    async def control(self, payload, token):
        manager = self.studio.personal_mixes
        action, command_id = payload.get('action'), payload.get('id')
        if not isinstance(command_id, str) or not 1 <= len(command_id) <= 64:
            raise StudioError('Choose a valid Showtime request identifier.', 400)
        async with self.command_lock:
            pairing = await manager.checked_pairing(token)
            if pairing.get('showtime_control') is not True:
                raise StudioError('This device can follow Showtime.', 403)
            key = pairing['id'], command_id
            signature = digest(payload)
            if key in self.commands:
                original, result = self.commands[key]
                if signature != original:
                    raise StudioError('This request identifier has already been used.', 409)
                return result

            def check_access():
                if manager.pairing(token).get('showtime_control') is not True:
                    raise StudioError('Showtime control was removed for this device.', 403)

            def check():
                check_access()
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
                    await asyncio.to_thread(self.verify_ready, ready)
                    check()
                return check_access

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
                options = ready.options if ready else self.settings(mode)
                if mode == 'reference':
                    if payload.get('accept_unverified') is not True:
                        raise StudioError('Acknowledge the unverified timing map before reference playback.', 422)
                    return_value = {'action': 'reference-start', 'song': song, 'options': options, 'accept_unverified': True}
                elif ready:
                    return_value = {'action': 'start'}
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
                    await songs.command(return_value, showtime_guard=check_transport,
                                        showtime_prepared=ready.playback if ready else None)
                    if ready:
                        run_id = songs.session['run_id']
                        songs.session['count_in_bars'] = ready.summary['count_in_bars']
                        revision, value = ready.chart['revision'], ready.chart['song']
                        self.chart_cache = run_id, revision, value
                        map_revision = ready.chart['map_revision']
                        self.word_chart_cache = (run_id, map_revision), value
                        if map_revision:
                            alignment = songs.reference.run['alignment']
                            key_for_map = (run_id, alignment['offset_seconds'], alignment['bpm'])
                            self.reference_cache = key_for_map, map_revision, ready.chart['reference']
                finally:
                    if action == 'play' and 'token' in return_value:
                        songs.prepared.pop(return_value['token'], None)
            result = {'state': self.snapshot()}
            self.commands[key] = signature, result
            if len(self.commands) > 256:
                self.commands.pop(next(iter(self.commands)))
            return result
