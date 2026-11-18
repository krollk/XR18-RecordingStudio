"""Build the XRSM-42 patch on a downloaded, verified installed runtime baseline."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import tarfile


def main():
    repo = Path(__file__).resolve().parents[1]
    root = repo / 'artifacts/xrsm-42'
    candidate = root / 'candidate'
    if candidate.exists():
        raise SystemExit('Candidate already exists; inspect it rather than overwriting.')
    candidate.mkdir()
    with tarfile.open(root / 'baseline.tar.gz') as archive:
        archive.extractall(candidate, filter='data')
    patch = root / 'runtime.patch'
    subprocess.run(['git', 'diff', '--binary', '--output=' + str(patch), 'HEAD', '--', 'studio',
                    ':(exclude)studio/static'], cwd=repo, check=True)
    # This directory lives beneath the working checkout. Prevent Git from
    # discovering the parent repository and silently skipping these paths.
    subprocess.run(['git', 'apply', '--no-index', str(patch)], cwd=candidate, check=True,
                   env={**os.environ, 'GIT_CEILING_DIRECTORIES': str(candidate.parent)})
    new = subprocess.run(['git', 'ls-files', '--others', '--exclude-standard', '--', 'studio'],
                         cwd=repo, check=True, capture_output=True, text=True).stdout.splitlines()
    for name in new:
        if name.endswith('.py'):
            target = candidate / name
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copy2(repo / name, target)
    shutil.copytree(repo / 'studio/static/ui', candidate / 'studio/static/ui', dirs_exist_ok=True)
    # Remove obsolete hashed UI assets from the candidate only.
    active_ui = {str(p.relative_to(repo / 'studio/static/ui')) for p in (repo / 'studio/static/ui').rglob('*') if p.is_file()}
    for path in (candidate / 'studio/static/ui').rglob('*'):
        if path.is_file() and str(path.relative_to(candidate / 'studio/static/ui')) not in active_ui:
            path.unlink()
    shutil.copytree(repo / 'engine', candidate / 'engine')
    shutil.copy2(repo / 'CMakeLists.txt', candidate)
    shutil.copytree(repo / 'deploy', candidate / 'deploy', ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copy2(repo / 'scripts/install_stem_release.py', candidate / 'install_stem_release.py')
    shutil.copy2(repo / 'scripts/qualify_reference_stems.py', candidate / 'qualify_reference_stems.py')
    manifest = {p.relative_to(candidate).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in candidate.rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    (root / 'candidate-hashes.json').write_text(json.dumps(manifest, indent=2))
    with tarfile.open(root / 'candidate.tar.gz', 'w:gz') as archive:
        for name in manifest:
            archive.add(candidate / name, arcname=name)
    print(root / 'candidate.tar.gz')


if __name__ == '__main__':
    main()
