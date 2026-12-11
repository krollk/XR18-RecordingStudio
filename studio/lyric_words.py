"""Match observed word intervals to one occurrence of the displayed lyric."""
import math
import re
import json


# Unicode letters/numbers, including internal apostrophes. Punctuation and
# hyphens separate tokens; the UI renders the intervening text from the line.
WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")


def tokens(text):
    return [word.casefold().replace('’', "'") for word in WORD.findall(text)]


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def match_word_timings(text, entries, offset=0, duration=None):
    """Return original-recording intervals, or [] without complete 1:1 evidence.

    entries belong to one occurrence. Provider times and duration use the clip
    clock; offset is its start on the recording. Already-canonical entries use
    start_seconds/end_seconds with offset zero.
    """
    if (not isinstance(text, str) or not isinstance(entries, list) or
            not finite(offset) or offset < 0 or
            (duration is not None and (not finite(duration) or duration <= 0))):
        return []
    display = WORD.findall(text)
    wanted = tokens(text)
    result = []
    lengths = []
    previous_end = 0
    for entry in entries:
        if not isinstance(entry, dict):
            return []
        label = entry.get('text', entry.get('word'))
        if not isinstance(label, str):
            return []
        actual = tokens(label)
        if not actual:
            continue
        index = len(result)
        if index >= len(wanted) or actual != [wanted[index]]:
            return []
        start = entry.get('start_seconds', entry.get('start'))
        end = entry.get('end_seconds', entry.get('end'))
        if (not finite(start) or not finite(end) or start < previous_end or
                not .005 <= end-start <= 5 or (duration is not None and end > duration)):
            return []
        result.append({'text': display[index], 'start_seconds': offset+start, 'end_seconds': offset+end})
        previous_end = end
        lengths.append(end-start)
    if len(result) != len(wanted) or (len(lengths) >= 8 and max(lengths)-min(lengths) < .0001):
        return []
    return result


def set_word_timings(line, entries, audio_sha256=None, duration=None):
    """Replace a line's previous observations and their recording identity together."""
    line.pop('word_timings', None)
    line.pop('word_timing_audio_sha256', None)
    words = match_word_timings(line.get('text'), entries, duration=duration)
    if words:
        line['word_timings'] = words
        if audio_sha256:
            line['word_timing_audio_sha256'] = audio_sha256


def discard_shared_observations(rows, distances=None):
    """Two equally plausible rows cannot each own the same observed word intervals."""
    claims = {}
    for index, row in enumerate(rows):
        words = row.get('word_timings')
        if words:
            intervals = tuple((word['start_seconds'], word['end_seconds']) for word in words)
            distance = distances[index] if distances else None
            claims.setdefault((intervals, distance), []).append(row)
    for owners in claims.values():
        if len(owners) > 1:
            for row in owners:
                set_word_timings(row, None)


def word_index(rows, audio_sha256):
    lines = []
    for row in rows:
        if (row.get('word_timing_audio_sha256') == audio_sha256 and finite(row.get('start_seconds'))
                and (words := match_word_timings(row.get('text'), row.get('word_timings')))):
            lines.append({'line_number': row.get('line_number'), 'text':row['text'],
                          'start_seconds':row['start_seconds'], 'word_timings':words})
    return {'audio_sha256': audio_sha256, 'lines': lines}


def fit_archived_words(song, rows):
    """Omit optional, archived observations only where needed for the song size limit."""
    from .songs import MAX_SONG_BYTES
    eligible = [row for row in rows if row.get('word_timings')]
    if not eligible:
        return False
    excess = len(json.dumps(song).encode()) - MAX_SONG_BYTES
    removed = False
    for row in reversed(eligible):
        if excess <= 0:
            break
        fields = {k: row.pop(k) for k in ('word_timings', 'word_timing_audio_sha256') if k in row}
        # The two object braces are exactly the size of the removed ", " in a nonempty row.
        excess -= len(json.dumps(fields).encode())
        removed = True
    return removed
