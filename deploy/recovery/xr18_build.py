"""Bounded, on-disk build evidence. Run in the idle sampler, never on a request.

A match means the files agree with the staged record. It neither authenticates
that record nor identifies code already loaded in a process. Activation checks
the administrator-owned release manifest separately.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat


BASE = Path("/opt/xr18-studio")
HOST_ROOT = Path("/")
# Logical source names and their independent installed counterparts. Neither
# the release record nor a support request can choose a host file to read.
HOSTS = {
    "appliance": {"appliance-control.py": "libexec/xr18-appliance.py"},
    "share": {"share-control.py": "libexec/xr18-share-control.py"},
    "gateway": {"recovery/studio-upstream.py": "libexec/xr18-studio-upstream.py"},
    "recovery": {
        "recovery/recovery-api.py": "libexec/xr18-recovery-api.py",
        **{f"recovery/{name}": f"libexec/{name}" for name in (
            "xr18_build.py", "xr18_support.py", "xr18_history.py"
        )},
        **{f"recovery/{name}": f"share/xr18-gateway/recovery/{name}" for name in (
            "index.html", "recovery.css", "recovery.js"
        )},
    },
}
CORE = ("backend", "ui", "engine")
COMPONENTS = (*CORE, *HOSTS)
MIB = 1024 * 1024
# Python 3.11/3.12 Path.resolve raises RuntimeError for symlink loops.
UNAVAILABLE = (OSError, ValueError, RuntimeError)
RELEASE_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")


class _Deferred(Exception):
    pass


def _require_idle(idle):
    try:
        permitted = idle() if callable(idle) else idle
    except Exception:
        # A failed controller check must cancel the scan, even if its error
        # type would otherwise mean a single component was unreadable.
        raise _Deferred from None
    if permitted is not True:
        raise _Deferred


def _stamp(path):
    try:
        info = path.lstat()
        return (info.st_dev, info.st_ino, info.st_size, info.st_ctime_ns, info.st_mtime_ns)
    except OSError:
        return None


def _release_dir(release=None):
    if release is None:
        path = BASE / os.readlink(BASE / "current")
    elif isinstance(release, str) and RELEASE_NAME.fullmatch(release):
        path = BASE / "releases" / release
    else:
        raise ValueError
    if (path.parent != BASE / "releases" or not RELEASE_NAME.fullmatch(path.name)
            or path.resolve(strict=True) != path or not path.is_dir()):
        raise ValueError
    return path


def release_token():
    """Cheap internal cache invalidation for a switch or host installation.

    This does not detect every change within an immutable release tree. The
    caller should also refresh periodically when idle.
    """
    paths = [BASE / "current"]
    try:
        root = _release_dir()
        paths.extend(root / item for item in (
            "build.json", "xr18-engine", "studio", "studio/web.py", "studio/static/ui/index.html"
        ))
    except UNAVAILABLE:
        pass
    paths.extend(HOST_ROOT / "usr/local" / name for files in HOSTS.values() for name in files.values())
    return tuple(_stamp(path) for path in paths)


def _read(path, limit, idle, *, record=False):
    """No special files, links or unbounded reads, even if file length changes."""
    _require_idle(idle)
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb", buffering=0) as stream:
        start = os.fstat(fd)
        if not stat.S_ISREG(start.st_mode) or start.st_size > limit:
            raise ValueError
        if record:
            raw = stream.read(limit + 1)
            if len(raw) != start.st_size or os.fstat(fd).st_ctime_ns != start.st_ctime_ns:
                raise ValueError
            return raw
        digest = hashlib.sha256()
        remaining = start.st_size
        while remaining:
            _require_idle(idle)
            chunk = stream.read(min(remaining, 256 * 1024))
            if not chunk:
                raise ValueError
            digest.update(chunk)
            remaining -= len(chunk)
        if os.fstat(fd).st_ctime_ns != start.st_ctime_ns:
            raise ValueError
        return digest.hexdigest(), start.st_size


def _group(files):
    """Version 1 aggregate = SHA-256 of sorted [logical path, digest] JSON pairs."""
    if not files:
        raise ValueError
    return hashlib.sha256(json.dumps(sorted(files.items()), separators=(",", ":")).encode()).hexdigest()


def _hosts(idle, source=None):
    result = {}
    for component, entries in HOSTS.items():
        digests = {}
        try:
            for logical, installed in entries.items():
                path = source / "deploy" / logical if source else HOST_ROOT / "usr/local" / installed
                if path.resolve(strict=True) != path:
                    raise ValueError
                digests[logical] = _read(path, 2 * MIB, idle)[0]
            result[component] = _group(digests) if len(digests) > 1 else next(iter(digests.values()))
        except UNAVAILABLE:
            result[component] = None
    return result


def _release_id(name):
    return hashlib.sha256(name.encode()).hexdigest()


def build_record(name, files, source):
    """Build from actual copied release files and any supplied host sources."""
    backend = {k: v for k, v in files.items() if k.startswith("studio/") and not k.startswith("studio/static/")}
    ui = {k: v for k, v in files.items() if k.startswith("studio/static/")}
    return {
        "schema": 1, "state_format": 1, "release_id": _release_id(name),
        "components": {"backend": _group(backend), "ui": _group(ui), "engine": files["xr18-engine"],
                       **_hosts(True, source)},
    }


def _tree(root, component, idle):
    """Hash the actual directory, including added files absent from the record."""
    directory = root / ("studio" if component == "backend" else "studio/static")
    if directory.resolve(strict=True) != directory:
        raise ValueError
    files = {}
    pending = [directory]
    remaining = 64 * MIB
    entries = 0
    while pending:
        _require_idle(idle)
        with os.scandir(pending.pop()) as children:
            for child in children:
                path = Path(child.path)
                if component == "backend" and path == root / "studio/static":
                    continue
                entries += 1
                if entries > 2048 or len(path.relative_to(root).parts) > 16:
                    raise ValueError
                if child.is_dir(follow_symlinks=False):
                    pending.append(path)
                else:
                    digest, size = _read(path, remaining, idle)
                    remaining -= size
                    files[path.relative_to(root).as_posix()] = digest
    return _group(files)


def _expected(root, idle):
    try:
        raw = _read(root / "build.json", 4096, idle, record=True)
    except FileNotFoundError:
        return "legacy", {}
    data = json.loads(raw)
    if (not isinstance(data, dict) or type(data.get("schema")) is not int or data["schema"] != 1
            or type(data.get("state_format")) is not int or data["state_format"] != 1
            or not isinstance(data.get("components"), dict)):
        raise ValueError
    if not isinstance(data.get("release_id"), str) or not re.fullmatch(r"[0-9a-f]{64}", data["release_id"]):
        raise ValueError
    if data["release_id"] != _release_id(root.name):
        return "mixed", {}
    expected = {}
    for key in COMPONENTS:
        digest = data["components"].get(key)
        if digest is None and key in HOSTS:
            continue
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError
        expected[key] = digest
    return "matched", expected


def _report(state, release_id=None, observed=None, expected=None):
    components = {}
    for name in COMPONENTS:
        actual = (observed or {}).get(name)
        reference = (expected or {}).get(name)
        if actual is None:
            status = "unknown"
        elif reference is None:
            status = "observed"
        else:
            status = "matched" if actual == reference else "drift"
        components[name] = {"state": status, "sha256": actual, "expected_sha256": reference}
        if status == "drift":
            state = "mixed"
        elif state == "matched" and status != "matched":
            state = "unknown"
    return {"schema": 1, "state": state, "release_id": release_id, "components": components}


def build_report(*, idle=False, release=None):
    """Supply an inexpensive idle predicate for cancellation between chunks.

    By default inspect the current release. A local staging check may instead
    supply a release name. Only the digest of that identifier leaves here.
    """
    try:
        _require_idle(idle)
        token = release_token()
        observed = _hosts(idle)
        try:
            root = _release_dir(release)
        except UNAVAILABLE:
            return _report("unknown", observed=observed)
        try:
            state, expected = _expected(root, idle)
        except UNAVAILABLE:
            state, expected = "unknown", {}
        for name in CORE:
            try:
                if name == "engine":
                    observed[name] = _read(root / "xr18-engine", 96 * MIB, idle)[0]
                else:
                    observed[name] = _tree(root, name, idle)
            except UNAVAILABLE:
                observed[name] = None
        _require_idle(idle)
        if token != release_token():
            return _report("unknown")
        return _report(state, _release_id(root.name), observed, expected)
    except _Deferred:
        return _report("deferred")
