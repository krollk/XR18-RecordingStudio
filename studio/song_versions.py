"""Song checkpoints: fsync immutable files before publishing their journal heads."""
import copy
import json
import re
from itertools import islice
from uuid import uuid4

from . import reference_alignment, reference_verification
from .edits import EditConflict, digest
from .song_reference_store import digest as audio_digest
from .storage import StudioError, atomic_json, read_json, sync_dir, utcnow


class SongVersions:
    TIMING_LOOKBACK = 32

    def __init__(self, songs):
        self.songs = songs
        self.document = songs.document
        self.storage = songs.studio.storage
        self.store = songs.reference.store
        self.root = self.storage.root / '.song-versions'
        self.preserved = songs.studio.config.routing_backup.parent / 'song-history-preservation'

    def _mkdir(self, path):
        path = self.storage.safe(path)
        if not path.is_dir():
            self._mkdir(path.parent)
            path.mkdir(exist_ok=True)
            sync_dir(path.parent)

    def _write(self, path, value):
        try:
            path = self.storage.safe(path)
            size = len(json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
            self.storage.check(self.storage.config.reserve_bytes + size)
            self._mkdir(path.parent)
            atomic_json(path, value, compact=True)
        except OSError as error:
            raise StudioError('Could not write song version storage. No version was published.', 503) from error

    def _entry(self, song_id, key):
        if not isinstance(key, str) or not re.fullmatch('[a-f0-9]{32}', key):
            raise StudioError('Invalid song version.', 400)
        return self.storage.safe(self.root / 'entries' / digest(song_id) / (key + '.json'))

    def _blob(self, key):
        if not isinstance(key, str) or not re.fullmatch('[a-f0-9]{64}', key):
            raise StudioError('Damaged reference archive.', 422)
        return self.storage.safe(self.root / 'references' / (key + '.json'))

    def _audio(self, song):
        try:
            folder, _ = self.store.asset(song)
        except StudioError as error:
            if error.status != 422:
                raise
            manifest = (song.get('audio_quality') or {}).get('source_manifest') or {}
            return 'missing' if manifest.get('audio_sha256') else 'none'
        audio = self.storage.safe(folder / 'reference.webm')
        return 'retained' if audio.is_file() and audio_digest(audio) == folder.name else 'missing'

    def _paths(self, song):
        path = self.store.map_path(song)
        return {'beat_map': path, 'alignment': path.with_suffix('.alignment.json'),
                'listening_checks': reference_verification.record_path(self.store, song),
                'legacy_checks': path.with_suffix('.verification.json')}

    def _capture(self, song):
        try:
            paths = self._paths(song)
        except StudioError as error:
            if error.status != 422:
                raise
            return {}
        return {kind: read_json(self.storage.safe(path)) for kind, path in paths.items() if path.is_file()}

    def _legacy_reference(self, snapshot, current):
        # Only consider sidecars accessible to this song, using the historic
        # arrangement as the compatibility check. Never claim these were archived.
        song = {k: v for k, v in snapshot.items() if k != '_reference_workspace'}
        if current.get('_reference_workspace'):
            scoped = {**song, '_reference_workspace': current['_reference_workspace']}
            if self.store.status(scoped).get('timing') == 'unverified':
                song = scoped
        mapping = self.store.status(song)
        if mapping.get('timing') != 'unverified':
            return {}
        paths = self._paths(song)
        result = {'beat_map': self.store.validate_map(song, mapping)}
        try:
            aligned, revision = reference_alignment.load(self.store, song, mapping)
        except StudioError:
            return result
        if aligned.get('stale'):
            return result
        if revision:
            result['alignment'] = read_json(self.storage.safe(paths['alignment']))
        checks = reference_verification.status(self.store, song, mapping)
        if checks['sections']:
            result['listening_checks'] = {'method': 'checked-by-ear', 'sections': {
                sid: checks['section_bases'][sid] for sid in checks['sections']}}
        return result

    def stage(self, index, song, kind, *, reference=None, at=None, **details):
        blobs = None
        if kind != 'legacy':
            blobs = {}
            for name, value in (self._capture(song) if reference is None else reference).items():
                key = digest(value)
                path = self._blob(key)
                if not path.exists():
                    self._write(path, value)
                blobs[name] = key
        heads = index.setdefault('heads', {})
        key = digest([song, details, heads.get(song['id'])])[:32] if kind == 'legacy' else uuid4().hex
        path = self._entry(song['id'], key)
        if not path.exists():
            self._write(path, {
                'id': key, 'previous': heads.get(song['id']), 'kind': kind, 'at': at,
                'song': song, 'reference': blobs, **details,
            })
        heads[song['id']] = key
        return key

    def begin(self, current):
        index = self.document.version_index(current['revision'])
        if index.get('legacy_imported'):
            return index
        state = self.document.state()
        # Preserve surviving undo (including redo entries) before any new save
        # can trim it. The Pi preservation copy may contain entries aged out since.
        sources = []
        if self.document.journal.exists():
            sources.append(read_json(self.storage.safe(self.document.journal)))
        for path in sorted(self.preserved.glob('*.json')):
            if not path.is_symlink() and re.fullmatch(r'[a-f0-9]{64}\.json', path.name):
                sources.append(read_json(path))
        for raw in sources:
            path = self.storage.safe(self.root / 'legacy-journals' / (digest(raw) + '.json'))
            if not path.exists():
                self._write(path, raw)
        sources.append(state)
        entries = {entry['id']: entry for source in sources for entry in source['entries']}
        previous = {}
        for entry in sorted(entries.values(), key=lambda item: item['at'] or ''):
            for song in entry['value']['songs']:
                song_id = song['id']
                if previous.get(song_id) != song:
                    self.stage(index, song, 'legacy', at=entry['at'], source=entry['id'])
                    previous[song_id] = song
        index['legacy_imported'] = True
        return index

    def commit(self, current, *, index=None, action='save', label='Save song library'):
        if index is None:
            index = self.begin(current)
        try:
            return self.document.change(current['revision'], current['value'], label=label, action=action, versions=index)
        except OSError as error:
            raise StudioError('Could not confirm the song history journal write. Reopen the saved song before retrying.', 503) from error

    def minor(self, current, song, section_id, lanes):
        index = self.begin(current)
        section = next(s for s in song['arrangement']['sections'] if s['id'] == section_id)
        self.stage(index, song, 'minor', at=utcnow(), section=section['name'], lanes=lanes)
        return self.commit(current, index=index, label='Apply waveform listening review')

    def _history(self, index, song_id):
        key = index.get('heads', {}).get(song_id)
        seen = set()
        while key:
            if key in seen:
                raise StudioError('Song version archive contains a loop.', 422)
            seen.add(key)
            entry = read_json(self._entry(song_id, key))
            yield entry
            key = entry['previous']

    def recent_reference_maps(self, current, song_id, *, include_sidecars=False):
        index = self.document.version_index(current['revision'])
        for entry in islice(self._history(index, song_id), self.TIMING_LOOKBACK):
            key = (entry.get('reference') or {}).get('beat_map')
            if key:
                try:
                    mapping = self.store.validate_map(entry['song'], read_json(self._blob(key)))
                    if include_sidecars:
                        sidecars = {name: read_json(self._blob(blob)) for name, blob in entry['reference'].items()
                                    if name != 'beat_map'}
                        yield entry['song'], mapping, sidecars
                    else:
                        yield entry['song'], mapping
                except (StudioError, ValueError, OSError):
                    continue

    @staticmethod
    def _summary(entry):
        return {k: v for k, v in entry.items() if k not in ('song', 'reference', 'previous')} | {
            'title': entry['song']['title'], 'bpm': entry['song'].get('bpm')}

    def command(self, payload):
        self.songs.check_library_drive()
        current = self.document.read()
        action = payload['action']
        if action == 'version-major' and type(payload.get('full_audio_review', False)) is not bool:
            raise StudioError('Full audio review must be checked or unchecked.', 400)
        if action in ('version-major', 'version-restore', 'version-lyric-duplicate') and payload.get('revision') != current['revision']:
            raise EditConflict()
        song = next((s for s in current['value']['songs'] if s['id'] == payload.get('song_id')), None)
        if song is None:
            raise StudioError('Choose a saved song.', 404)
        index = self.begin(current)
        if action == 'version-list':
            self.commit(current, index=index)
            return {'revision': current['revision'], 'versions': [self._summary(e) for e in self._history(index, song['id'])]}
        if action == 'version-lyric-duplicate' or (action == 'version-major' and payload.get('full_audio_review') is True):
            from .song_book_review import remove_rows, unplaced_rows
            candidates = unplaced_rows(song)
            duplicate = action == 'version-lyric-duplicate'
            if duplicate:
                sid, row = payload.get('section_id'), payload.get('index')
                if (sid is not None and not isinstance(sid, str)) or type(row) is not int:
                    raise StudioError('Choose one unplaced lyric.', 422)
                target = (sid, 'lyrics', row)
                if target not in candidates or candidates[target] != payload.get('lyric'):
                    raise StudioError('This lyric changed or is already placed. Reopen the song book.', 409)
                candidates = {target: candidates[target]}
                line = candidates[target].get('line_number')
                label = f'source line {line}' if line else f'lyric {row + 1}'
                if sid is not None:
                    section = next(s for s in song['arrangement']['sections'] if s['id'] == sid)
                    label += f" in {section['name']}"
                reason = f'Before marking {label} as a duplicate'
            else:
                if payload.get('expected_unplaced') != [list(key) for key in candidates]:
                    raise StudioError('The unplaced entries changed. Reopen the saved chart and review them before saving a major revision.', 409)
                reason = 'Before full audio review'
            if candidates:
                self.stage(index, song, 'recovery', at=utcnow(), reason=reason)
                remove_rows(song, candidates)
            if duplicate:
                self.commit(current, index=index, label='Mark unplaced lyric as a duplicate')
                return self.songs.read()
            counts = {lane: sum(key[1] == lane for key in candidates) for lane in ('lyrics', 'chords')}
            key = self.stage(index, song, 'major', at=utcnow(), full_audio_review=True, removed=counts)
            self.commit(current, index=index, label='Save major revision after full audio review')
            return {'id': key, 'library': self.songs.read()}
        if action == 'version-major':
            key = self.stage(index, song, 'major', at=utcnow())
            self.commit(current, index=index)
            return {'id': key}
        entry = next((e for e in self._history(index, song['id']) if e['id'] == payload.get('version_id')), None)
        if entry is None:
            raise StudioError('Version not found for this song.', 404)
        snapshot = entry['song']
        reference = (self._legacy_reference(snapshot, song) if entry['reference'] is None else
                     {name: read_json(self._blob(key)) for name, key in entry['reference'].items()})
        audio = self._audio(snapshot)
        basis = digest([entry['id'], reference, audio])
        if action == 'version-preview':
            from .timing_timeline import lane_accepted
            sections = (snapshot.get('arrangement') or {}).get('sections', [])
            return {**self._summary(entry), 'revision': current['revision'], 'basis': basis, 'audio': audio,
                    'reference': list(reference), 'sections': len(sections), 'approved': {
                        lane: sum(lane_accepted(snapshot, section, lane) for section in sections)
                        for lane in ('chords', 'lyrics')}}
        if payload.get('basis') != basis:
            raise StudioError('Reference availability changed. Preview this version again before restoring.', 409)
        if audio == 'missing' and payload.get('song_only') is not True:
            raise StudioError('The recorded audio is missing. Confirm a song-only restore first.', 422)
        self.stage(index, song, 'recovery', at=utcnow(), reason='Before restore')
        restored = copy.deepcopy(snapshot)
        restored['_reference_workspace'] = uuid4().hex
        reference = reference if audio == 'retained' else {}
        if reference:
            paths = self._paths(restored)
            for name, value in reference.items():
                self._write(paths[name], value)
        self.stage(index, restored, 'restore', at=utcnow(), reference=reference, restored_from=entry['id'])
        songs = current['value']['songs']
        songs[songs.index(song)] = restored
        self.commit(current, index=index, label='Restore song version')
        return self.songs.read()
