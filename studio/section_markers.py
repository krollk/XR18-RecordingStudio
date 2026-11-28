"""Move arrangement boundaries on a fixed song clock. All calculations use zero-based bars."""
from bisect import bisect_right
from copy import deepcopy
from dataclasses import dataclass
from itertools import pairwise
from math import floor, isfinite
from uuid import uuid4

from . import reference_alignment as alignment, reference_verification as verification
from .edits import EditConflict, digest
from .song_reference_store import structure
from .songs import METERS, beats, check_record, tempo, whole
from .storage import StudioError, utcnow
from .timing_health import sections, signature, _valid_stamp


@dataclass
class Span:
    row: dict
    start: int
    end: int
    pulses: int
    bpm: float
    meter: str


def spans(song, *, playback=False):
    result = []
    offset = 0
    for row in sections(song):
        meter = row.get('meter') or song.get('meter')
        bpm = row.get('bpm') or song.get('bpm')
        if playback:
            # The lyric timeline stops at the first unknown bar range. Musical
            # positions before it still work even if tempo is unavailable.
            bars = row.get('bars')
            if not number(bars) or bars < 1 or int(bars) != bars:
                break
            # Older charts may carry other time signatures. Count the pulses
            # the lyric timeline actually displays for those charts as well.
            parts = str(meter or '').split('/')
            try:
                top = float(parts[0])
            except ValueError:
                break
            if not top.is_integer() or top <= 0:
                break
            pulses = int(top)
            if len(parts) > 1 and parts[1].strip() == '8' and pulses in (6, 9, 12) and song.get('pulse') == 'dotted':
                pulses //= 3
        elif not whole(row.get('bars')) or meter not in METERS or not tempo(bpm):
            raise StudioError('Set the section lengths, tempos and meters before moving a marker.', 422)
        else:
            pulses = beats(meter, song.get('pulse', 'dotted'))
        end = offset + int(row['bars'])
        result.append(Span(row, offset, end, pulses, bpm, meter))
        offset = end
    if len({s.row['id'] for s in result}) != len(result):
        raise StudioError('Resolve duplicate section IDs before moving section markers.', 422)
    return result


def number(v):
    return type(v) in (int, float) and isfinite(v)


class Clock:
    """Match the rehearsal display first. A mapped recording also locates timestamp-only material."""
    def __init__(self, song, chart, mapping):
        self.chart = chart
        self.starts = [s.start for s in chart]
        self.sources = sorted((s for s in chart if whole(s.row.get('start_bar'))
                               and whole(s.row.get('bar_count') or s.row['bars'])
                               and number(s.row.get('start_seconds')) and number(s.row.get('end_seconds'))
                               and s.row['start_seconds'] < s.row['end_seconds']), key=lambda s: s.row['start_seconds'])
        self.downbeat = song.get('first_downbeat_seconds')
        by_id = {s.row['id']: s for s in chart}
        self.points = [(a['seconds'], by_id[a['section_id']].start + a['bar'] - 1 +
                        (a['beat'] - 1) / by_id[a['section_id']].pulses) for a in mapping.get('anchors', [])]
        self.times = [t for t, _ in self.points]
        self.downbeat_times = {pos: t for t, pos in self.points if pos.is_integer()}
        self.gaps = mapping.get('review', {}).get('unmapped_ranges', [])

    def owner(self, bar):
        return self.chart[bisect_right(self.starts, bar) - 1]

    def position(self, seconds, owner):
        if not number(seconds) or seconds < 0:
            return None
        for s in self.sources:
            row = s.row
            if row['start_seconds'] <= seconds <= row['end_seconds'] and whole(owner.row.get('start_bar')):
                fraction = (seconds - row['start_seconds']) / (row['end_seconds'] - row['start_seconds'])
                return owner.start + row['start_bar'] - owner.row['start_bar'] + fraction * (row.get('bar_count') or row['bars'])
        if not self.sources and number(self.downbeat):
            time = self.downbeat
            for s in self.chart:
                if not number(s.bpm) or s.bpm <= 0:
                    return None
                bar_time = s.pulses * 60 / s.bpm
                end = time + (s.end - s.start) * bar_time
                if time <= seconds <= end:
                    return s.start + (seconds - time) / bar_time
                time = end
        i = bisect_right(self.times, seconds) - 1
        if i < 0 or any(g['start'] <= seconds < g['end'] for g in self.gaps):
            return None
        t, pos = self.points[i]
        if t == seconds:
            return pos
        if i + 1 < len(self.points):
            next_time, next_pos = self.points[i + 1]
            if next_pos - pos <= 1 / self.owner(pos).pulses + 1e-8 and not any(
                    g['start'] < next_time and g['end'] > t for g in self.gaps):
                return pos + (next_pos - pos) * (seconds - t) / (next_time - t)
        return None


def item_span(clock, s, row, lane):
    lyrics = lane == 'lyrics'
    repair = row.get('repair_position')
    start = clock.position(row.get('start_seconds'), s)
    end = clock.position(row.get('end_seconds'), s) if lyrics else None
    if repair is not None:
        start = s.start + repair['start'] if number(repair.get('start')) else None
        end = s.start + repair['end'] if number(repair.get('end')) else None
    else:
        bar, beat = (row.get('start_bar'), row.get('start_beat')) if lyrics else (row.get('bar'), row.get('beat'))
        if number(bar) and bar >= 1 and int(bar) == bar and number(beat) and beat >= 1:
            base = s.start + bar - (s.row.get('start_bar') or s.start + 1) if lyrics else s.start + bar - 1
            if not lyrics or 0 <= base < clock.chart[-1].end:
                pulses = clock.owner(base).pulses if lyrics else s.pulses
                if beat < pulses + 1:
                    start = base + (beat - 1) / pulses
    if start is None or start < (0 if lyrics else s.start) or start >= s.end:
        return None, None
    if not lyrics and end is None and row.get('duration_beats'):
        end = start + row['duration_beats'] / s.pulses
    if end is None or lyrics and end <= start:
        end = s.end
    return start, end if lyrics else min(s.end, end)


def transfer_lane(song, old, new, clock, affected, lane):
    entries = []
    for s in old:
        for index, row in enumerate(s.row.get(lane, [])):
            start, end = item_span(clock, s, row, lane)
            entries.append([s, index, row, start, end])
    timed = sorted((e for e in entries if e[3] is not None and (lane != 'lyrics' or (e[2]['text'] or '').strip())),
                   key=lambda e: e[3])
    for left, right in pairwise(timed):
        left[4] = min(left[4], right[3])
    by_id = {s.row['id']: s for s in new}
    for sid in affected:
        by_id[sid].row[lane] = []
    changes = []
    for s, index, original, start, end in entries:
        sid = s.row['id']
        if sid not in affected:
            continue
        row = deepcopy(original)
        label = row.get('chord') if lane == 'chords' else row.get('text')
        if start is None:
            row['repair_position'] = {'start': None, 'end': None}
            by_id[sid].row[lane].append(row)
            changes.append({'lane': lane, 'label': label, 'from': sid, 'to': sid, 'start': None})
            continue
        owner = next(target for target in new if target.start <= start < target.end)
        if lane == 'lyrics':
            target = by_id[sid]
            if start < s.start and target.start - 1 <= start < target.start:
                owner = target
            row['repair_position'] = {'start': start - owner.start, 'end': end - owner.start}
            owner.row.setdefault(lane, []).append(row)
            changes.append({'lane': lane, 'label': label, 'from': sid, 'to': owner.row['id'], 'start': start, 'end': end})
            continue
        if end <= start:
            # A simultaneous later change already masks this row during playback.
            pos = start - owner.start
            row.update(bar=floor(pos)+1, beat=1+(pos % 1)*owner.pulses,
                       repair_position={'start': pos, 'end': pos})
            owner.row.setdefault(lane, []).append(row)
            changes.append({'lane': lane, 'label': label, 'from': sid, 'to': owner.row['id'], 'start': start, 'end': start})
            continue
        for target in new:
            left, right = max(start, target.start), min(end, target.end)
            if right <= left:
                continue
            part = deepcopy(row)
            if left != start or right != end:
                part.setdefault('boundary_group', digest([song['id'], sid, index, original]))
            if left > start:
                # This fragment starts at the boundary; the first part retains the source onset.
                part['start_seconds'] = clock.downbeat_times.get(left)
            pos = left - target.start
            part.update(bar=floor(pos) + 1, beat=1 + (pos % 1) * target.pulses,
                        duration_beats=(right - left) * target.pulses,
                        repair_position={'start': pos, 'end': right - target.start})
            dest = target.row[lane]
            prior = dest[-1] if dest else {}
            if (part.get('boundary_group') and part['boundary_group'] == prior.get('boundary_group')
                    and part['chord'] == prior['chord'] and prior['repair_position']['end'] == pos):
                prior['repair_position']['end'] = right - target.start
                prior['duration_beats'] = (right - target.start - prior['repair_position']['start']) * target.pulses
            else:
                dest.append(part)
            changes.append({'lane': lane, 'label': label, 'from': sid, 'to': target.row['id'], 'start': left, 'end': right})
    return changes


def project(song, mapping, saved, moves):
    old = spans(song)
    ids = [s.row['id'] for s in old]
    if not isinstance(moves, dict) or set(moves) - set(ids[1:]) or any(type(v) is not int for v in moves.values()):
        raise StudioError('Choose an interior section and a whole song bar.', 422)
    draft = deepcopy(song)
    starts = [moves.get(s.row['id'], s.start + 1) - 1 for s in old] + [old[-1].end if old else 0]
    if any(b <= a or b-a > 10000 for a, b in pairwise(starts)):
        raise StudioError('Keep at least one bar in each neighbouring section and stay inside the song.', 422)
    changed = [i for i, s in enumerate(old) if starts[i] != s.start]
    for i in changed:
        if (old[i-1].meter, old[i-1].bpm) != (old[i].meter, old[i].bpm):
            raise StudioError('This boundary has a written tempo or meter change.', 422)
    for row, (a, b) in zip(sections(draft), pairwise(starts)):
        if (row['bars'] != b-a and row.get('bar_count') is None and whole(row.get('start_bar'))
                and number(row.get('start_seconds')) and number(row.get('end_seconds'))):
            row['bar_count'] = row['bars']
        row['bars'] = b-a
    new = spans(draft)
    affected = {a.row['id'] for a, b in zip(old, new) if (a.start, a.end) != (b.start, b.end)}
    if not affected:
        return draft, mapping, [], affected
    grid = mapping.get('anchors', [])
    offsets = {s.row['id']: s.start for s in old}
    if grid or mapping.get('asset') == 'retained' or mapping.get('review', {}).get('edited_grid'):
        by_bar = {}
        for a in grid:
            by_bar.setdefault(offsets[a['section_id']] + a['bar'] - 1, []).append(a)
        for i in changed:
            left, right = sorted((starts[i], old[i].start))
            rows = [a for n in range(left, right) for a in by_bar.get(n, [])]
            last = by_bar.get(right, [])
            if (len(rows) != (right-left)*old[i].pulses or not last or last[0]['beat'] != 1
                    or any(g['start'] < last[0]['seconds'] and g['end'] > rows[0]['seconds']
                           for g in mapping.get('review', {}).get('unmapped_ranges', []))):
                raise StudioError('Missing reference beats at this boundary. Prepare or recover the grid first.', 422)
    effective = alignment.adjusted(mapping, saved, song['bpm']) if grid and saved else mapping
    clock = Clock(song, old, effective)
    changes = []
    for lane in ('lyrics', 'chords'):
        changes.extend(transfer_lane(song, old, new, clock, affected, lane))
    for cue in (draft.get('arrangement') or {}).get('cues', []):
        sid = cue['section_id']
        if sid not in affected:
            continue
        prior = next(s for s in old if s.row['id'] == sid)
        if not whole(cue.get('bar'), high=prior.end-prior.start):
            raise StudioError('Give the custom cue a song position before moving this boundary.', 422)
        bar = offsets[sid] + cue['bar'] - 1
        if not 0 <= bar < starts[-1]:
            raise StudioError('A custom cue lies outside the song.', 422)
        target = new[bisect_right(starts, bar)-1]
        changes.append({'lane': 'cues', 'label': cue['text'], 'from': sid, 'to': target.row['id'], 'start': bar})
        cue.update(section_id=target.row['id'], bar=bar-target.start+1)
    affected.update(c['to'] for c in changes)
    for a, b in zip(old, new):
        if a.row['id'] in affected:
            b.row.pop('timing_acceptance', None)
            b.row.pop('timing_checked_prefix_signature', None)
        elif a.row.get('timing_checked_signature') and (_valid_stamp(song,a.row,a.row['timing_checked_signature'])
                or a.row.get('timing_checked_prefix_signature') == signature(song,a.row)):
            if signature(song,a.row) != signature(draft,b.row):
                b.row['timing_checked_prefix_signature'] = signature(draft,b.row)
    updated = deepcopy(mapping)
    for anchor in updated.get('anchors', []):
        bar = offsets[anchor['section_id']] + anchor['bar'] - 1
        target = new[bisect_right(starts, bar)-1]
        anchor.update(section_id=target.row['id'], bar=bar-target.start+1)
    updated['structure_sha256'] = structure(draft)
    edited = updated.get('review', {}).get('edited_grid')
    if edited:
        seam = next((a for a in updated['anchors'] if a['section_id'] == edited['section_id'] and a['bar']==a['beat']==1), None)
        edited['boundary_seconds'] = seam['seconds'] if seam else None
    return check_record(draft), updated, changes, affected


def commit(songs, current, old, draft, source, mapping, saved, affected):
    versions = songs.versions
    index = versions.begin(current)
    versions.stage(index, old, 'recovery', at=utcnow(), reason='Before moving section markers')
    if source.get('anchors'):
        store = songs.reference.store
        checked = verification.status(store, old, source)
        draft['_reference_workspace'] = uuid4().hex
        paths = versions._paths(draft)
        mapping = store.validate_map(draft, mapping)
        versions._write(paths['beat_map'], mapping)
        if saved:
            versions._write(paths['alignment'], {**saved, 'base_bpm': draft['bpm'], 'map_sha256': alignment.fingerprint(mapping),
                                                 'basis': 'user-listening-adjustment', 'verified': False})
            bases = verification.section_bases(draft, mapping, saved)
            prior = verification.records(store, old, source, saved)
            checks = {sid: bases[sid] if sid in checked['sections'] and sid not in affected else prior[sid]
                      for sid in prior if sid in bases}
            if checks:
                versions._write(paths['listening_checks'], {'sections': checks, 'method': 'checked-by-ear'})
    versions.stage(index, draft, 'minor', at=utcnow(), reason='Moved section markers')
    updated = [draft if item['id'] == old['id'] else item for item in current['value']['songs']]
    versions.commit({**current, 'value': {**current['value'], 'songs': updated}}, index=index, label='Move section markers')
    return songs._read_with_reference_audio()


def calculate(transport, payload):
    songs = transport.songs
    current = songs.document.read()
    song = songs.saved_song(payload.get('song_id'))
    status = transport._saved_status({'song_id': song['id']})
    if payload['action'] == 'reference-marker-snapshot':
        return {'song': song, 'revision': current['revision'], 'reference': status}
    if current['revision'] != payload.get('revision') or status['status_revision'] != payload.get('status_revision'):
        raise EditConflict()
    source = transport.store.status(song)
    action = payload['action']
    if action == 'reference-marker-prepare-grid':
        if source.get('asset') != 'retained' or transport.store.map_path(song).exists():
            raise StudioError('Choose a retained recording without a saved grid.', 422)
        if not spans(song):
            raise StudioError('Add section bars before preparing a grid.', 422)
        if not transport.store.prepare_research_grid(song):
            transport.store.create_bpm_grid(song)
        return transport._saved_status({'song_id': song['id']})
    if action == 'reference-marker-calibrate':
        if source.get('timing') != 'unverified' or source.get('asset') != 'retained':
            raise StudioError('Prepare a reference grid before saving alignment.', 422)
        calibration = payload.get('alignment')
        if not isinstance(calibration, dict) or set(calibration) != {'offset_seconds', 'bpm'}:
            raise StudioError('Supply both grid BPM and offset.', 422)
        _, revision = alignment.load(transport.store, song, source)
        alignment.save(transport.store, song, source, calibration, revision)
        return transport._saved_status({'song_id': song['id']})
    if source.get('timing') == 'unavailable' and ((song.get('audio_quality') or {}).get('source_manifest') or {}).get('audio_sha256'):
        raise StudioError(source['message'], 422)
    saved = status.get('saved_alignment')
    if saved and saved.get('stale'):
        raise StudioError('Review and save the current reference calibration before moving markers.', 422)
    draft, mapping, changes, affected = project(song, source, saved, payload.get('moves', {}))
    if payload['action'] == 'reference-marker-save':
        return commit(songs, current, song, draft, source, mapping, saved, affected) if affected else songs._read_with_reference_audio()
    if payload['action'] == 'reference-marker-preview':
        return {'song': draft, 'changes': changes}
    return draft, mapping, saved
