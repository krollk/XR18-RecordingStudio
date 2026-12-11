"""Report disk use, reclaim reproducible practice audio, and prepare for rollback."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from . import practice_opus, practice_pcm, reference_stems as stems
from .config import Config
from .stem_jobs import local_outputs
from .storage import Storage, StudioError, atomic_json, sync_dir

HASH = re.compile(r'[0-9a-f]{64}')
JOB_DIR = re.compile(r'stem-work-([0-9a-f]{32})')
PRACTICE_SCRATCH = re.compile(r'\.practice-(?:build|pcm-build|check)-[a-z0-9_]{8}')
RAW_NAMES = {name + '.raw' for name in ('original', 'other-combined', 'peak-scan', *stems.CLOUD_SOURCES)}
RAW_NAMES.update(name + '-48.raw' for name in stems.SOURCES)


def allocated(path, device=None):
    if path.is_symlink():
        return 0
    try:
        info = path.stat()
    except FileNotFoundError:
        return 0
    if device is not None and info.st_dev != device:
        return 0
    if not path.is_dir():
        return getattr(info, 'st_blocks', 0) * 512 if hasattr(info, 'st_blocks') else info.st_size
    try:
        return sum(allocated(child, info.st_dev) for child in path.iterdir())
    except FileNotFoundError:
        return 0


def library_bindings(storage):
    def bindings(path):
        with storage.safe(path).open(encoding='utf-8') as stream:
            value = json.load(stream)
        pending = [value]
        result = set()
        while pending:
            entry = pending.pop()
            if isinstance(entry, dict):
                binding = entry.get('_reference_stems')
                if binding is not None:
                    stems.validate_binding(binding)
                    result.add((binding['audio_sha256'], binding['generation']))
                pending.extend(entry.values())
            elif isinstance(entry, list):
                pending.extend(entry)
        return result

    current = storage.root / '.songs.json'
    versions = storage.safe(storage.root / '.song-versions')
    history = [storage.root / '..songs.history.json', *versions.glob('entries/*/*.json'),
               *versions.glob('legacy-journals/*.json')]
    return (bindings(current) if current.is_file() else set(),
            {binding for path in history if path.is_file() for binding in bindings(path)})


def verify_wavs(storage, root, manifest):
    if not all(practice_pcm.matches(storage, root, entry) for entry in manifest['files'].values()):
        raise StudioError('Playback WAVs failed their committed checksums.', 422)


def compact(storage, root, manifest, checkpoint):
    paths = [storage.safe(root / chunk['name']) for chunk in manifest['chunks']]
    verify_wavs(storage, root, manifest)
    if not any(path.exists() for path in paths):
        if not stems.reproducible_pcm(storage, root, manifest):
            raise StudioError('No retained PCM or verified reconstruction recipe.', 422)
        return 0
    storage.check(storage.config.reserve_bytes + sum(c['bytes'] for c in manifest['chunks']) + 1024**2)
    with tempfile.TemporaryDirectory(prefix='.practice-check-', dir=root.parent) as temporary:
        practice_pcm.rebuild(storage, root, manifest, Path(temporary), checkpoint)
    checkpoint()
    reclaimed = sum(allocated(path) for path in paths)
    atomic_json(root / stems.PCM_RECIPE, stems.pcm_recipe(manifest))
    for path in paths:
        path.unlink(missing_ok=True)
    sync_dir(root)
    return reclaimed


def remove_cache(storage, path):
    path = storage.safe(path)
    if not path.is_dir():
        return 0
    # Refuse to traverse another filesystem even inside an exact cache name.
    device = storage.drive.stat().st_dev
    if path.is_mount():
        raise StudioError('Cache is a separate mount.', 422)
    for location, dirs, files in os.walk(path):
        folder = Path(location)
        if folder.stat().st_dev != device or any((folder / name).is_mount() for name in dirs + files):
            raise StudioError('Cache contains a separate mount.', 422)
    size = allocated(path)
    shutil.rmtree(path)
    sync_dir(path.parent)
    return size


def workspace_scratch(storage, ref, state):
    jobs = {}
    for path in (state / 'reference-stem-jobs').glob('*.json'):
        if not path.is_symlink() and HASH.fullmatch(path.stem):
            job = json.loads(path.read_text())
            jobs[(job.get('audio_sha256'), job.get('id'))] = job
    for path in sorted(ref.glob('*/stem-work-*')):
        match = JOB_DIR.fullmatch(path.name)
        if not match or not HASH.fullmatch(path.parent.name) or not path.is_dir():
            continue
        storage.safe(path)
        job = jobs.get((path.parent.name, match[1]), {})
        status = job.get('status')
        disposable = status in {'ready', 'stale', 'cancelled'} and not job.get('resume_available')
        raw = [storage.safe(child) for child in path.iterdir() if child.name in RAW_NAMES and child.is_file()]
        # A failed conversion can always rebuild its raw intermediates from its
        # exact input and downloads. Preserve the downloads and prediction state.
        fmt = job.get('output_format', 'wav')
        scratch = raw if status == 'failed' and fmt in ('wav', 'mp3') and local_outputs(path, fmt) else []
        yield path, status, disposable, scratch


def maintain(storage, state, mode, selected, checkpoint):
    free_before = storage.check()
    refs = storage.safe(storage.root / '.song-references')
    current, history = library_bindings(storage)
    library = {'recorded_sessions': 0, 'song_references': 0, 'song_versions': 0, 'other_library_files': 0}
    device = storage.drive.stat().st_dev
    for path in storage.root.iterdir() if storage.root.is_dir() else ():
        category = {'.song-references': 'song_references', '.song-versions': 'song_versions'}.get(path.name)
        if category is None:
            category = 'recorded_sessions' if path.is_dir() and not path.name.startswith('.') else 'other_library_files'
        library[category] += allocated(path, device)
    result = {'mode': mode, 'usb_free_bytes_before': free_before,
              'system_free_bytes_before': shutil.disk_usage(state).free,
              'recordings_allocated_bytes': sum(library.values()), 'recordings_breakdown': library,
              'state_allocated_bytes': {path.name: allocated(path) for path in sorted(state.iterdir())},
              'generations': [], 'workspaces': [], 'reclaimed_bytes': 0, 'errors': []}
    found = set()
    for path in sorted(refs.glob('*/stems/*/manifest.json')):
        root = path.parent
        ref = root.parent.parent.name
        key = root.name
        if not HASH.fullmatch(ref) or not HASH.fullmatch(key) or (selected and key not in selected):
            continue
        found.add(key)
        try:
            manifest = stems.read_manifest(storage, root, {'audio_sha256': ref, 'generation': key})
            caches = [practice_pcm.cache_path(storage, root), practice_opus.cache_path(storage, root)]
            pcm_bytes = sum(allocated(storage.safe(root / c['name'])) for c in manifest['chunks'])
            qualified = stems.reproducible_pcm(storage, root, manifest)
            result['generations'].append({
                'generation': key, 'audio_sha256': ref,
                'binding': 'current' if (ref, key) in current else 'historical' if (ref, key) in history else 'unreferenced',
                'wav_allocated_bytes': sum(allocated(storage.safe(root / f['name'])) for f in manifest['files'].values()),
                'retained_pcm_bytes': pcm_bytes, 'pcm_reproduction_verified': qualified,
                'reclaimable_bytes': sum(map(allocated, caches)) + (pcm_bytes if qualified else 0),
                'pcm_candidate_bytes': 0 if qualified else pcm_bytes,
            })
            if mode == 'apply':
                result['reclaimed_bytes'] += compact(storage, root, manifest, checkpoint)
                for cache in caches:
                    checkpoint()
                    result['reclaimed_bytes'] += remove_cache(storage, cache)
            elif mode == 'rehydrate':
                verify_wavs(storage, root, manifest)
                checkpoint()
                practice_pcm.rehydrate(storage, root, manifest)
        except (StudioError, OSError, ValueError, TypeError, KeyError, OverflowError, subprocess.SubprocessError) as error:
            result['errors'].append({'generation': key, 'error': str(error) or 'Invalid stem manifest.'})

    for key in sorted(selected - found):
        result['errors'].append({'generation': key, 'error': 'Generation not found.'})
    if not selected and mode != 'rehydrate':
        for path, status, disposable, scratch in workspace_scratch(storage, refs, state):
            size = allocated(path)
            result['workspaces'].append({'path': str(path.relative_to(storage.root)), 'status': status,
                                         'allocated_bytes': size,
                                         'reclaimable_bytes': size if disposable else sum(map(allocated, scratch))})
            if mode == 'apply':
                checkpoint()
                if disposable:
                    result['reclaimed_bytes'] += remove_cache(storage, path)
                else:
                    for file in scratch:
                        size = allocated(file)
                        file.unlink(missing_ok=True)
                        result['reclaimed_bytes'] += size
                    if scratch:
                        sync_dir(path)
        for path in sorted(refs.glob('*/stems/.practice-*')):
            if (HASH.fullmatch(path.parent.parent.name) and PRACTICE_SCRATCH.fullmatch(path.name)
                    and not path.is_symlink() and path.is_dir()):
                storage.safe(path)
                size = allocated(path)
                result['workspaces'].append({'path': str(path.relative_to(storage.root)), 'status': 'practice-scratch',
                                             'allocated_bytes': size, 'reclaimable_bytes': size})
                if mode == 'apply':
                    checkpoint()
                    result['reclaimed_bytes'] += remove_cache(storage, path)
    result['reclaimable_bytes_before'] = sum(item['reclaimable_bytes'] for section in ('generations', 'workspaces')
                                             for item in result[section])
    result['usb_free_bytes_after'] = storage.check()
    result['system_free_bytes_after'] = shutil.disk_usage(state).free
    return result


def check_legacy_release(storage, target):
    if not target.is_dir() or (target / 'studio' / 'practice_pcm.py').is_file():
        return
    storage.check()
    refs = storage.safe(storage.root / '.song-references')
    for path in refs.glob(f'*/stems/*/{stems.PCM_RECIPE}'):
        root = path.parent
        if not HASH.fullmatch(root.name) or not HASH.fullmatch(root.parent.parent.name):
            continue
        try:
            manifest = stems.read_manifest(storage, root, {
                'audio_sha256': root.parent.parent.name, 'generation': root.name,
            })
            for chunk in manifest['chunks']:
                file = storage.safe(root / chunk['name'])
                if file.stat().st_size != chunk['bytes']:
                    raise ValueError()
        except (OSError, KeyError, TypeError, ValueError, OverflowError):
            raise StudioError('Rehydrate reference practice PCM before installing this older release.', 409) from None


def services_stopped(storage):
    storage.check()
    try:
        result = subprocess.run(['systemctl', 'show', '-p', 'ActiveState', '--value',
                                 'xr18-web.service', 'xr18-engine.service'],
                                check=True, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        raise StudioError('Could not verify that the Studio services are stopped.', 503) from None
    states = result.stdout.split()
    if len(states) != 2 or any(state != 'inactive' for state in states):
        raise StudioError('Stop both Studio services before changing recording files.', 409)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default='/etc/xr18-studio.toml')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--apply', action='store_true', help='Reclaim verified PCM and disposable work files.')
    mode.add_argument('--rehydrate', action='store_true', help='Restore original PCM paths before rollback.')
    parser.add_argument('--generation', action='append', default=[], help='Limit the operation to this generation ID.')
    args = parser.parse_args()
    if any(not HASH.fullmatch(key) for key in args.generation):
        parser.error('a generation ID must be 64 lower-case hexadecimal characters')
    config = Config.load(args.config)
    storage = Storage(config)
    action = 'apply' if args.apply else 'rehydrate' if args.rehydrate else 'report'

    def checkpoint():
        if action != 'report':
            services_stopped(storage)

    try:
        checkpoint()
        result = maintain(storage, config.routing_backup.parent, action, set(args.generation), checkpoint)
    except (OSError, StudioError, ValueError) as error:
        parser.exit(1, f'{error}\n')
    print(json.dumps(result, indent=2))
    return int(bool(result['errors']))


if __name__ == '__main__':
    raise SystemExit(main())
