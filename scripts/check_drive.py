"""Check a mounted recording drive without changing existing files."""
import argparse
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from studio.config import Config
from studio.storage import Storage, atomic_json, read_json, sync_dir


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--drive", default="/mnt/xr18")
    parser.add_argument("--uuid", required=True)
    args = parser.parse_args()
    storage = Storage(Config(drive=Path(args.drive), drive_uuid=args.uuid))
    free = storage.check()
    sync_dir(storage.drive)
    with tempfile.TemporaryDirectory(prefix=".xr18-check-", dir=storage.drive) as temporary:
        path = Path(temporary) / "commit.json"
        atomic_json(path, {"generation": 1})
        atomic_json(path, {"generation": 2})
        if read_json(path) != {"generation": 2}:
            raise RuntimeError("Atomic replacement check failed")
        sync_dir(Path(temporary))
    sync_dir(storage.drive)
    print(f"Drive UUID, free space, write, atomic replacement, and directory sync passed; {free} bytes free")


if __name__ == "__main__":
    main()
