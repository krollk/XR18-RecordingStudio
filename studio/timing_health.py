"""Detect timing-invalidating edits without changing the saved arrangement."""
from .edits import digest


def _timing_inputs(song, section):
    sections = (song.get('arrangement') or {}).get('sections', [])
    return {
        'audio': (song.get('audio_quality') or {}).get('source_manifest'),
        'bpm': song.get('bpm'), 'meter': song.get('meter'), 'pulse': song.get('pulse'),
        'geometry': [[s['id'], s.get('bars'), s.get('meter'), s.get('bpm')] for s in sections],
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


def health(song):
    sections=[]
    for s in (song.get('arrangement') or {}).get('sections',[]):
        if not s.get('lyrics') and not s.get('chords'): continue
        reasons=[];stamp=s.get('timing_checked_signature')
        if stamp:
            inputs = _timing_inputs(song, s)
            if stamp != _signature(inputs) and stamp != digest(inputs):
                reasons.append('Arrangement or content changed after timing research.')
        if s.get('timing_invalidated'): reasons.append('Saved edits invalidated the previous timing.')
        if any(r.get('text') and r.get('start_seconds') is None and r.get('start_bar') is None and not r.get('repair_position') for r in s.get('lyrics',[])):
            reasons.append('Lyrics have missing timing.')
        if not stamp and s.get('bar_count') and s.get('bars')!=s['bar_count']:
            reasons.append('Edited length differs from the imported recording section.')
        if any((r.get('bar') or 0)>(s.get('bars') or 0) for r in s.get('chords',[])):
            reasons.append('Chord positions extend beyond this section.')
        unresolved=s.get('timing_unresolved',[])
        sections.append({'id':s['id'],'name':s['name'],'needs_research':bool(reasons),'reasons':reasons,'unresolved':unresolved})
    return {'sections':sections,'affected_ids':[s['id'] for s in sections if s['needs_research']]}


def invalidate(old, new):
    previous={s['id']:s for s in (old.get('arrangement') or {}).get('sections',[])}
    def has_repairs(section):
        return any((r.get('repair_position') or {}).get('start') is not None
                   for lane in ('lyrics','chords') for r in section.get(lane, []))

    recovered = False
    for section in (new.get('arrangement') or {}).get('sections',[]):
        before=previous.pop(section['id'], None)
        if before:
            old_inputs = _timing_inputs(old, before)
            new_inputs = _timing_inputs(new, section)
            current_stamp = _signature(new_inputs)
            if _signature(old_inputs) == current_stamp:
                stamp = before.get('timing_checked_signature')
                # Carry forward a valid old-format stamp if its JSON changed.
                if (stamp and stamp == section.get('timing_checked_signature') and stamp != current_stamp
                        and stamp == digest(old_inputs) and stamp != digest(new_inputs)):
                    section['timing_checked_signature'] = current_stamp
                continue
        recovered = recovered or (before is not None and has_repairs(before))
        if not section.get('lyrics') and not section.get('chords'): continue
        section['timing_invalidated']=True
        # Preserve evidence, but do not keep highlighting with coordinates from
        # an invalidated layout. The caller checkpoints the previous state.
        for row in section.get('lyrics',[])+section.get('chords',[]):
            row['repair_position']={'start':None,'end':None}
    return recovered or any(has_repairs(section) for section in previous.values())

