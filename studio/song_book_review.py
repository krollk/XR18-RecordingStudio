"""Resolve unplaced occurrences against the saved arrangement's playback clock."""
from .section_markers import Clock, item_span, spans
from .timing_health import _valid_stamp, sections, signature
from .timing_timeline import acceptance_snapshot, lane_accepted


def unplaced_rows(song):
    """Keys identify a single occurrence within this revision, even for identical text."""
    rows = {}
    pool = song.get('unplaced_lyrics')
    if isinstance(pool, list):
        for index, row in enumerate(pool):
            if isinstance(row, dict) and isinstance(row.get('text'), str) and row['text'].strip():
                rows[None, 'lyrics', index] = row
    chart = spans(song, playback=True)
    clock = Clock(song, chart, {})
    by_id = {span.row['id']: span for span in chart}
    for lane, label in (('lyrics', 'text'), ('chords', 'chord')):
        for section in sections(song):
            sid = section['id']
            span = by_id.get(sid)
            for index, row in enumerate(section.get(lane, [])):
                if (row.get(label) or '').strip() and (span is None or item_span(clock, span, row, lane)[0] is None):
                    rows[sid, lane, index] = row
    return rows


def remove_rows(song, keys):
    pool = song.get('unplaced_lyrics')
    if any(sid is None for sid, _, _ in keys):
        kept = [row for i, row in enumerate(pool) if (None, 'lyrics', i) not in keys]
        if kept:
            song['unplaced_lyrics'] = kept
        else:
            del song['unplaced_lyrics']
    for section in sections(song):
        sid = section['id']
        for lane in ('lyrics', 'chords'):
            rows = section.get(lane, [])
            kept = [row for i, row in enumerate(rows) if (sid, lane, i) not in keys]
            if len(kept) == len(rows):
                continue
            accepted = lane_accepted(song, section, lane)
            stamp = section.get('timing_checked_signature')
            checked = stamp and (_valid_stamp(song, section, stamp)
                                 or section.get('timing_checked_prefix_signature') == signature(song, section))
            section[lane] = kept
            if accepted:
                section['timing_acceptance'][lane]['snapshot'] = acceptance_snapshot(song, section, lane)
            if checked:
                section['timing_checked_prefix_signature'] = signature(song, section)
