"""Use measured bars from the retained recording's audio analysis in recovery."""
from bisect import bisect_left
from statistics import median
from typing import NamedTuple

from .song_playability import finite


UNASSIGNED = 'Detected bars outside the saved section lengths.'


def section_gaps(song, mapping):
    """Identify recovery-generated gaps at a saved section boundary, in raw map time."""
    gaps = {r['end']: r for r in (mapping.get('review') or {}).get('unmapped_ranges', ())
            if r['reason'] == UNASSIGNED}
    if not gaps:
        return []
    rows = (song.get('arrangement') or {}).get('sections', [])
    starts = {a['section_id']: a['seconds'] for a in mapping['anchors'] if a['bar'] == a['beat'] == 1}
    return [{'previous': a['id'], 'following': b['id'], **gaps[starts[b['id']]]}
            for a, b in zip(rows, rows[1:]) if starts.get(b['id']) in gaps]


class RecordedSpan(NamedTuple):
    beats: list
    downbeats: dict
    gaps: list
    unassigned_bars: int


class RecordedGrid:
    def __init__(self, boundaries, bars, starts):
        self.boundaries = boundaries
        self.bars = bars
        self.starts = starts

    def near(self, seconds):
        right = bisect_left(self.boundaries, seconds)
        candidates = range(max(0, right - 1), min(len(self.boundaries), right + 1))
        nearest = min(candidates, key=lambda i: abs(self.boundaries[i] - seconds))
        # Allow minor rounding differences between independent analyses.
        return nearest if abs(self.boundaries[nearest] - seconds) <= .075 else None

    def continuous_bars(self, gap, previous_bar, following_bar):
        """Require two matching landmarks and an unbroken pulse across the join."""
        first, end = self.near(gap['start']), self.near(gap['end'])
        if first is None or end is None or not 0 < first < end < len(self.bars):
            return None
        prior = self.bars[first - 1]
        bars = self.bars[first:end]
        following = self.bars[end]
        if (not prior or not following or len(previous_bar) != 4 or len(following_bar) != 4
                or any(bar is None for bar in bars)
                or any(abs(t - u) > .075 for t, u in zip(previous_bar + following_bar, prior + following))):
            return None
        beats = [*previous_bar, *(t for bar in bars for t in bar), *following_bar]
        intervals = [b - a for a, b in zip(beats, beats[1:])]
        pulse = median(intervals)
        # Reject missed/doubled pulses and abrupt tempo changes at either junction.
        if pulse <= 0 or any(not .75 * pulse <= interval <= 1.25 * pulse for interval in intervals):
            return None
        return bars

    def span(self, song, rows, start, end, lower, limit):
        if any((row.get('meter') or song.get('meter')) != '4/4'
               or type(row.get('bars')) is not int or row['bars'] < 1 for row in rows):
            return None
        boundary = self.boundaries
        first = self.near(start) if start is not None else self.starts.get(rows[0]['id'])
        if first is None and start is None and lower > 0:
            following = bisect_left(boundary, lower)
            prior = self.bars[following - 1] if 0 < following <= len(self.bars) else None
            if prior and abs(prior[-1] - lower) <= .075:
                first = following
        last = self.near(end) if end is not None else len(self.bars)
        if first is None or last is None or not first < last or boundary[first] < lower:
            return None

        lengths = [row['bars'] for row in rows]
        if sum(lengths) == last - first or end is None:
            starts, index = [], first
            for length in lengths:
                starts.append(index)
                index += length
            if index > last:
                return None
            if end is None:
                last = index
        else:
            # Honour identifiable section landmarks when the edited chart omits
            # measured bars. A gap is safer than squeezing the audio between them.
            starts = [self.starts.get(row['id']) for row in rows]
            if any(index is None for index in starts) or starts[0] != first:
                return None

        beats, downbeats, gaps, unassigned = [], {}, [], 0
        for row, index, length, next_index in zip(rows, starts, lengths, starts[1:] + [last], strict=True):
            stop = index + length
            if not first <= index < stop <= next_index <= last:
                return None
            if any(bar is None for bar in self.bars[index:next_index]):
                return None
            downbeats[row['id']] = boundary[index]
            beats.extend(t for bar in self.bars[index:stop] for t in bar)
            if stop < next_index:
                gap_end = end if end is not None and next_index == last else boundary[next_index]
                if boundary[stop] < gap_end:
                    gaps.append((boundary[stop], gap_end))
                unassigned += next_index - stop
        if beats[-1] >= min(limit, end if end is not None else limit):
            return None
        return RecordedSpan(beats, downbeats, gaps, unassigned)


def load(song, manifest):
    quality = song.get('audio_quality')
    if not isinstance(quality, dict):
        return None
    source = quality.get('source_manifest')
    evidence = quality.get('beat_anchors')
    if (not isinstance(source, dict) or source.get('audio_sha256') != manifest.get('audio_sha256')
            or not isinstance(evidence, dict)):
        return None
    boundaries, measured = evidence.get('boundaries'), evidence.get('bars')
    if (not isinstance(boundaries, list) or not 2 <= len(boundaries) <= 5001
            or not isinstance(measured, list) or len(measured) != len(boundaries) - 1
            or not all(finite(t) for t in boundaries) or boundaries[0] < 0
            or boundaries[-1] > manifest['decoded_duration_seconds']
            or not all(a < b for a, b in zip(boundaries, boundaries[1:]))):
        return None
    bars = []
    for i, row in enumerate(measured):
        begin, end = boundaries[i:i + 2]
        valid = (isinstance(row, list) and len(row) == 4 and all(finite(t) for t in row)
                 and row[0] == begin and all(a < b for a, b in zip(row, row[1:] + [end])))
        bars.append(row if valid else None)
    plan = quality.get('section_plan')
    rows = plan.get('sections') if isinstance(plan, dict) else None
    starts = {}
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get('id'), str):
                index = row.get('start_index')
                if type(index) is int and 0 <= index < len(bars):
                    starts[row['id']] = index
    return RecordedGrid(boundaries, bars, starts) if any(bars) else None
