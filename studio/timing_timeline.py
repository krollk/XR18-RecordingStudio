"""Bounded recording timeline and explicit human timing edits (XRSM-17)."""
import copy
import math
import wave
from array import array

from .storage import StudioError
from .lyric_words import fit_archived_words, match_word_timings, set_word_timings
from .timing_cache import file_stamp, read_cache, write_cache
from .timing_repair import grid
from .chord_placement import at_position, at_time, interval, mapped_chord_span, section_segments
from .timing_review import overlay


def acceptance_snapshot(song, section, kind):
    """Owner acceptance is tied to the saved content, not to an analysis job."""
    fields = ('chord', 'bar', 'beat', 'start_seconds', 'duration_beats') if kind == 'chords' else (
        'text', 'start_seconds', 'end_seconds', 'start_bar', 'start_beat')
    return {'bars': section.get('bars'), 'bpm': section.get('bpm') or song.get('bpm'),
            'meter': section.get('meter') or song.get('meter'), 'pulse': song.get('pulse', 'dotted'),
            'origin': section.get('start_bar'),
            'items': [[*[r.get(k) for k in fields],
                       [r['repair_position'].get('start'), r['repair_position'].get('end')] if r.get('repair_position') else None]
                      for r in section.get(kind, [])]}


def lane_accepted(song, section, kind):
    review = (section.get('timing_acceptance') or {}).get(kind) or {}
    return review.get('snapshot') == acceptance_snapshot(song, section, kind)


def chord_pattern(song, section):
    """Saved musical positions, never absolute recording timestamps or new research."""
    from .songs import beats
    pulses = beats(section.get('meter') or song['meter'], song.get('pulse', 'dotted'))
    rows = section.get('chords', [])
    starts = [(r.get('repair_position') or {}).get('start',
        r['bar']-1+(r['beat']-1)/pulses if r.get('bar') and r.get('beat') else None) for r in rows]
    chords = []
    for row, start in zip(rows, starts):
        if type(start) not in (int, float) or not 0 <= start < (section.get('bars') or 0): continue
        end = (row.get('repair_position') or {}).get('end')
        if end is None:
            end = start+row['duration_beats']/pulses if row.get('duration_beats') else min(
                [p for p in starts if p is not None and p > start]+[section['bars']])
        if type(end) not in (int, float) or not start < end <= section['bars']: continue
        chords.append({'chord': row['chord'], 'from': start, 'to': end})
    return {'id': section['id'], 'name': section['name'], 'bars': section.get('bars') or 0,
            'meter': section.get('meter') or song['meter'], 'pulses': pulses,
            'chords': sorted(chords, key=lambda c: c['from']), 'skipped': len(rows)-len(chords)}


def section_grid(job, sid):
    section = next((s for s in job['song']['arrangement']['sections'] if s['id'] == sid), None)
    if section is None or sid not in job.get('section_ids', []):
        raise StudioError('Choose a section in this review.', 422)
    if in_edited_grid(job, sid, 'pending'):
        raise StudioError('This section needs its reference beat map rebuilt in Edit alignment before the timeline can be saved.', 422)
    offsets, points = grid(job['song'], job['mapping'])
    origin, pulses = offsets[sid]
    gaps = job['mapping'].get('review', {}).get('unmapped_ranges', [])
    segments = section_segments(points, origin, section['bars'], gaps)
    if not segments:
        raise StudioError('This section has no continuous reference beats. Review its reference alignment first.', 422)
    return section, pulses, segments


def in_edited_grid(job, sid, state):
    from .reference_recovery import edited_state
    return edited_state(job['song'], job['mapping'], sid) == state


def preserve_other_lane(job):
    return bool((job['mapping'].get('review') or {}).get('edited_grid', {}).get('sections'))


def chord_regions(section, pulses, recovered_segments=None):
    rows = section.get('chords', [])
    starts = [(row.get('repair_position') or {}).get('start',
        row['bar']-1+(row['beat']-1)/pulses if row.get('bar') and row.get('beat') else None) for row in rows]
    if recovered_segments:
        starts = [
            at_time(row.get('start_seconds'), recovered_segments)
            if start is None and (row.get('timing_review') or {}).get('status') != 'unresolved' else start
            for row, start in zip(rows, starts)
        ]
    for row, start in zip(rows, starts):
        end = (row.get('repair_position') or {}).get('end')
        if end is None and start is not None:
            end = start+row['duration_beats']/pulses if row.get('duration_beats') else min(
                [pos for pos in starts if pos is not None and pos > start]+[section['bars']])
        yield row, start, end


def discard_unplaced_chords(song, section, pulses, segments, recovered_segments=None):
    regions = list(chord_regions(section, pulses, recovered_segments))
    placed = [(row, start, end) for row, start, end in regions if mapped_chord_span(
        at_position(start, segments), at_position(end, segments), segments, section['bars'])]
    if len(placed) == len(regions):
        return
    accepted = lane_accepted(song, section, 'chords')
    section['chords'] = [row for row, _, _ in placed]
    for (row, start, end), (_, _, remaining_end) in zip(placed, chord_regions(section, pulses, recovered_segments)):
        # Keep an inferred ending if its following chord was discarded.
        if end != remaining_end:
            row['duration_beats'] = (end-start)*pulses
    if accepted:
        section['timing_acceptance']['chords']['snapshot'] = acceptance_snapshot(song, section, 'chords')


def research_preview(job, sid):
    section, pulses, segments = section_grid(job, sid)
    result = next((row for row in job.get('sections', []) if row['section_id'] == sid), {})
    history = [row for row in job.get('timeline_history', []) if row['section_id'] == sid]
    chart = {'bars': section['bars'], 'chords': []}
    suggestions = []
    if not any(row['chords'] for row in history):
        evidence = result.get('chords', {})
        # Start with an empty lane. Supported results take precedence over
        # uncertain candidates when the two cover the same time.
        for row in evidence.get('unresolved', []) + evidence.get('events', []):
            start = row.get('start_seconds')
            end = row.get('end_seconds')
            if end is None:
                end = at_position((row.get('repair_position') or {}).get('end'), segments)
            span = mapped_chord_span(start, end, segments, section['bars'])
            symbol = (row.get('chord') or row.get('candidate') or '?').replace(':maj', '').replace(':min', 'm').strip()
            note = row.get('reason') or 'Research proposal'
            if span and symbol and symbol not in ('?', 'X', 'N', 'no_chord') and len(symbol) <= 32:
                a, b = span
                overlay(chart, {'chord': symbol, 'repair_position': {'start': a, 'end': b},
                                'review_note': note}, pulses)
            else:
                suggestions.append({'chord': symbol, 'reason': row.get('reason') or
                                    'No usable chord with continuous reference timing.'})
    chords = []
    for row, a, b in chord_regions(chart, pulses):
        start, end = at_position(a, segments), at_position(b, segments)
        span = mapped_chord_span(start, end, segments, section['bars'])
        if span and span[1] - span[0] > 1e-8:
            chords.append({'id': f"research-{job['id']}-{len(chords)}", 'chord': row['chord'],
                           'start': start, 'end': end, 'note': row['review_note']})
    lyrics = []
    if not any(row['lyrics'] for row in history):
        for row in result.get('rows', []):
            index, start = row['index'], row.get('start_seconds')
            pos = at_time(start, segments)
            if 0 <= index < len(section['lyrics']) and pos is not None and -1 <= pos < section['bars']:
                lyrics.append({'index': index, 'text': section['lyrics'][index]['text'] or '', 'start': start,
                               'note': ' '.join(row.get('reasons', [])) or 'Research proposal'})
                if row.get('status') == 'proposed' and row.get('word_timings'):
                    lyrics[-1]['word_timings'] = row['word_timings']
    return {'chords': chords or None, 'lyrics': lyrics, 'suggestions': suggestions}


def model(job, sid, *, saved_only=False):
    section, pulses, segments = section_grid(job, sid)
    recovered_segments = segments if in_edited_grid(job, sid, 'reused') else None
    chart = copy.deepcopy(section)
    result = next((r for r in job.get('sections', []) if r['section_id'] == sid), {})
    suggestions = []
    history = [h for h in job.get('timeline_history', []) if h['section_id'] == sid]
    if not saved_only and not any(h['chords'] for h in history):
        for row in result.get('chords', {}).get('events', []) + result.get('chords', {}).get('unresolved', []):
            start = row.get('start_seconds')
            end = row.get('end_seconds') or at_position((row.get('repair_position') or {}).get('end'), segments)
            span = interval(start, end, segments) if start is not None and end is not None else None
            symbol = (row.get('chord') or row.get('candidate') or '?').replace(':maj', '').replace(':min', 'm')
            if span and symbol not in ('?', 'X', 'N', 'no_chord') and 0 <= span[0] < span[1] <= section['bars']+1e-8:
                a, b = span
                overlay(chart, {'chord': symbol, 'bar': math.floor(a)+1, 'beat': 1+(a % 1)*pulses,
                    'start_seconds': start, 'duration_beats': (b-a)*pulses,
                    'repair_position': {'start': a, 'end': b}, 'review_note': row.get('reason') or 'Research proposal'}, pulses)
            else:
                suggestions.append({'chord': symbol, 'reason': row.get('reason') or 'No continuous reference timing for this proposal.'})
    chords = []
    for i, (row, pos, end) in enumerate(chord_regions(chart, pulses, recovered_segments)):
        start_time, end_time = at_position(pos, segments), at_position(end, segments)
        unplaced = mapped_chord_span(start_time, end_time, segments, section['bars']) is None
        review = row.get('timing_review') or {}
        note = ' '.join(review.get('reasons', [])) if review.get('status') == 'unresolved' else ''
        chords.append({'id': f'chord-{i}', 'chord': row['chord'], 'start': start_time,
            'end': end_time, 'note': row.get('review_note') or note or ('Saved chord · Check placement' if recovered_segments else 'Saved chord'),
            'preserved': unplaced})
    lyrics = []
    for i, line in enumerate(section['lyrics']):
        proposal = next((r for r in result.get('rows', []) if r['index'] == i), {}) if not saved_only and not any(h['lyrics'] for h in history) else {}
        pos = (line.get('repair_position') or {}).get('start')
        if pos is None and line.get('start_bar') and line.get('start_beat'):
            offsets, _ = grid(job['song'], job['mapping'])
            pos = line['start_bar']-(section.get('start_bar') or offsets[sid][0]+1)+(line['start_beat']-1)/pulses
        start = proposal.get('start_seconds')
        if start is None: start = at_position(pos, segments) if pos is not None else line.get('start_seconds')
        mapped = at_time(start, segments)
        if mapped is None or not -1 <= mapped < section['bars']: start = None
        lyrics.append({'id': f'lyric-{i}', 'index': i, 'text': line['text'] or '', 'start': start,
            'note': ' '.join(proposal.get('reasons', [])) or ('Research proposal' if proposal else 'Saved lyric')})
        evidence = proposal or line
        if (start is not None and evidence.get('start_seconds') is not None and
                abs(start - evidence['start_seconds']) <= 1e-8 and
                evidence.get('status') != 'unresolved' and evidence.get('text') == line['text'] and
                evidence.get('word_timing_audio_sha256') == job['mapping'].get('audio_sha256')):
            words = match_word_timings(line['text'], evidence.get('word_timings'))
            if words:
                lyrics[-1]['word_timings'] = words
    return {'section_id': sid, 'name': section['name'], 'bars': section['bars'], 'pulses': pulses,
        'meter': section.get('meter') or job['song']['meter'], 'bpm': section.get('bpm') or job['song']['bpm'],
        'segments': segments, 'chords': chords, 'lyrics': lyrics, 'suggestions': suggestions,
        'preserve_other_lane': preserve_other_lane(job),
        'copy_sources': [chord_pattern(job['song'], s) for s in job['song']['arrangement']['sections'] if s['id'] != sid],
        'accepted': {kind: lane_accepted(job['song'], section, kind) and (saved_only or not result or any(h[kind] for h in history))
                     for kind in ('chords', 'lyrics')}}


def apply(job, song, payload):
    sid = payload.get('section_id')
    frozen, pulses, segments = section_grid(job, sid)
    section = next(s for s in song['arrangement']['sections'] if s['id'] == sid)
    if payload.get('chords') is None and payload.get('lyrics') is None:
        raise StudioError('Accept a lane before applying changes.', 422)
    review = {'status': 'proposed', 'accepted': True, 'reasons': [], 'job_id': job['id'], 'basis': 'human listening review'}
    word_changes = []
    if payload.get('chords') is not None:
        rows = payload['chords']
        if not isinstance(rows, list) or len(rows) > 512: raise StudioError('Use at most 512 chord changes.', 422)
        output = []
        baseline = {c['id']: c for c in model(job, sid, saved_only=payload.get('view') == 'saved')['chords'] if c['preserved']}
        identifiers = [r.get('id') for r in rows if isinstance(r, dict) and r.get('id') is not None]
        if any(not isinstance(i, str) for i in identifiers) or len(set(identifiers)) != len(identifiers):
            raise StudioError('Chord marker identities must be unique.', 422)
        for row in rows:
            if not isinstance(row, dict): raise StudioError('Invalid chord marker.', 422)
            original = baseline.get(row.get('id'))
            if original and all(row.get(k) == original[k] for k in ('chord', 'start', 'end')):
                continue
            symbol = row.get('chord')
            if not isinstance(symbol, str) or not 1 <= len(symbol.strip()) <= 32 or symbol.strip() == '?':
                raise StudioError('Give each chord a symbol before accepting the lane.', 422)
            span = mapped_chord_span(row.get('start'), row.get('end'), segments, frozen['bars'])
            if span is None:
                raise StudioError(f'Place {symbol.strip()} and its ending inside continuous mapped beats in this section.', 422)
            a, b = span
            if abs(a-round(a)) < 1e-9: a = float(round(a))
            output.append({'chord': symbol.strip(), 'bar': math.floor(a+1e-9)+1, 'beat': 1+(a % 1)*pulses,
                'duration_beats': (b-a)*pulses, 'start_seconds': row['start'], 'source_url': None,
                'timing_basis': 'transcription', 'repair_position': {'start': a, 'end': b}, 'timing_review': copy.deepcopy(review)})
        output.sort(key=lambda r: r['repair_position']['start'])
        if any(a['repair_position']['end'] > b['repair_position']['start']+1e-8 for a,b in zip(output, output[1:])):
            raise StudioError('Chord regions overlap. Move their edges before accepting.', 422)
        section['chords'] = output
    elif not preserve_other_lane(job):
        recovered_segments = segments if in_edited_grid(job, sid, 'reused') else None
        discard_unplaced_chords(song, section, pulses, segments, recovered_segments)
    if payload.get('lyrics') is not None:
        rows = payload['lyrics']
        original = section['lyrics']
        text_edit = payload.get('view') == 'saved'
        if (not isinstance(rows, list) or len(rows) > 512 or
                any(not isinstance(r, dict) or type(r.get('index')) is not int for r in rows) or
                sorted(r['index'] for r in rows) != list(range(len(rows)))):
            raise StudioError('Keep every lyric line in its original order.', 422)
        ordered = sorted(rows, key=lambda row: row['index'])
        sources = [row.get('source_index', row['index']) if text_edit else row['index'] for row in ordered]
        if (any(index is not None and type(index) is not int for index in sources) or
                [index for index in sources if index is not None] != list(range(len(original)))):
            raise StudioError('Keep every lyric line in its original order.', 422)
        output = []
        result = next((r for r in job.get('sections', []) if r['section_id'] == sid), {})
        proposals = {r['index']: r for r in result.get('rows', []) if r.get('status') == 'proposed'}
        audio_sha256 = job['mapping'].get('audio_sha256')
        for row, index in zip(ordered, sources):
            t = row.get('start')
            pos = at_time(t, segments)
            if t is not None and (pos is None or not -1 <= pos < frozen['bars']):
                raise StudioError('Place lyrics on mapped beats within this section or its one-bar pickup.', 422)
            line = copy.deepcopy(original[index]) if index is not None else {'text': ''}
            if text_edit and ('text' in row or index is None):
                value = row.get('text')
                if (not isinstance(value, str) or len(value) > 4000 or
                        (not value.strip() and (index is None or (line['text'] or '') != value))):
                    raise StudioError('Enter lyric text of up to 4,000 characters.', 422)
                if value != (line['text'] or ''):
                    line['text'] = value
            evidence = original[index] if index is not None else {}
            proposal = proposals.get(index, {})
            if row.get('word_timings') and row['word_timings'] == proposal.get('word_timings'):
                evidence = proposal
            # Client-supplied intervals cannot create measurements. Use only
            # evidence for the unchanged text, occurrence, recording and onset.
            keep = (t is not None and evidence.get('start_seconds') is not None and
                    abs(t - evidence['start_seconds']) <= 1e-8 and
                    line['text'] == evidence.get('text') and
                    audio_sha256 == evidence.get('word_timing_audio_sha256'))
            set_word_timings(line, evidence.get('word_timings') if keep else None, audio_sha256)
            if index is not None and line.get('word_timings') != original[index].get('word_timings'):
                word_changes.append(line)
            line.update(start_seconds=t, end_seconds=None, start_bar=None, start_beat=None, cue_bar=None,
                repair_position={'start': pos, 'end': None},
                timing_review=copy.deepcopy(review) if pos is not None else {'status': 'unresolved', 'reasons': ['Unplaced in listening review.'], 'job_id': job['id']})
            output.append(line)
        section['lyrics'] = output
    for kind in ('chords', 'lyrics'):
        if payload.get(kind) is not None:
            section.setdefault('timing_acceptance', {})[kind] = {'basis': 'human listening review',
                'job_id': job['id'], 'snapshot': acceptance_snapshot(song, section, kind)}
    fit_archived_words(song, word_changes)
    return sid


def peaks(path, count=1800):
    with wave.open(str(path), 'rb') as wav:
        if wav.getsampwidth() != 2 or wav.getnchannels() != 1:
            raise StudioError('Unsupported review waveform.', 422)
        samples = array('h', wav.readframes(wav.getnframes()))
        import sys
        if sys.byteorder != 'little': samples.byteswap()
    stride = max(1, math.ceil(len(samples)/count))
    return [round(max(abs(v) for v in samples[i:i+stride])/32768, 4) for i in range(0, len(samples), stride)]


def review_peaks(clip, values=None):
    """Reuse peaks only while the WAV file that produced them is unchanged."""
    stamp = file_stamp(clip.stat())
    cache_path = clip.with_suffix('.peaks-v1.json')
    if values is None:
        cached = read_cache(cache_path)
        peaks_on_disk = cached.get('values')
        if (
            cached.get('clip') == stamp and isinstance(peaks_on_disk, list)
            and 0 < len(peaks_on_disk) <= 1800
            and all(type(value) in (int, float) and 0 <= value <= 1 for value in peaks_on_disk)
        ):
            return peaks_on_disk
        values = peaks(clip)
    if file_stamp(clip.stat()) == stamp:
        write_cache(cache_path, {'clip': stamp, 'values': values})
    return values
