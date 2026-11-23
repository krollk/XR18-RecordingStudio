"""Plan a section edit against retained recording time."""
import copy
import math
from collections import defaultdict
from uuid import uuid4

from . import reference_alignment as alignment, reference_beats, reference_verification as verification
from .edits import digest
from .song_reference_store import structure
from .storage import StudioError, utcnow
from .timing_health import geometry, sections


def edited_state(song, mapping, section_id):
    edited = (mapping.get('review') or {}).get('edited_grid') or {}
    if 'sections' in edited:
        return edited['sections'].get(section_id)
    ids = [section['id'] for section in sections(song)]
    first = edited.get('section_id')
    if first in ids and section_id in ids and ids.index(section_id) >= ids.index(first):
        return edited['state']
    return None


def _positions(song, row):
    from .songs import METERS, beats, whole
    meter = row.get('meter') or song.get('meter')
    if not whole(row.get('bars')) or meter not in METERS:
        return []
    pulses = beats(meter, song.get('pulse', 'dotted'))
    if row['bars'] * pulses > 20000:
        return []
    return [(bar, beat) for bar in range(1, row['bars'] + 1) for beat in range(1, pulses + 1)]


def _grid(song, mapping):
    rows = defaultdict(list)
    for anchor in mapping.get('anchors', ()):
        rows[anchor['section_id']].append(anchor)
    gaps = (mapping.get('review') or {}).get('unmapped_ranges', ())
    complete = set()
    for section in sections(song):
        sid = section['id']
        anchors = rows[sid]
        if (anchors and [(a['bar'], a['beat']) for a in anchors] == _positions(song, section)
                and not any(g['start'] < anchors[-1]['seconds'] and g['end'] > anchors[0]['seconds']
                            for g in gaps)):
            complete.add(sid)
    return rows, complete


def _gap(gaps, left, right, reason='Reference timing needs review here.'):
    if left < right:
        gaps.append({'start': left, 'end': right, 'reason': reason})


def _times(song, span, start, end, duration, *, fit_end=False):
    from .songs import tempo
    if start is None:
        return None
    elapsed = [0.0]
    tempos = []
    for row in span:
        bpm = row.get('bpm') or song.get('bpm')
        positions = _positions(song, row)
        if not positions or not tempo(bpm) or len(elapsed) + len(positions) > 20001:
            return None
        tempos.append(bpm)
        for _ in positions:
            elapsed.append(elapsed[-1] + 60 / bpm)
    fitted_end = duration if fit_end and start + elapsed[-1] > duration else None
    available_end = fitted_end if fitted_end is not None else end
    scale = (available_end - start) / elapsed[-1] if available_end is not None else 1
    if scale <= 0 or any(not tempo(bpm / scale) for bpm in tempos):
        return None
    if start + elapsed[-1] * scale > duration + 1e-8:
        return None
    return [start + t * scale for t in elapsed[:-1]], fitted_end


def _next_downbeat(song, row, anchors):
    from .songs import tempo
    if len(anchors) > 1:
        spacing = anchors[-1]['seconds'] - anchors[-2]['seconds']
        if spacing > 0 and tempo(60 / spacing):
            return anchors[-1]['seconds'] + spacing
    bpm = row.get('bpm') or song.get('bpm')
    return anchors[-1]['seconds'] + 60 / bpm if tempo(bpm) else None


def _labels(song, rows, times):
    return [
        {'section_id': row['id'], 'bar': bar, 'beat': beat, 'seconds': seconds}
        for (row, (bar, beat)), seconds in zip(
            ((row, position) for row in rows for position in _positions(song, row)), times, strict=True)
    ]


def plan(store, old, song, source, saved, duration, *, estimate=False, downbeats=None, recorded=None):
    """Relabel compatible beats between unchanged sections with fixed audio positions."""
    downbeats = downbeats or {}
    if any(old.get(k) != song.get(k) for k in ('bpm', 'meter', 'pulse')):
        return None
    before, after = sections(old), sections(song)
    if not after:
        return None
    old_index = {row['id']: i for i, row in enumerate(before)}
    common = [old_index[row['id']] for row in after if row['id'] in old_index]
    if common != sorted(common):
        return None
    source_grid, full = _grid(old, source)
    origin = source['anchors'][0]['seconds'] if source.get('anchors') else None
    saved = saved if origin is not None and saved and not saved.get('stale') else None
    # Raw anchors must fit both the manifest and the recording after calibration.
    recording_limit = min(duration, origin + (duration - origin - saved['offset_seconds'])
                          * saved['bpm'] / song['bpm']) if saved else duration
    old_shape = {row[0]: row for row in geometry(old)}
    new_shape = geometry(song)
    resized = {row[0] for row in new_shape if old_shape.get(row[0]) != row}
    changed = set(resized)
    # A resized section can receive lyrics from its neighbour without changing
    # the neighbour's bar count. Recover the two as one span in that case.
    for index, row in enumerate(after):
        sid = row['id']
        if sid in old_index and any(other['id'] in resized for other in after[max(0, index - 1):index + 2]):
            prior = before[old_index[sid]]
            if [line.get('text') for line in row.get('lyrics', ())] != [
                    line.get('text') for line in prior.get('lyrics', ())]:
                changed.add(sid)
    retained = {
        row[0] for row in new_shape if row[0] not in changed and source_grid[row[0]]
        and source_grid[row[0]][0]['bar'] == source_grid[row[0]][0]['beat'] == 1
        and edited_state(old, source, row[0]) != 'pending'
    }
    for former, current in zip(before, after):
        sid = current['id']
        if (not source.get('anchors') or former['id'] != sid or sid in changed
                or edited_state(old, source, sid) == 'pending'):
            break
        retained.add(sid)
    fixed = retained
    source_review = source.get('review') or {}
    old_gaps = source_review.get('unmapped_ranges', ())
    anchors, gaps, previews, states = [], [], [], {}
    previous_old = previous_new = -1
    boundaries = [(i, old_index[row['id']], row['id']) for i, row in enumerate(after) if row['id'] in retained]
    boundaries.append((len(after), len(before), None))
    for new_index, old_end, next_sid in boundaries:
        span = after[previous_new + 1:new_index]
        original = before[previous_old + 1:old_end]
        prior = [a for row in original for a in source_grid[row['id']]]
        right = source_grid[next_sid][0]['seconds'] if next_sid and source_grid[next_sid] else None
        terminal = next_sid is None
        lower = math.nextafter(anchors[-1]['seconds'], math.inf) if anchors else 0
        if span:
            first = span[0]['id']
            left = (prior[0]['seconds'] if prior and prior[0]['section_id'] == original[0]['id']
                    and prior[0]['bar'] == prior[0]['beat'] == 1 else None)
            start_basis = 'saved' if left is not None else None
            manual = downbeats.get(first)
            if manual is not None:
                left = origin + (manual - origin - saved['offset_seconds']) * saved['bpm'] / song['bpm'] if saved else manual
                start_basis = 'manual'
            elif left is None and estimate and terminal and previous_new >= 0:
                previous = after[previous_new]
                if previous['id'] in full:
                    left = _next_downbeat(song, previous, source_grid[previous['id']])
                    start_basis = 'previous-beat'
            valid_start = left is not None and lower <= left < (right if right is not None else duration)
            compatible = (manual is None and valid_start and original
                          and all(row['id'] in full and edited_state(old, source, row['id']) not in ('pending', 'provisional')
                                  for row in original)
                          and len({row.get('meter') or song.get('meter') for row in original + span}) == 1
                          and len(prior) == sum(len(_positions(song, row)) for row in span)
                          and all(_positions(song, row) for row in span)
                          and not any(g['start'] < (right if right is not None else prior[-1]['seconds'])
                                      and g['end'] > left for g in old_gaps))
            limit = recording_limit if terminal else duration
            measured = (recorded.span(song, span, left, right, lower, limit)
                        if recorded and manual is None and not compatible else None)
            times, fitted_end = None, None
            if compatible:
                times = [a['seconds'] for a in prior]
            elif measured:
                times = measured.beats
                left, valid_start, start_basis = times[0], True, 'audio-model'
                for gap_start, gap_end in measured.gaps:
                    _gap(gaps, gap_start, gap_end, reason='Detected bars outside the saved section lengths.')
            elif estimate and valid_start:
                times, fitted_end = _times(song, span, left, right, limit, fit_end=terminal) or (None, None)
            state = 'reused' if compatible else 'provisional' if times else 'pending'
            states.update((row['id'], state) for row in span)
            if times:
                if manual is not None:
                    _gap(gaps, lower, left)
                anchors.extend(_labels(song, span, times))
            else:
                if valid_start and manual is None:
                    anchors.append({'section_id': first, 'bar': 1, 'beat': 1, 'seconds': left})
                    lower = math.nextafter(left, math.inf)
                _gap(gaps, lower, right if right is not None else duration)
            previews.append({'section_ids': [row['id'] for row in span], 'state': state,
                             'start_seconds': left if valid_start else None,
                             'end_seconds': fitted_end if fitted_end is not None else right,
                             'start_basis': start_basis if valid_start else None,
                             'fit_to_recording_end': fitted_end is not None,
                             'does_not_fit': estimate and valid_start and not times})
            if measured:
                previews[-1].update(section_downbeats=measured.downbeats,
                                    unassigned_bars=measured.unassigned_bars)
        elif original:
            _gap(gaps, lower, right if right is not None else duration)
        elif right is not None and not anchors:
            gaps.extend(g for g in old_gaps if g['end'] <= right)
        elif right is not None:
            gaps.extend(g for g in old_gaps if lower <= g['start'] < g['end'] <= right)
        elif not next_sid:
            gaps.extend(g for g in old_gaps if g['start'] >= lower)
        if next_sid:
            kept = source_grid[next_sid]
            anchors.extend(kept)
            if kept:
                gaps.extend(g for g in old_gaps if kept[0]['seconds'] < g['start'] < g['end'] <= kept[-1]['seconds'])
            state = edited_state(old, source, next_sid)
            if state:
                states[next_sid] = state
        previous_new, previous_old = new_index, old_end
    if not previews or len(anchors) > 20000:
        return None
    state = next(s for s in ('pending', 'provisional', 'reused') if s in states.values())
    first = next(row['id'] for row in after if states.get(row['id']) == state)
    boundary = next((a['seconds'] for a in anchors if a['section_id'] == first), None)
    notes = {'pending': 'Recover reference timing for this section.',
             'reused': 'Saved beats reused. Check the edited section boundaries by ear.',
             'provisional': 'Provisional timing. Check this section against the recording.'}
    review = {'summary': 'Timing was recovered by section.',
              'unmapped_ranges': gaps, 'limitations': source_review.get('limitations', []),
              'sections': [{'section_id': sid, 'note': notes[value]} for sid, value in states.items()],
              'edited_grid': {'state': state, 'section_id': first, 'boundary_seconds': boundary,
                              'origin_seconds': origin, 'calibration': saved, 'sections': states}}
    mapping = store.validate_map(song, {**source, 'structure_sha256': structure(song),
                                       'anchors': anchors, 'review': review})
    if saved and anchors:
        origin_shift = (origin - anchors[0]['seconds']) * (1 - song['bpm'] / saved['bpm'])
        saved = alignment.validate({**saved, 'offset_seconds': saved['offset_seconds'] + origin_shift}, song['bpm'])
    if saved:
        scale = song['bpm'] / saved['bpm']
        offset = review['edited_grid']['calibration']['offset_seconds']

        def recording_time(seconds):
            return origin + (seconds - origin) * scale + offset

        for entry in previews:
            for key in ('start_seconds', 'end_seconds'):
                if entry[key] is not None:
                    entry[key] = recording_time(entry[key])
            if 'section_downbeats' in entry:
                entry['section_downbeats'] = {sid: recording_time(t) for sid, t in entry['section_downbeats'].items()}
    return mapping, saved, fixed, previews


def _calibration(store, song, mapping):
    saved, _ = alignment.load(store, song, mapping)
    return None if saved.get('stale') else saved


def _current_source(songs, song, mapping):
    store = songs.reference.store
    saved = _calibration(store, song, mapping)
    reference = songs.versions._capture(song)
    if saved and mapping['timing'] == 'unverified':
        reference['listening_checks'] = {'sections': verification.records(store, song, mapping, saved)}
    return song, mapping, saved, reference


def _select(songs, current, song, sources, *, estimate=False, downbeats=None, live_map=None):
    store = songs.reference.store
    manifest, retained = store.retained_source(song)
    if retained != 'retained':
        raise StudioError('Retain this recording before recovering its timing.', 422)
    live_grid, live_full = _grid(song, live_map or {})
    recorded = reference_beats.load(song, manifest) if estimate else None
    selected = None
    best = None
    for original, source, saved, reference in sources:
        if source.get('audio_sha256') != manifest['audio_sha256']:
            continue
        try:
            result = plan(store, original, song, source, saved, manifest['decoded_duration_seconds'],
                          estimate=estimate, downbeats=downbeats, recorded=recorded)
        except StudioError as error:
            if error.status != 422:
                raise
            continue
        if result is None:
            continue
        mapping, calibration, fixed, previews = result
        rebuilt, _ = _grid(song, mapping)
        if any(rebuilt[sid] != live_grid[sid] for sid in live_full
               if edited_state(song, live_map, sid) != 'pending'):
            continue
        if set(downbeats or ()) - {entry['section_ids'][0] for entry in previews}:
            continue
        pending = sum(len(entry['section_ids']) for entry in previews if entry['state'] == 'pending')
        provisional = sum(len(entry['section_ids']) for entry in previews if entry['state'] == 'provisional')
        measured = sum(len(entry.get('section_downbeats', ())) for entry in previews)
        rank = (-pending, -provisional, len(fixed), measured, len(mapping['anchors']))
        if best is None or rank > best:
            best = rank
            selected = (mapping, calibration, fixed, previews, original, source, saved, reference)
    return selected


def _history_sources(songs, current, song):
    for original, source, reference in songs.versions.recent_reference_maps(
            current, song['id'], include_sidecars=True):
        saved = reference.get('alignment')
        saved = ({key: saved[key] for key in ('offset_seconds', 'bpm')}
                 if saved and saved.get('map_sha256') == alignment.fingerprint(source) else None)
        yield original, source, saved, reference


def before_save(songs, current, old, song):
    if structure(old) == structure(song):
        return None
    store = songs.reference.store
    source = store.status(old)
    # Keep the original fallback for changes other than resizing and inserting sections.
    if (not source.get('anchors') or not set(row['id'] for row in sections(old)) <=
            set(row['id'] for row in sections(song))):
        return None
    sources = [_current_source(songs, old, source)]
    if (source.get('review') or {}).get('edited_grid', {}).get('state') == 'pending':
        sources.extend(_history_sources(songs, current, song))
    try:
        manifest, retained = store.retained_source(song)
    except StudioError as error:
        if error.status != 422:
            raise
        return None
    if retained != 'retained' or manifest['audio_sha256'] != source['audio_sha256']:
        return None
    return _select(songs, current, song, sources)


def preview(songs, current, song, downbeats):
    store = songs.reference.store
    source = store.status(song)
    if source.get('asset') != 'retained':
        raise StudioError('Retain this recording before recovering its timing.', 422)
    if source['timing'] == 'unverified' and not any(
            edited_state(song, source, row['id']) == 'pending' for row in sections(song)):
        _, complete = _grid(song, source)
        if len(complete) == len(sections(song)):
            raise StudioError('The saved reference grid already covers this song.', 409)
    sources = list(_history_sources(songs, current, song))
    sources.append(_current_source(songs, song, source))
    result = _select(songs, current, song, sources, estimate=True, downbeats=downbeats, live_map=source)
    if result is None:
        raise StudioError('No compatible reference timing was found for this edit. Check Version history.', 422)
    return result


def restore_lanes(song, before, fixed):
    from .timing_health import LANES, _lane_rows, accept_lanes
    from .timing_timeline import acceptance_snapshot, lane_accepted
    old = {row['id']: row for row in sections(before)}
    for section in sections(song):
        sid = section['id']
        if sid not in fixed:
            continue
        prior = old[sid]
        for lane in LANES:
            if lane not in section.get('timing_invalidated_lanes', ()) or lane in prior.get('timing_invalidated_lanes', ()):
                continue
            now, saved = _lane_rows(section, lane), _lane_rows(prior, lane)
            if ([row[:-1] for row in now] != [row[:-1] for row in saved] or
                    any(row[-1] and any(value is not None for value in row[-1].values()) for row in now)):
                continue
            for row, original in zip(section.get(lane, []), prior.get(lane, []), strict=True):
                if 'repair_position' in original:
                    row['repair_position'] = copy.deepcopy(original['repair_position'])
                else:
                    row.pop('repair_position', None)
            if lane_accepted(before, prior, lane):
                approval = copy.deepcopy(prior['timing_acceptance'][lane])
                approval['snapshot'] = acceptance_snapshot(song, section, lane)
                section.setdefault('timing_acceptance', {})[lane] = approval
            accept_lanes(section, (lane,))
        if (not section.get('timing_invalidated') and prior.get('timing_checked_signature')
                and all(_lane_rows(section, lane) == _lane_rows(prior, lane) for lane in LANES)):
            from .timing_health import _valid_stamp, signature
            if (_valid_stamp(before, prior, prior['timing_checked_signature'])
                    or prior.get('timing_checked_prefix_signature') == signature(before, prior)):
                section['timing_checked_prefix_signature'] = signature(song, section)


def stage(songs, song, planned):
    """Write immutable candidate sidecars before the journal points at them."""
    mapping, saved, fixed, _, original, source, original_saved, reference = planned
    restore_lanes(song, original, fixed)
    song['_reference_workspace'] = uuid4().hex
    paths = songs.versions._paths(song)
    songs.versions._write(paths['beat_map'], mapping)
    if saved and len(mapping['anchors']) >= 2:
        songs.versions._write(paths['alignment'], {**saved, 'base_bpm': song['bpm'],
            'map_sha256': alignment.fingerprint(mapping), 'basis': 'user-listening-adjustment', 'verified': False})
    if saved and original_saved and source['anchors']:
        checks = (reference.get('listening_checks') or {}).get('sections', {})
        old_basis = verification.section_bases(original, source, original_saved)
        new_basis = verification.section_bases(song, mapping, saved)
        old_sections = {row['id']: row for row in sections(original)}
        retained = {row['id']: new_basis[row['id']] for row in sections(song) if row['id'] in fixed
                    and checks.get(row['id']) == old_basis[row['id']]
                    and all(row.get(key) == old_sections[row['id']].get(key)
                            for key in ('lyrics', 'chords', 'spoken_label', 'name'))
                    and [c for c in song['arrangement'].get('cues', []) if c['section_id'] == row['id']] ==
                        [c for c in original['arrangement'].get('cues', []) if c['section_id'] == row['id']]}
        invalidated = {sid: value for sid, value in checks.items() if sid in new_basis and value != new_basis[sid]}
        checks = invalidated | retained
        if checks:
            songs.versions._write(paths['listening_checks'], {'sections': checks, 'method': 'checked-by-ear'})


def command(songs, payload, current, song):
    section_id = payload.get('section_id')
    ids = {row['id'] for row in sections(song)}
    if not isinstance(section_id, str) or section_id not in ids:
        raise StudioError('Choose a section to recover.', 422)
    downbeats = payload.get('downbeats', {})
    if not isinstance(downbeats, dict) or any(
            sid not in ids or type(value) not in (int, float) or not math.isfinite(value)
            for sid, value in downbeats.items()):
        raise StudioError('Choose a valid first downbeat on the recording waveform.', 422)
    planned = preview(songs, current, song, downbeats)
    mapping, saved, fixed, spans, original, source, _, _ = planned
    selected = next((span for span in spans if section_id in span['section_ids']), None)
    can_apply = bool(selected and selected['state'] != 'pending' and len(mapping['anchors']) >= 2)
    basis = digest([current['revision'], payload['status_revision'], mapping, saved, original, source, downbeats])
    if payload['action'] == 'reference-recovery-preview':
        previous, _ = _grid(song, songs.reference.store.status(song))
        revised, _ = _grid(song, mapping)
        for span in spans:
            span['before_beats'] = sum(len(previous[sid]) for sid in span['section_ids'])
            span['after_beats'] = sum(len(revised[sid]) for sid in span['section_ids'])
        return {'basis': basis, 'status_revision': payload['status_revision'], 'can_apply': can_apply, 'spans': spans,
                'preserved_section_ids': [row['id'] for row in sections(song)
                                          if row['id'] in fixed and revised[row['id']]]}
    if payload.get('basis') != basis:
        raise StudioError('Reference timing changed. Preview the recovery again.', 409)
    if not can_apply:
        raise StudioError('Choose a downbeat that fits before applying this recovery.', 422)
    index = songs.versions.begin(current)
    songs.versions.stage(index, song, 'recovery', at=utcnow(), reason='Before reference timing recovery')
    recovered = copy.deepcopy(song)
    stage(songs, recovered, planned)
    songs.versions.stage(index, recovered, 'minor', at=utcnow(), reason='Recovered reference timing')
    updated = [recovered if row['id'] == song['id'] else row for row in current['value']['songs']]
    songs.versions.commit({**current, 'value': {'version': 1, 'songs': updated}}, index=index,
                          label='Recover reference timing')
    return songs.read()
