"""Read-only song metadata benchmark; no engine connection, writes or song output.

Run with the installed Python environment and --source pointing to its release.
An optional --candidate directory overlays only candidate studio modules in this
process. Nothing is installed. Run only while the appliance is idle.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace
import urllib.request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True)
    parser.add_argument('--candidate')
    parser.add_argument('--config', default='/etc/xr18-studio.toml')
    args = parser.parse_args()
    def idle():
        with urllib.request.urlopen('http://127.0.0.1:8080/api/status', timeout=5) as response:
            value = json.load(response)
        if value['state'] != 'idle' or value.get('armed'):
            raise SystemExit('Benchmark stopped: transport is busy.')
    idle()
    sys.path.insert(0, str(Path(args.source).resolve()))
    import studio
    if args.candidate:
        studio.__path__.insert(0, str(Path(args.candidate).resolve()/'studio'))
    from studio.config import Config
    from studio.storage import Storage
    from studio.songs import Songs
    config = Config.load(args.config)
    songs = Songs(SimpleNamespace(config=config, storage=Storage(config)))
    def fingerprints():
        return [hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
                for path in (songs.document.path, songs.document.journal)]
    before = fingerprints()
    result = {}
    for name in ('read', 'catalog'):
        if not hasattr(songs, name): continue
        samples = []
        for _ in range(5):
            idle()
            started = time.perf_counter()
            value = getattr(songs, name)()
            encoded = json.dumps(value).encode()
            samples.append(round((time.perf_counter()-started)*1000, 2))
            time.sleep(.2)
        result[name] = {'ms_including_json': samples, 'bytes': len(encoded), 'songs': len(value['songs'])}
    result['metadata_unchanged'] = fingerprints() == before
    idle()
    print(json.dumps(result))
    if not result['metadata_unchanged']: raise SystemExit('Metadata changed during observation; discard comparison.')


if __name__ == '__main__':
    main()
