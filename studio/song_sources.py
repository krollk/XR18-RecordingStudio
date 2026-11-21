"""Bounded public LRC retrieval. Lyrics stay out of model inputs.

The model selects a release and assigns source onsets to sections. Text is
attached only after an exact, complete onset match; no guessed alignment.
"""
import copy
import json
import math
import re
import time
import unicodedata

import aiohttp

ORIGIN = "https://lrclib.net"
USER_AGENT = "XR18-RecordingStudio/0.1 (https://github.com/krollk/XR18-RecordingStudio)"
REMIX_EDITION = re.compile(r"\bre[\s-]*mixx?\b", re.IGNORECASE)
_cache = {}
_retry_at = 0.0


def normalized(value):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", value).casefold()))


def same_artist(left, right):
    """Allow one optional leading article, never fuzzy/substring artist matches."""
    return normalized(left).removeprefix("the ") == normalized(right).removeprefix("the ")


def is_remix_edition(value):
    return bool(REMIX_EDITION.search(value))


def parse_lrc(value, duration):
    if not isinstance(value, str) or len(value) > 64000:
        return []
    offset = re.findall(r"\[offset:([+-]?\d+)\]", value, re.I)
    # An offset's sign is interpreted inconsistently by players. Do not guess.
    if any(int(item) != 0 for item in offset):
        return []
    rows = []
    stamp = re.compile(r"\[(\d{1,3}):([0-5]\d(?:\.\d{1,3})?)\]")
    for line in value.splitlines():
        matches = list(stamp.finditer(line))
        if not matches:
            continue
        text = stamp.sub("", line).strip()
        if not text or text in ("♪", "♫", "♪♪", "♫♫"):
            continue
        if len(text) > 2000:
            return []
        for match in matches:
            seconds = round(int(match[1]) * 60 + float(match[2]), 3)
            if not 0 <= seconds < duration:
                return []
            rows.append({"text": text, "start_seconds": seconds})
    rows.sort(key=lambda item: item["start_seconds"])
    return rows if 0 < len(rows) <= 512 else []


def candidates_from_records(records, query):
    if not isinstance(records, list):
        return []
    result = []
    for record in records[:20]:
        if not isinstance(record, dict):
            continue
        if any(not isinstance(record.get(field), str) or len(record[field]) > 300
               for field in ("trackName", "artistName", "albumName")):
            continue
        if normalized(record["trackName"]) != normalized(query["title"]) or not same_artist(record["artistName"], query["artist"]):
            continue
        duration, identifier = record.get("duration"), record.get("id")
        if type(identifier) is not int or identifier <= 0 or type(duration) not in (int, float) or not math.isfinite(duration) or not 0 < duration <= 3600:
            continue
        rows = parse_lrc(record.get("syncedLyrics"), duration)
        if rows:
            result.append({"id": identifier, "title": record["trackName"], "artist": record["artistName"],
                           "album": record["albumName"], "duration_seconds": duration,
                           "url": f"{ORIGIN}/api/get/{identifier}", "rows": rows})
    return result


async def search_lyrics(query):
    """One public request, no key/cookie, no redirects/retries; bounded RAM cache."""
    global _retry_at
    cache_key = (query["title"].casefold(), query["artist"].casefold())
    now = time.monotonic()
    cached = _cache.get(cache_key)
    if cached and now - cached[0] < 3600:
        return copy.deepcopy(cached[1])
    if now < _retry_at:
        return []
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12, connect=5), trust_env=False) as session:
            async with session.get(ORIGIN + "/api/search", params={"track_name": query["title"], "artist_name": re.sub(r"^the\s+", "", query["artist"], flags=re.I)},
                                   headers={"User-Agent": USER_AGENT}, allow_redirects=False) as response:
                if response.status in (429, 503):
                    retry = response.headers.get("Retry-After", "60")
                    try:
                        delay = max(60, float(retry))
                    except ValueError:
                        from email.utils import parsedate_to_datetime
                        try:
                            delay = max(60, parsedate_to_datetime(retry).timestamp() - time.time())
                        except (TypeError, ValueError, OverflowError):
                            delay = 3600
                    _retry_at = now + (delay if math.isfinite(delay) else 3600)
                    return []
                if response.status != 200:
                    return []
                raw = bytearray()
                async for chunk in response.content.iter_chunked(16384):
                    raw.extend(chunk)
                    if len(raw) > 1024 * 1024:
                        return []
                candidates = candidates_from_records(json.loads(raw), query)
    except (aiohttp.ClientError, TimeoutError, ValueError, UnicodeError):
        return []
    if len(_cache) >= 32:
        _cache.pop(next(iter(_cache)))
    _cache[cache_key] = (now, candidates)
    return copy.deepcopy(candidates)


def evidence(candidates):
    """Compact, deduplicated onset groups; no copyrighted lyric text upstream."""
    groups, records = [], []
    for candidate in candidates:
        times = [row["start_seconds"] for row in candidate["rows"]]
        if times not in groups:
            groups.append(times)
        records.append({key: candidate[key] for key in ("id", "title", "artist", "album", "duration_seconds", "url")}
                       | {"onset_group": groups.index(times) + 1, "line_count": len(times)})
    return {"records": records, "onset_groups": {str(i + 1): row for i, row in enumerate(groups)}}


def attach_lyrics(source, candidates):
    """All-or-nothing attachment; a selected URL must come from our fetch."""
    selected = [candidate for candidate in candidates if any(item["url"] == candidate["url"] for item in source["sources"])]
    if len(selected) != 1:
        return None, "No single retrieved synced-lyrics recording was selected; lyric completeness is unverified."
    candidate = selected[0]
    song = source["song"]
    duration = song["duration_seconds"]
    # Remove only an explicitly labelled remaster suffix, never live/edit names.
    album = re.sub(r"\s*\([^)]*remaster[^)]*\)", "", candidate["album"], flags=re.I).strip()
    mismatches = []
    if normalized(song["title"]) != normalized(candidate["title"]): mismatches.append("title")
    if not same_artist(song["artist"], candidate["artist"]): mismatches.append("artist")
    if not album or (" " + normalized(album) + " ") not in (" " + normalized(song["recording"]) + " "): mismatches.append("album")
    if type(duration) not in (int, float) or not math.isfinite(duration) or abs(duration - candidate["duration_seconds"]) > 2: mismatches.append("duration")
    if mismatches:
        return None, "Retrieved lyrics withheld: " + ", ".join(mismatches) + " does not match the selected recording."
    rows = [line for section in source["sections"] for line in section["lyrics"]]
    expected = candidate["rows"]
    if len(rows) != len(expected) or any(
        line["line_number"] != index or type(line["start_seconds"]) not in (int, float) or
        abs(line["start_seconds"] - original["start_seconds"]) > .011
        for index, (line, original) in enumerate(zip(rows, expected), 1)
    ):
        return None, f"Retrieved lyrics withheld: model must preserve all {len(expected)} source onsets in order without adding, omitting or shifting lines."
    for line, original in zip(rows, expected):
        line["text"] = original["text"]
        line["start_seconds"] = original["start_seconds"]
    return candidate, (f"Imported all {len(expected)} timed lyric rows directly from LRCLIB record {candidate['id']} "
                       f"({candidate['album']}, {candidate['duration_seconds']:g} seconds). "
                       "Provider timings are community sourced and have not been checked against audio. "
                       "Lyric text was not sent to or generated by AI.")


def assess(source, selected=None):
    rows = [line for section in source["sections"] for line in section["lyrics"]]
    chords = [chord for section in source["sections"] for chord in section.get("chords", [])]
    issues = []
    if not selected:
        issues.append("No complete matched lyrics import.")
    if not chords:
        issues.append("No sourced chord progression was returned.")
    elif any(chord.get("bar") is None and chord.get("start_seconds") is None for chord in chords):
        issues.append("Some chord changes have no timing.")
    next_bar = 1
    for section in source["sections"]:
        count = section["bar_count"]
        if type(count) is not int or count <= 0 or section["start_bar"] != next_bar or section["end_bar"] != next_bar + count - 1:
            issues.append("Section bar counts are incomplete or inconsistent.")
            break
        next_bar += count
    if not source["sections"] or any(type(s["start_seconds"]) not in (int, float) or type(s["end_seconds"]) not in (int, float)
                                     or s["end_seconds"] <= s["start_seconds"] for s in source["sections"]):
        issues.append("Section timing is incomplete.")
    if any(source["song"][field] is None for field in ("bpm", "key", "time_signature", "duration_seconds")):
        issues.append("Some song metadata is unknown.")
    return {"status": "incomplete" if issues else "source_based", "issues": issues,
            "lyric_rows": len(rows), "text_rows": sum(bool(row["text"]) for row in rows),
            "timed_rows": sum(row["start_seconds"] is not None for row in rows),
            "source_rows": len(selected["rows"]) if selected else None, "audio_verified": False,
            "chord_events": len(chords), "estimated_chords": sum(c.get("timing_basis") == "estimated" for c in chords)}
