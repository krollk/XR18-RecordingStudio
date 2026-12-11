"""Verified pre-maintenance archive and recovery for song checkpoint cleanup."""

from dataclasses import replace
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from .backups import Backups, safe
from .edits import digest
from .engine import Engine
from .storage import Storage, StudioError, atomic_json, read_json, sync_dir, utcnow


class SongStorageBackup:
    def __init__(self, maintenance, root):
        self.maintenance = maintenance
        self.root = Path(root)
        self.backups = Backups(maintenance.storage, maintenance.state)
        self.manifest = safe(self.root, 'snapshot.json')
        self.transaction = safe(self.root, 'transaction.json')

    def prepare(self, plan):
        if self.root.exists():
            raise StudioError('This review already has a backup. Use it or generate a fresh review.')
        self.root.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        sync_dir(self.root.parent.parent)
        source = dict(self.maintenance.files())
        size = sum(path.stat().st_size for path in source.values())
        if shutil.disk_usage(self.root.parent).free < 2 * size:
            raise StudioError('The backup drive needs space for the archive and its disposable restore.')
        with TemporaryDirectory(prefix='.song-backup-', dir=self.root.parent) as scratch:
            temporary = Path(scratch)
            staged = temporary / 'snapshot'
            restored = temporary / 'restored'
            staged.mkdir(mode=0o700)
            verified = {}
            for name, path in source.items():
                archived = safe(staged, 'files/' + name)
                info, _ = self.backups.copy_file(path, archived)
                duplicate, _ = self.backups.copy_file(archived, safe(restored, name))
                if info != duplicate:
                    raise StudioError('The disposable restore did not match its backup.')
                verified[name] = info
            self.restore_check(plan, restored)
            self.maintenance.reviewed(plan)
            atomic_json(staged / 'snapshot.json', {
                'review': digest(plan), 'restored_at': utcnow(), 'files': verified,
            }, compact=True)
            for folder, _, _ in os.walk(staged, topdown=False):
                sync_dir(Path(folder))
            staged.rename(self.root)
            sync_dir(self.root.parent)
        return {'files_verified': len(verified), 'bytes_verified': size}

    def restore_check(self, plan, root):
        from .service import Studio

        config = replace(self.maintenance.storage.config, drive=root, require_mount=False,
                         routing_backup=root / 'state' / 'routing-backup.json', reserve_bytes=0)
        restored = type(self.maintenance)(Storage(config), checkpoint=lambda: None)
        report = restored.report()
        for key in ('songs', 'library_revision', 'library_history_steps', 'undo_cursor',
                    'archive_heads', 'rewrite_previous'):
            if report[key] != plan[key]:
                raise StudioError('The disposable song library did not match the reviewed metadata.')
        if [(row['path'], row['reason']) for row in report['reclaim']] != [
                (row['path'], row['reason']) for row in plan['reclaim']]:
            raise StudioError('The disposable song library produced a different list of candidates.')
        raw, _ = restored.library()
        restored.publish(plan, raw, restored.with_heads(raw, plan))
        songs = Studio(config, Engine(config.socket)).songs
        versions = songs.versions
        for row in plan['songs']:
            if key := row['latest_major']:
                selection = {'song_id': row['id'], 'version_id': key}
                saved = read_json(versions._entry(row['id'], key))
                preview = versions.command({'action': 'version-preview', **selection})
                song_only = bool({'reference recording', 'reference manifest'}.intersection(row['major_missing']))
                if song_only != (preview['audio'] == 'missing'):
                    raise StudioError('A restored Major has different recording availability from the reviewed report.')
                versions.command({
                    'action': 'version-restore', **selection, 'revision': preview['revision'],
                    'basis': preview['basis'], 'song_only': song_only,
                })
                song = songs.saved_song(row['id'])
                if {**song, '_reference_workspace': None} != {**saved['song'], '_reference_workspace': None}:
                    raise StudioError('A Major did not restore the archived song on the disposable copy.')
                if preview['audio'] == 'retained':
                    paths = versions._paths(song)
                    for name, blob in (saved.get('reference') or {}).items():
                        if digest(read_json(paths[name])) != blob:
                            raise StudioError('A Major did not restore an archived timing file.')

    def verify(self, plan, *, compare_source=False, names=None):
        manifest = read_json(self.manifest)
        if manifest['review'] != digest(plan) or not manifest['restored_at']:
            raise StudioError('Use the backup verified against this exact review.')
        files = manifest['files']
        source = dict(self.maintenance.files()) if compare_source else None
        if source is not None and source.keys() != files.keys():
            raise StudioError('The backed-up file list differs from the approved song files.')
        for name in files if names is None else names:
            info = files[name]
            archived = safe(self.root, 'files/' + name)
            if archived.stat().st_size != info['bytes'] or self.backups.hash_file(archived) != info['sha256']:
                raise StudioError('The verified song backup changed or is damaged.')
            if source is not None and self.backups.hash_file(source[name]) != info['sha256']:
                raise StudioError('A live song file changed after the backup.')
        return files

    def start(self, plan, before, after):
        if self.transaction.exists():
            raise StudioError('This review already has a transaction. Check its status or recover it first.')
        atomic_json(self.transaction, {
            'review': digest(plan), 'phase': 'in-progress',
            'initial_journal': digest(before), 'published_journal': digest(after),
        }, compact=True)

    def complete(self):
        transaction = read_json(self.transaction)
        atomic_json(self.transaction, {**transaction, 'phase': 'complete'}, compact=True)

    def rollback(self, plan):
        transaction = read_json(self.transaction)
        if transaction['review'] != digest(plan):
            raise StudioError('This backup does not match the song cleanup transaction.')
        maintenance = self.maintenance
        journal = digest(read_json(maintenance.document.journal))
        names = {row['path'] for row in plan['reclaim']} | plan['rewrite_previous'].keys()
        names = [*sorted(names), maintenance.document.journal.name]
        files = self.verify(plan, names=['recordings/' + name for name in names])
        saved_mirror = files['recordings/' + maintenance.document.path.name]['sha256']
        if (journal not in (transaction['initial_journal'], transaction['published_journal']) or
                self.backups.hash_file(maintenance.document.path) != saved_mirror):
            raise StudioError('Studio song writes followed this cleanup. Recover the archive on a separate copy.')
        for name in names:
            archived = safe(self.root, 'files/recordings/' + name)
            target = safe(maintenance.root, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_file() and self.backups.hash_file(target) == files['recordings/' + name]['sha256']:
                continue
            maintenance.checkpoint()
            with TemporaryDirectory(prefix='.song-restore-', dir=target.parent) as scratch:
                temporary = Path(scratch) / 'restored'
                copied, _ = self.backups.copy_file(archived, temporary)
                if copied != files['recordings/' + name]:
                    raise StudioError('The backup changed during song recovery.')
                os.replace(temporary, target)
                sync_dir(target.parent)
        maintenance.library()
        maintenance.clear_pending()
        self.transaction.unlink()
        sync_dir(self.root)
        return {'files_restored_or_verified': len(names)}
