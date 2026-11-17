"""Derived timing metadata. Job JSON and review audio remain authoritative."""
import re

from .storage import atomic_json, read_json


def file_stamp(stat):
    return [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]


def read_cache(path):
    try:
        value = read_json(path)
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def write_cache(path, value):
    try:
        atomic_json(path, value, compact=True)
    except OSError:
        # Derived data can be rebuilt. It must not prevent the editor opening.
        pass


def _ready_job_key(path):
    job = read_json(path)
    if job.get('version') != 2 or job.get('status') != 'ready':
        return None
    key = [job['song']['id'], job['revision'], job['section_ids']]
    return key if _valid_key(key) else None


def _valid_key(key):
    return key is None or (
        isinstance(key, list) and len(key) == 3 and isinstance(key[0], str)
        and isinstance(key[1], str) and isinstance(key[2], list)
        and all(isinstance(section, str) for section in key[2])
    )


def matching_timing_jobs(root, song_id, section_id, revision):
    """Return candidate IDs newest first, parsing only new or changed job files."""
    index_path = root / 'job-index-v1.json'
    previous = read_cache(index_path)
    current = {}
    matches = []
    for path in root.glob('*/job.json'):
        job_id = path.parent.name
        if not re.fullmatch(r'[0-9a-f]{32}', job_id):
            continue
        try:
            stamp = file_stamp(path.stat())
            entry = previous.get(job_id)
            if (
                isinstance(entry, list) and len(entry) == 2
                and entry[0] == stamp and _valid_key(entry[1])
            ):
                key = entry[1]
            else:
                key = _ready_job_key(path)
                if file_stamp(path.stat()) != stamp:
                    continue
        except (OSError, ValueError, AttributeError, KeyError, TypeError):
            # A missing or damaged historical job should not block other jobs.
            continue
        current[job_id] = [stamp, key]
        if key is not None and key[:2] == [song_id, revision] and section_id in key[2]:
            matches.append((stamp[3], job_id))
    if current != previous and root.is_dir():
        write_cache(index_path, current)
    return [job_id for _, job_id in sorted(matches, key=lambda item: item[0], reverse=True)]
