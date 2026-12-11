"""Rebuild portable PCM from the committed WAVs without changing its identity."""

from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from .reference_stems import SOURCES, digest, pack_pcm, reproducible_pcm
from .storage import StudioError, sync_dir


def cache_path(storage, root):
    return storage.safe(root.parent / ('.practice-pcm-' + root.name))


def matches(storage, root, entry):
    path = storage.safe(root / entry['name'])
    try:
        return path.is_file() and path.stat().st_size == entry['bytes'] and digest(path) == entry['sha256']
    except FileNotFoundError:
        return False


def rebuild(storage, root, manifest, destination, checkpoint):
    sources = [storage.safe(root / manifest['files'][name]['name']) for name in SOURCES]
    chunks = pack_pcm(destination, sources, manifest['frames'], manifest['pcm_gain'], checkpoint, lambda *_: None)
    if chunks != manifest['chunks']:
        raise StudioError('Rebuilt practice audio differs from the committed checksums.', 422)


@contextmanager
def pcm_directory(storage, root, manifest, checkpoint, *, persist=False):
    if not reproducible_pcm(storage, root, manifest):
        yield root
        return

    cache = cache_path(storage, root)
    if all(matches(storage, cache, chunk) for chunk in manifest['chunks']):
        yield cache
        return

    checkpoint()
    required = sum(chunk['bytes'] for chunk in manifest['chunks'])
    storage.check(storage.config.reserve_bytes + required + 1024**2)
    try:
        with tempfile.TemporaryDirectory(prefix='.practice-pcm-build-', dir=root.parent) as temporary:
            output = Path(temporary) / 'pcm'
            output.mkdir()
            rebuild(storage, root, manifest, output, checkpoint)
            if persist:
                checkpoint()
                if cache.exists():
                    shutil.rmtree(cache)
                output.rename(cache)
                sync_dir(cache.parent)
                output = cache
            yield output
    except (OSError, subprocess.SubprocessError):
        raise StudioError('Studio could not prepare practice PCM. Try downloading again.', 503) from None


def rehydrate(storage, root, manifest):
    """Restore legacy paths before switching to a release that requires them."""
    chunks = manifest['chunks']
    if reproducible_pcm(storage, root, manifest) and not all(matches(storage, root, chunk) for chunk in chunks):
        with pcm_directory(storage, root, manifest, lambda: None) as source:
            missing = [chunk for chunk in chunks if not matches(storage, root, chunk)]
            storage.check(storage.config.reserve_bytes + sum(chunk['bytes'] for chunk in missing) + 1024**2)
            for chunk in missing:
                path = storage.safe(root / chunk['name'])
                with tempfile.NamedTemporaryFile(dir=root, prefix='.pcm-restore-', delete=False) as stream:
                    stage = Path(stream.name)
                    try:
                        with (source / path.name).open('rb') as audio:
                            shutil.copyfileobj(audio, stream)
                        stream.flush()
                        os.fsync(stream.fileno())
                    except BaseException:
                        stream.close()
                        stage.unlink(missing_ok=True)
                        raise
                try:
                    stage.replace(path)
                finally:
                    stage.unlink(missing_ok=True)
            sync_dir(root)
    if not all(matches(storage, root, chunk) for chunk in chunks):
        raise StudioError('The generation has missing or damaged PCM. Restore it from backup before rollback.', 422)
