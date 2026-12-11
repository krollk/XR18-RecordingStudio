"""Detect timing-invalidating edits without changing the saved arrangement."""
from .edits import digest

LANES = ('lyrics', 'chords')


def sections(song):
    return (song.get('arrangement') or {}).get('sections', [])


def geometry(song):
    return [
        [row['id'], row.get('bars'), row.get('meter') or song.get('meter'),
         row.get('bpm') or song.get('bpm')]
        for row in sections(song)
    ]


def shared_prefix(old, new):
    for index, (a, b) in enumerate(zip(geometry(old), geometry(new))):
        if a != b:
            return index
    return min(len(sections(old)), len(sections(new)))


def _timing_inputs(song, section, *, legacy=False):
    rows = sections(song)
    shape = [[r['id'], r.get('bars'), r.get('meter'), r.get('bpm')] for r in rows] if legacy else geometry(song)
    if not legacy:
        stop = next(i for i, row in enumerate(rows) if row['id'] == section['id'])
        shape = shape[:stop + 1]
    return {
        'audio': (song.get('audio_quality') or {}).get('source_manifest'),
        'bpm': song.get('bpm'), 'meter': song.get('meter'), 'pulse': song.get('pulse'),
        'geometry': shape,
        'lyrics': [row.get('text') for row in section.get('lyrics', [])],
        'chords': [{key: row.get(key) for key in ('chord', 'bar', 'beat', 'start_seconds', 'duration_beats')}
                   for row in section.get('chords', [])],
    }


def _canonical_numbers(value):
    # A browser sends a whole number as 2 even if Python originally saved 2.0.
    if type(value) is float and value.is_integer():
        return int(value)
    if isinstance(value, list):
        return [_canonical_numbers(item) for item in value]
    if isinstance(value, dict):
        return {key: _canonical_numbers(item) for key, item in value.items()}
    return value


def _signature(inputs):
    return digest(_canonical_numbers(inputs))


def signature(song, section):
    return _signature(_timing_inputs(song, section))


def _valid_stamp(song, section, stamp):
    inputs = _timing_inputs(song, section)
    prior = _timing_inputs(song, section, legacy=True)
    return stamp in (_signature(inputs), digest(inputs), _signature(prior), digest(prior))


def health(song):
    output = []
    for section in sections(song):
        if not (section.get('lyrics') or section.get('chords') or section.get('timing_invalidated')):
            continue
        reasons = []
        stamp = section.get('timing_checked_signature')
        if (stamp and not _valid_stamp(song, section, stamp)
                and section.get('timing_checked_prefix_signature') != signature(song, section)):
            reasons.append('Arrangement or content changed after timing research.')
        if section.get('timing_invalidated'):
            reasons.append('Saved edits invalidated the previous timing.')
        if any(r.get('text') and r.get('start_seconds') is None and r.get('start_bar') is None
               and not r.get('repair_position') for r in section.get('lyrics', [])):
            reasons.append('Lyrics have missing timing.')
        if not stamp and section.get('bar_count') and section.get('bars') != section['bar_count']:
            reasons.append('Edited length differs from the imported recording section.')
        if any((r.get('bar') or 0) > (section.get('bars') or 0) for r in section.get('chords', [])):
            reasons.append('Chord positions extend beyond this section.')
        output.append({'id': section['id'], 'name': section['name'], 'needs_research': bool(reasons),
                       'reasons': reasons, 'unresolved': section.get('timing_unresolved', [])})
    return {'sections': output, 'affected_ids': [row['id'] for row in output if row['needs_research']]}


def _lane_rows(section, lane):
    fields = ('text', 'start_seconds', 'end_seconds', 'start_bar', 'start_beat', 'repair_position') if lane == 'lyrics' else (
        'chord', 'bar', 'beat', 'start_seconds', 'duration_beats', 'repair_position')
    return [[row.get(field) for field in fields] for row in section.get(lane, [])]


def invalidate(old, new, preserved=()):
    previous = {row['id']: row for row in sections(old)}
    def has_repairs(section, lanes):
        return any((row.get('repair_position') or {}).get('start') is not None
                   for lane in lanes for row in section.get(lane, []))

    recovered = False
    for section in sections(new):
        before = previous.pop(section['id'], None)
        lanes = LANES
        if before is not None:
            old_inputs = _timing_inputs(old, before)
            new_inputs = _timing_inputs(new, section)
            dimensions = ('audio', 'bpm', 'meter', 'pulse', 'geometry')
            if section['id'] in preserved or all(old_inputs[key] == new_inputs[key] for key in dimensions):
                lanes = tuple(lane for lane in LANES if _lane_rows(before, lane) != _lane_rows(section, lane))
        if not lanes:
            stamp = before.get('timing_checked_signature')
            current = signature(new, section)
            legacy_valid = stamp and _valid_stamp(old, before, stamp)
            prefix_valid = before.get('timing_checked_prefix_signature') == signature(old, before)
            if stamp and stamp != current and stamp == section.get('timing_checked_signature') and (legacy_valid or prefix_valid):
                if stamp == digest(old_inputs) and stamp != digest(new_inputs):
                    # Preserve the old number-normalization behavior for the same basis.
                    section['timing_checked_signature'] = current
                else:
                    # Leave the original approval intact for Version history and Undo.
                    section['timing_checked_prefix_signature'] = current
            continue
        if before is None and not sections(old):
            # First save keeps research evidence from the supplied song.
            continue
        recovered |= before is not None and has_repairs(before, lanes)
        section.pop('timing_checked_prefix_signature', None)
        section['timing_invalidated'] = True
        existing = section.get('timing_invalidated_lanes') or []
        pending = [lane for lane in LANES if (lane in lanes or lane in existing) and section.get(lane)]
        section['timing_invalidated_lanes'] = pending
        for lane in lanes:
            (section.get('timing_acceptance') or {}).pop(lane, None)
            # Keep source coordinates as evidence. Repaired coordinates from an
            # invalidated layout must not continue to drive playback.
            for row in section.get(lane, []):
                row['repair_position'] = {'start': None, 'end': None}
    return recovered or any(has_repairs(section, LANES) for section in previous.values())


def accept_lanes(section, lanes):
    pending = list(section.get('timing_invalidated_lanes') or ())
    if not pending:
        return
    remaining = [lane for lane in pending if lane not in lanes]
    if remaining:
        section['timing_invalidated_lanes'] = remaining
    else:
        section.pop('timing_invalidated_lanes', None)
        section.pop('timing_invalidated', None)
