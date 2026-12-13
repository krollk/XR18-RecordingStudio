"""Build a deterministic host maintenance archive. Does not install or start anything."""
import argparse
import hashlib
import io
from pathlib import Path
import tarfile

DEPLOY = Path(__file__).resolve().parents[1] / "deploy"
FILES = {
    "xr18-recovery.conf": "recovery/xr18-recovery.conf",
    "xr18_support.py": "recovery/xr18_support.py",
    "xr18_history.py": "recovery/xr18_history.py",
    "xr18_build.py": "recovery/xr18_build.py",
    "xr18-recovery.service": "recovery/xr18-recovery.service",
    "xr18-appliance.py": "appliance-control.py",
    "xr18-recovery-api.py": "recovery/recovery-api.py",
    "recovery/index.html": "recovery/index.html",
    "recovery/recovery.js": "recovery/recovery.js",
    "recovery/recovery.css": "recovery/recovery.css",
}


def package(destination):
    payload = {}
    for name, relative in FILES.items():
        path = DEPLOY / relative
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError(f"Expected a regular maintenance file at {relative}")
        data = path.read_bytes().replace(b"\r\n", b"\n")
        if name.endswith(".py"):
            compile(data, name, "exec")
        payload[name] = data

    payload["SHA256SUMS"] = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in sorted(payload.items())
    ).encode("ascii")
    with tarfile.open(destination, "x:") as archive:
        for name, data in sorted(payload.items()):
            item = tarfile.TarInfo(name)
            item.size = len(data)
            item.mode = 0o755 if name.endswith(".py") else 0o644
            archive.addfile(item, io.BytesIO(data))
    with tarfile.open(destination, "r:") as archive:
        if archive.getnames() != sorted(payload):
            raise ValueError("Unexpected maintenance contents")
        for member in archive:
            if not member.isfile() or archive.extractfile(member).read() != payload[member.name]:
                raise ValueError(f"Verification failed for {member.name}")
    print(hashlib.sha256(destination.read_bytes()).hexdigest(), destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    package(parser.parse_args().destination)
