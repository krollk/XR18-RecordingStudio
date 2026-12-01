"""Inventory and compact the Studio song checkpoint archive during maintenance."""

import argparse
from contextlib import contextmanager
from itertools import pairwise
import json
import os
from pathlib import Path
import re
import stat

from .backups import Backups, safe
from .config import Config
from .edits import Document, digest
from .reference_stems import load as load_stems
from .song_reference_store import ReferenceStore, digest as audio_digest
from .song_storage_backup import SongStorageBackup
from .song_versions import SongVersions
from .stem_storage import services_stopped
from .storage import Storage, StudioError, atomic_json, read_json, sync_dir


MIRROR = '.songs.json'
JOURNAL = '..songs.history.json'
ARCHIVE = '.song-versions'
REFERENCES = '.song-references'
PENDING = '.song-storage-transaction.json'
EVIDENCE = (
    'song-history-preservation', 'song-cloud-jobs', 'song-local-jobs',
    'song-playability', 'timing-repairs', 'reference-stem-jobs',
)
HASH = re.compile(r'[a-f0-9]{64}')
CHECKPOINT_ID = re.compile(r'[a-f0-9]{32}')


def file_stamp(info):
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def tree_files(root, path):
    path = safe(root, path.relative_to(root).as_posix())
    if not path.exists():
        return
    device = root.stat().st_dev
    pending = [path]
    while pending:
        item = pending.pop()
        info = item.lstat()
        if info.st_dev != device:
            raise StudioError(f'Unexpected filesystem within {path.name}.')
        if stat.S_ISDIR(info.st_mode):
            pending.extend(item.iterdir())
        elif stat.S_ISREG(info.st_mode):
            yield item
        else:
            raise StudioError(f'Unexpected file type within {path.name}.')


def category(name):
    parts = Path(name).parts
    if parts[0] == 'state':
        return 'song_evidence'
    if parts[1] != REFERENCES:
        return 'song_history' if parts[1] == ARCHIVE else 'song_library'
    if len(parts) >= 4 and parts[3] == 'stems':
        return 'reproducible_caches' if any(
            p.startswith(('.practice-', 'practice-')) for p in parts[4:]) else 'stems'
    if len(parts) >= 4 and parts[3] in ('reference.webm', 'manifest.json'):
        return 'reference_recordings'
    if any('cache' in p or p.endswith(('.pcm', '.wav')) for p in parts[3:]):
        return 'reference_derivatives'
    return 'timing_files'


def keep_chain(chain, major):
    if major is None:
        return chain
    limit = SongVersions.TIMING_LOOKBACK
    # Retain the original positions of all map-bearing entries in the lookup
    # window, so subsequent checkpoints still age them out at the same point.
    prefix = max((i + 1 for i, (_, entry) in enumerate(chain[:limit])
                  if (entry.get('reference') or {}).get('beat_map')), default=0)
    if major not in chain[:limit] and (major[1].get('reference') or {}).get('beat_map'):
        prefix = limit  # Keep a previously out-of-window Major out of the window.
    return chain[:prefix] + ([] if major in chain[:prefix] else [major])


def referenced_blobs(rows):
    return {key for _, entry in rows for key in (entry.get('reference') or {}).values()}


@contextmanager
def maintenance_lock(storage):
    import fcntl

    storage.check()
    fd = os.open(storage.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise StudioError('Another song storage operation is using the recording drive.') from error
        yield
    finally:
        os.close(fd)


class SongStorage:
    def __init__(self, storage, *, checkpoint=None):
        self.storage = storage
        self.root = storage.root
        self.state = storage.config.routing_backup.parent
        self.document = Document(self.root / MIRROR, {'version': 1, 'songs': []}, storage.safe)
        self.reference = ReferenceStore(storage, self.state)
        self.checkpoint = checkpoint or (lambda: services_stopped(storage))

    def pending(self):
        path = self.storage.safe(self.root / PENDING)
        return read_json(path)['review'] if path.exists() else None

    def mark_pending(self, plan):
        atomic_json(self.storage.safe(self.root / PENDING), {'review': digest(plan)}, compact=True)

    def clear_pending(self):
        self.storage.safe(self.root / PENDING).unlink(missing_ok=True)
        sync_dir(self.root)

    def files(self):
        for namespace, root, names in (
                ('recordings', self.root, (MIRROR, JOURNAL, ARCHIVE, REFERENCES)),
                ('state', self.state, EVIDENCE)):
            for name in names:
                for path in tree_files(root, root / name):
                    yield namespace + '/' + path.relative_to(root).as_posix(), path

    def library(self):
        state = self.document.state()
        journal = self.storage.safe(self.document.journal)
        raw = read_json(journal) if journal.is_file() else state
        current = raw['entries'][raw['cursor']]
        if raw != state or (self.document.path.is_file() and
                            current['value'] != read_json(self.storage.safe(self.document.path))):
            raise StudioError('The current song mirror and journal disagree. Resolve the journal before maintenance.')
        return raw, current['value']['songs']

    def entries(self, files):
        entries, blobs = {}, {}
        for name, path in files.items():
            parts = Path(name).parts
            if parts[:3] == ('recordings', ARCHIVE, 'entries') and len(parts) == 5:
                if not HASH.fullmatch(parts[3]) or not CHECKPOINT_ID.fullmatch(path.stem) or path.suffix != '.json':
                    raise StudioError('Unexpected entry path in the song version archive.')
                entry = read_json(path)
                previous = entry['previous']
                if (entry['id'] != path.stem or digest(entry['song']['id']) != parts[3] or
                        (previous is not None and (not isinstance(previous, str) or
                                                   not CHECKPOINT_ID.fullmatch(previous)))):
                    raise StudioError('Invalid entry identity in the song version archive.')
                entries[(parts[3], path.stem)] = name, entry
            if parts[:3] == ('recordings', ARCHIVE, 'references') and len(parts) == 4:
                if path.suffix == '.json' and HASH.fullmatch(path.stem):
                    blobs[path.stem] = name
        for key in referenced_blobs(entries.values()):
            if key not in blobs or digest(read_json(files[blobs[key]])) != key:
                raise StudioError('A checkpoint sidecar is missing or failed its fingerprint check.')
        return entries, blobs

    def chain(self, entries, song_id, head):
        chain, seen = [], set()
        owner = digest(song_id)
        while head:
            if head in seen or (owner, head) not in entries:
                raise StudioError('The song version chain is incomplete or contains a loop.')
            seen.add(head)
            row = entries[owner, head]
            chain.append(row)
            head = row[1]['previous']
        return chain

    def missing_assets(self, song, recording_verified):
        source = (song.get('audio_quality') or {}).get('source_manifest') or {}
        if not source.get('audio_sha256'):
            return []
        try:
            folder, _ = self.reference.asset(song)
        except StudioError:
            return ['reference manifest']
        missing = []
        audio = self.storage.safe(folder / 'reference.webm')
        if audio not in recording_verified:
            recording_verified[audio] = audio.is_file() and audio_digest(audio) == folder.name
        if not recording_verified[audio]:
            missing.append('reference recording')
        if not self.reference.map_path(song).is_file():
            missing.append('live timing map')
        if song.get('_reference_stems'):
            try:
                load_stems(self.reference, song)
            except (StudioError, OSError, ValueError, KeyError, TypeError):
                missing.append('stem generation')
        return missing

    def report(self):
        self.storage.check()
        files = dict(sorted(self.files()))
        stamps = {name: file_stamp(path.stat()) for name, path in files.items()}
        journal, songs = self.library()
        index = journal.get('song_versions', {})
        heads = index.get('heads', {}).copy()
        entries, blobs = self.entries(files)
        current = {song['id']: song for song in songs}
        rows, relink, removed = [], {}, {}
        recording_verified = {}
        blockers = [] if index.get('legacy_imported') else ['Legacy song history has not been imported.']
        for song_id in sorted(set(current) | heads.keys()):
            chain = self.chain(entries, song_id, heads.get(song_id))
            active = current.get(song_id)
            major = next((row for row in chain if row[1]['kind'] == 'major'), None)
            # Preserve inactive songs in case library Undo/Redo brings them back.
            kept = keep_chain(chain, major) if active is not None and not blockers else chain
            if active is not None:
                major_song = major[1]['song'] if major else None
                rows.append({
                    'id': song_id, 'title': active['title'], 'current_sha256': digest(active),
                    'checkpoints': len(chain), 'checkpoints_retained': len(kept),
                    'latest_major': major[1]['id'] if major else None,
                    'latest_major_at': major[1].get('at') if major else None,
                    'differs_from_major': active != major_song if major else None,
                    'current_missing': self.missing_assets(active, recording_verified),
                    'major_missing': [item for item in self.missing_assets(major_song, recording_verified)
                                      if item != 'live timing map' or
                                      not (major[1].get('reference') or {}).get('beat_map')] if major else [],
                })
            if len(kept) == len(chain):
                continue
            heads[song_id] = kept[0][1]['id']
            for (name, entry), successor in pairwise([*kept, (None, None)]):
                previous = successor[1]['id'] if successor[1] is not None else None
                if previous != entry['previous']:
                    relink[name] = previous
            keep_names = {name for name, _ in kept}
            removed.update({name: 'superseded checkpoint' for name, _ in chain if name not in keep_names})

        keep_blobs = referenced_blobs(row for row in entries.values() if row[0] not in removed)
        drop_blobs = referenced_blobs(row for row in entries.values() if row[0] in removed)
        for key in drop_blobs - keep_blobs:
            removed[blobs[key]] = 'sidecar used only by superseded checkpoints'
        if removed:
            for name, path in files.items():
                if (Path(name).parts[:3] == ('recordings', ARCHIVE, 'legacy-journals') and
                        path.suffix == '.json' and HASH.fullmatch(path.stem) and
                        digest(read_json(path)) == path.stem):
                    removed[name] = 'original legacy journal copied to verified archive'

        totals, reclaim = {}, []
        for name, path in files.items():
            info = path.stat()
            size = info.st_blocks * 512 if hasattr(info, 'st_blocks') else info.st_size
            group = category(name)
            totals[group] = totals.get(group, 0) + size
            if name in removed:
                reclaim.append({'path': name.removeprefix('recordings/'), 'reason': removed[name],
                                'allocated_bytes': size if info.st_nlink == 1 else 0})
        if stamps != {name: file_stamp(path.stat()) for name, path in self.files()}:
            raise StudioError('The song files changed during inventory. Run the report again.')
        return {
            'schema': 1, 'fingerprint': digest(stamps), 'songs': rows,
            'library_history_steps': len(journal['entries']), 'undo_cursor': journal['cursor'],
            'library_revision': journal['revision'], 'allocated_bytes': totals,
            'reclaim': reclaim, 'reclaimable_allocated_bytes': sum(row['allocated_bytes'] for row in reclaim),
            'archive_heads': heads, 'rewrite_previous': {name.removeprefix('recordings/'): value
                                                         for name, value in sorted(relink.items())},
            'blockers': blockers,
            'interrupted_review': self.pending(),
            'protected_media': 'Reference media, stem generations, caches and workspaces require separate ownership review.',
        }

    def reviewed(self, plan):
        if self.pending() is not None:
            raise StudioError('Song cleanup was interrupted. Recover using the original review before starting another.')
        if plan != self.report():
            raise StudioError('The song files or approved candidates changed. Generate a fresh report.')
        if plan['blockers'] or not plan['reclaim']:
            raise StudioError('The report has no approved reclaimable song files.')

    def prepare(self, plan, snapshot):
        self.reviewed(plan)
        return SongStorageBackup(self, snapshot).prepare(plan)

    def apply(self, plan, snapshot):
        self.checkpoint()
        self.reviewed(plan)
        backup = SongStorageBackup(self, snapshot)
        backup.verify(plan, compare_source=True)
        self.reviewed(plan)
        raw, _ = self.library()
        updated = self.with_heads(raw, plan)
        free_before = self.storage.check()
        backup.start(plan, raw, updated)
        self.mark_pending(plan)
        try:
            self.publish(plan, raw, updated)
            backup.complete()
            self.clear_pending()
        except (Exception, KeyboardInterrupt) as error:
            try:
                self.rollback(plan, snapshot)
            except (OSError, StudioError, ValueError, TypeError, KeyError) as recovery_error:
                raise StudioError(
                    f'Song cleanup failed ({error}). Recovery also failed ({recovery_error}). '
                    'Keep Studio stopped and recover the verified backup.'
                ) from recovery_error
            raise
        return {'allocated_bytes_removed': plan['reclaimable_allocated_bytes'],
                'free_bytes_before': free_before, 'free_bytes_after': self.storage.check(),
                'files_removed': len(plan['reclaim'])}

    @staticmethod
    def with_heads(raw, plan):
        return {**raw, 'song_versions': {**raw['song_versions'], 'heads': plan['archive_heads']}}

    def publish(self, plan, raw, updated):
        for name, previous in plan['rewrite_previous'].items():
            self.checkpoint()
            path = safe(self.root, name)
            atomic_json(path, {**read_json(path), 'previous': previous}, compact=True)
        self.checkpoint()
        if updated != raw:
            atomic_json(self.storage.safe(self.document.journal), updated, compact=True)
        entries, _ = self.entries(dict(self.files()))
        reachable = {name.removeprefix('recordings/') for song_id, head in plan['archive_heads'].items()
                     for name, _ in self.chain(entries, song_id, head)}
        if any(row['path'] in reachable for row in plan['reclaim']):
            raise StudioError('A proposed removal is still reachable from the published song archive.')
        for row in plan['reclaim']:
            self.checkpoint()
            path = safe(self.root, row['path'])
            path.unlink()
            sync_dir(path.parent)
        verified, _ = self.library()
        if verified != updated:
            raise StudioError('The published song journal did not match the reviewed plan.')
        self.report()  # Check links and shared sidecars again with the removed files absent.

    def rollback(self, plan, snapshot):
        self.checkpoint()
        if self.pending() not in (None, digest(plan)):
            raise StudioError('Recover the interrupted song cleanup using its original review.')
        return SongStorageBackup(self, snapshot).rollback(plan)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default='/etc/xr18-studio.toml')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--prepare', metavar='REVIEW', type=Path, help='Create and restore-test the pre-cleanup backup.')
    mode.add_argument('--apply', metavar='REVIEW', type=Path, help='Apply the exact reviewed list after backup.')
    mode.add_argument('--rollback', metavar='REVIEW', type=Path, help='Recover from backup before further song writes.')
    args = parser.parse_args()
    try:
        config = Config.load(args.config)
        maintenance = SongStorage(Storage(config))
        review = args.prepare or args.apply or args.rollback
        if review is None:
            print(json.dumps(maintenance.report(), indent=2))
            return 0
        plan = read_json(review)
        backups = Backups(maintenance.storage, maintenance.state)
        with maintenance_lock(maintenance.storage), backups.mounted() as mount:
            root = safe(mount, 'xr18-song-storage')
            snapshot = safe(root, digest(plan))
            if args.prepare:
                result = maintenance.prepare(plan, snapshot)
            elif args.apply:
                result = maintenance.apply(plan, snapshot)
            else:
                result = maintenance.rollback(plan, snapshot)
        print(json.dumps({'review': digest(plan), 'result': result}, indent=2))
        return 0
    except (OSError, StudioError, ValueError, TypeError, KeyError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
