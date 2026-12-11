"""Preserve the part of a recording grid supported by the edited arrangement."""
import copy
import math

from . import reference_alignment as alignment, reference_verification as verification
from .song_reference_store import structure
from .storage import StudioError
from .timing_health import sections, shared_prefix


def matching_origin(old_map, new_map):
    return bool(old_map['anchors'] and new_map['anchors']
                and old_map['anchors'][0]['seconds'] == new_map['anchors'][0]['seconds'])


def carry_alignment(store, old, new, old_map, new_map, saved):
    if (new_map['timing'] == 'unverified' and matching_origin(old_map, new_map)
            and old.get('bpm') == new.get('bpm') and not saved.get('stale')
            and not store.map_path(new).with_suffix('.alignment.json').exists()):
        alignment.save(store, new, new_map, saved, None)


def with_tail_gap(review, anchors, duration, reason):
    # A gap may start immediately after the final retained anchor, but must not
    # cover it. Existing gaps before that boundary keep their original reason.
    start = math.nextafter(anchors[-1]['seconds'], math.inf) if anchors else 0
    gaps = [{**row, 'end': min(row['end'], start)}
            for row in review.get('unmapped_ranges', []) if row['start'] < start]
    if start < duration:
        gaps.append({'start': start, 'end': duration, 'reason': reason})
    return gaps


def grid_covers(song, mapping, start_index):
    from .songs import beats, whole

    counts = {}
    for row in mapping['anchors']:
        counts[row['section_id']] = counts.get(row['section_id'], 0) + 1
    return all(whole(section.get('bars')) and counts.get(section['id'], 0) == section['bars'] * beats(
        section.get('meter') or song['meter'], song.get('pulse', 'dotted'))
        for section in sections(song)[start_index:])


def reassign_balanced_grid(old, new, mapping, cut):
    """Assign the same complete sequence of recording timestamps to revised bar labels."""
    from .songs import METERS, beats, whole

    before, after = sections(old), sections(new)
    if not 0 <= cut < len(after) or [s['id'] for s in before] != [s['id'] for s in after]:
        return None
    if any(old.get(key) != new.get(key) for key in ('pulse', 'meter', 'bpm')):
        return None
    earlier, later = before[cut:], after[cut:]
    if any(not whole(row.get('bars')) for row in earlier + later):
        return None
    if sum(row['bars'] for row in earlier) != sum(row['bars'] for row in later):
        return None
    meters = {row.get('meter') or new['meter'] for row in earlier + later}
    if len(meters) != 1 or not meters <= set(METERS) or not grid_covers(old, mapping, cut):
        return None
    count = beats(next(iter(meters)), new.get('pulse', 'dotted'))
    affected = {row['id'] for row in later}
    prefix = [anchor for anchor in mapping['anchors'] if anchor['section_id'] not in affected]
    suffix = [anchor for anchor in mapping['anchors'] if anchor['section_id'] in affected]
    review = copy.deepcopy(mapping.get('review') or {})
    if not suffix or any(gap['start'] < suffix[-1]['seconds'] and gap['end'] > suffix[0]['seconds']
                         for gap in review.get('unmapped_ranges', [])):
        return None

    anchors = iter(suffix)
    rebuilt = [dict(next(anchors), section_id=section['id'], bar=bar, beat=beat)
               for section in later for bar in range(1, section['bars'] + 1) for beat in range(1, count + 1)]
    review['summary'] = 'Saved beat timestamps reused. Check the edited section boundaries against the recording.'
    review['sections'] = [note for note in review.get('sections', []) if note['section_id'] not in affected]
    review['sections'] += [{'section_id': row['id'], 'note': 'Saved beats relabeled. Review this section against the recording.'}
                           for row in later]
    review['edited_grid'] = {'state': 'reused', 'section_id': later[0]['id'],
                             'boundary_seconds': rebuilt[0]['seconds'],
                             'origin_seconds': (prefix or rebuilt)[0]['seconds'], 'calibration': None}
    return {**mapping, 'structure_sha256': structure(new), 'anchors': prefix + rebuilt, 'review': review}


def build_partial(old, new, old_map, saved, duration, cut):
    prefix = {section['id'] for section in sections(new)[:cut]}
    anchors = [row for row in old_map['anchors'] if row['section_id'] in prefix]
    suffix = sections(new)[cut:]
    review = old_map.get('review', {})
    result = {**old_map, 'structure_sha256': structure(new), 'anchors': anchors}
    reason = 'Saved structure changed here. Review the affected timing.'
    notes = [row for row in review.get('sections', []) if row['section_id'] in prefix]
    updated = {'summary': 'Retained reference timing before the edit.',
               'sections': notes,
               'limitations': review.get('limitations', []),
               'unmapped_ranges': []}
    result['review'] = updated
    if suffix:
        first = suffix[0]['id']
        baseline = sections(old)
        seam = next((row for row in old_map['anchors'] if row['section_id'] == first
                     and row['bar'] == row['beat'] == 1), None) if cut < len(baseline) and baseline[cut]['id'] == first else None
        prior = review.get('edited_grid')
        if prior and first == prior['section_id'] and prior['state'] == 'provisional':
            # The previously estimated boundary was provisional too.
            seam = None
        if seam and (not anchors or seam['seconds'] > anchors[-1]['seconds']):
            anchors.append(seam)
        boundary = seam['seconds'] if seam is not None and seam in anchors else None
        origin = old_map['anchors'][0]['seconds'] if old_map['anchors'] else None
        if prior and prior['calibration'] is not None and old_map['timing'] == 'missing':
            origin, saved = prior['origin_seconds'], prior['calibration']
        calibrated = old.get('bpm') == new.get('bpm') and not saved.get('stale') and origin is not None
        updated['edited_grid'] = {
            'state': 'pending', 'section_id': first, 'boundary_seconds': boundary,
            'origin_seconds': origin if calibrated else None,
            'calibration': saved if calibrated else None,
        }
        notes.extend({'section_id': row['id'], 'note': reason} for row in suffix)
    updated['unmapped_ranges'] = with_tail_gap(review, anchors, duration, reason)
    return result


def preserve(store, old, new):
    old_map = store.status(old)
    mode = (old_map.get('review') or {}).get('edited_grid')
    if old_map.get('timing') != 'unverified' and not mode:
        return
    try:
        manifest = store.asset(new)[1]
        if manifest['audio_sha256'] != old_map['audio_sha256']:
            return
    except StudioError:
        return

    if old_map.get('timing') == 'unverified':
        verification.migrate(store, old, old_map)
    old_saved, _ = alignment.load(store, old, old_map)
    current = store.status(new)
    same_structure = structure(old) == structure(new)
    cut = shared_prefix(old, new)
    if not same_structure and current['timing'] == 'missing' and not store.map_path(new).exists():
        if mode:
            prior_cut = next((i for i, row in enumerate(sections(old)) if row['id'] == mode['section_id']), cut)
            cut = min(cut, prior_cut)
        compatible = {**old_map, 'structure_sha256': structure(new)}
        try:
            if mode or not grid_covers(new, compatible, cut):
                raise StudioError('The old map does not cover the edited beats.', 422)
            store.validate_map(new, compatible)
        except StudioError:
            compatible = (reassign_balanced_grid(old, new, old_map, cut)
                          if not mode or mode['state'] == 'reused' else None)
            if compatible is None:
                compatible = build_partial(old, new, old_map, old_saved, manifest['decoded_duration_seconds'], cut)
            if not compatible['review'].get('edited_grid') and len(compatible['anchors']) < 2:
                return
        current = store.import_map(new, compatible)
    if not same_structure:
        carry_alignment(store, old, new, old_map, current, old_saved)


def estimate(store, song, seconds, previous_maps=(), *, reuse_only=False):
    from .songs import METERS, beats, tempo, whole

    mapping = store.status(song)
    review = copy.deepcopy(mapping.get('review') or {})
    pending = review.get('edited_grid')
    if not pending or pending['state'] != 'pending':
        raise StudioError('There is no affected timing waiting for an estimate.', 409)
    if 'sections' in pending:
        raise StudioError('Open Edit alignment and preview section timing before applying it.', 409)
    _, manifest = store.asset(song)
    duration = manifest['decoded_duration_seconds']
    rows = sections(song)
    index = next(i for i, row in enumerate(rows) if row['id'] == pending['section_id'])
    if seconds is None and pending['boundary_seconds'] is not None:
        for old, source in previous_maps:
            if source['audio_sha256'] != mapping['audio_sha256']:
                continue
            if ((source.get('review') or {}).get('edited_grid') or {}).get('state') == 'provisional':
                continue
            cut = shared_prefix(old, song)
            if cut != index:
                continue
            model = reassign_balanced_grid(old, song, source, cut)
            if model and mapping['anchors'] == model['anchors'][:len(mapping['anchors'])]:
                return publish_rebuilt_grid(store, song, mapping, model, pending)
    if reuse_only:
        raise StudioError('Version history has no complete compatible beat map for this edit.', 422)
    prefix = {row['id'] for row in rows[:index]}
    kept = [row for row in mapping['anchors'] if row['section_id'] in prefix]
    boundary = pending.get('boundary_seconds')
    if boundary is None:
        if type(seconds) not in (int, float) or not math.isfinite(seconds):
            raise StudioError('Choose the affected section’s first downbeat on the waveform.', 422)
        boundary = seconds
        if kept and pending.get('calibration') is not None and pending['origin_seconds'] == kept[0]['seconds']:
            origin = kept[0]['seconds']
            saved = pending['calibration']
            boundary = origin + (seconds - origin - saved['offset_seconds']) * saved['bpm'] / song['bpm']
    if not 0 <= boundary < duration or kept and boundary <= kept[-1]['seconds']:
        raise StudioError('Choose a downbeat after the preserved beats and inside the recording.', 422)

    generated = []
    at = boundary
    for section in rows[index:]:
        meter = section.get('meter') or song.get('meter')
        bpm = section.get('bpm') or song.get('bpm')
        if meter not in METERS or not tempo(bpm) or not whole(section.get('bars')):
            raise StudioError('Set the affected sections’ bars, tempo and time signature first.', 422)
        pulse = beats(meter, song.get('pulse', 'dotted'))
        for tick in range(section['bars'] * pulse):
            if at >= duration:
                break
            if len(kept) + len(generated) >= 20000:
                raise StudioError('This estimate would exceed the reference beat-map limit.', 422)
            generated.append({'seconds': at, 'section_id': section['id'], 'bar': 1 + tick // pulse, 'beat': 1 + tick % pulse})
            at += 60 / bpm
    if len(kept) + len(generated) < 2:
        raise StudioError('The boundary leaves too little audio to estimate a grid.', 422)

    # Clip saved gaps at the new downbeat. A manually chosen downbeat
    # cannot certify the stretch between it and the last retained anchor.
    cutoff = boundary if pending['boundary_seconds'] is not None else (
        math.nextafter(kept[-1]['seconds'], math.inf) if kept else 0)
    review['unmapped_ranges'] = [{**row, 'end': min(row['end'], cutoff)} for row in review.get('unmapped_ranges', [])
                                 if row['start'] < cutoff]
    if pending['boundary_seconds'] is None and cutoff < boundary:
        review['unmapped_ranges'].append({'start': cutoff, 'end': boundary,
                                         'reason': 'No confirmed alignment before the selected downbeat.'})
    if at < duration:
        review['unmapped_ranges'].append({'start': at, 'end': duration, 'reason': 'Beyond the estimated arrangement. Audio only.'})
    review['summary'] = 'Earlier reference timing retained. Affected beats are provisional estimates.'
    review['limitations'] = review['limitations'][:99] + ['Estimated from saved section tempos and meters. Review against the recording.']
    review['edited_grid'] = {**pending, 'state': 'provisional', 'boundary_seconds': boundary}
    for note in review['sections']:
        if note['section_id'] not in prefix:
            note['note'] = 'Provisional timing. Review the edited section against the recording.'
    model = {**mapping, 'anchors': kept + generated, 'review': review}
    return publish_rebuilt_grid(store, song, mapping, model, pending)


def publish_rebuilt_grid(store, song, mapping, model, pending):
    compatible = store.validate_map(song, model)
    before_alignment, revision = alignment.load(store, song, mapping)
    saved = before_alignment if not before_alignment.get('stale') and revision else pending.get('calibration')
    updated = store.import_map(song, compatible)
    if saved and pending['origin_seconds'] == updated['anchors'][0]['seconds']:
        try:
            alignment.save(store, song, updated, saved, revision)
        except (StudioError, OSError):
            store.import_map(song, mapping)
            raise
    return store.status(song)
