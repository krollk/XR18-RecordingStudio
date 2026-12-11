"""Reconstruct word anchors for a playback chart without changing the song library."""
import copy
import json
from functools import lru_cache

from . import reference_alignment
from .chord_placement import at_position, at_time, interval, section_segments
from .edits import digest
from .lyric_words import finite, match_word_timings, tokens
from .song_cue import repeatable_words
from .song_reference_store import research_beat_anchors, research_grid_sections
from .song_playability import research_lyric_position
from .storage import StudioError
from .timing_repair import grid, saved_lyric_onset
from .timing_cache import file_stamp


TRANSCRIPTS = ('music-lyric-independent-repair.json', 'music-playability-evidence.json', 'music-cloud-measurements.json')


def _file_stamp(path):
    try:
        return tuple(file_stamp(path.stat()))
    except FileNotFoundError:
        return None


def _stamp(path):
    try:
        return _file_stamp(path)
    except OSError:
        return None


def _read(path):
    with path.open(encoding='utf-8-sig') as stream:
        value = json.load(stream)
    return value if isinstance(value, dict) else {}


def _manifest(song):
    quality = song.get('audio_quality')
    manifest = quality.get('source_manifest') if isinstance(quality, dict) else None
    return manifest if isinstance(manifest, dict) else {}


@lru_cache(maxsize=256)
def _manifest_sha(path, stamp):
    return _read(path).get('audio_sha256')


def _sample(text, onset, raw, offset):
    """Match a whole phrase at this occurrence; ambiguous pickups stay unplaced."""
    wanted = tokens(text)
    if not wanted or not finite(onset) or not finite(offset):
        return []
    matches = []
    for i, entry in enumerate(raw):
        start = entry.get('start')
        if finite(start) and abs(offset + start - onset) <= .151:
            words = match_word_timings(text, raw[i:i+len(wanted)], offset)
            if words:
                matches.append(words)
    return matches[0] if len(matches) == 1 else []


def _entries(response):
    return [w for w in response.get('words', []) if isinstance(w, dict) and w.get('type', 'word') == 'word'
            and tokens(w.get('text') or w.get('word') or '')]


def _paired(decisions, windows):
    result = []
    for row in decisions:
        text = row.get('text')
        if (not row.get('accepted') or row.get('analysis_variant_used') or row.get('scope') == 'line onset'
                or not isinstance(text, str) or not finite(row.get('start_seconds'))):
            continue
        samples = []
        for raw, offset, allowed in windows:
            if allowed is not None and row.get('line_number') not in allowed:
                continue
            words = _sample(text, row['start_seconds'], raw, offset)
            if not words:
                continue
            matched = []
            for prior in samples:
                matched = repeatable_words(text, {'word_timings': prior}, {'word_timings': words})
                if matched:
                    break
            if matched:
                result.append((text, matched))
                break
            samples.append(words)
    return result


def _recorded_lines(lines):
    result = []
    for row in lines:
        words = match_word_timings(row.get('text'), row.get('word_timings'))
        if words:
            result.append((row['text'], words))
    return result


@lru_cache(maxsize=32)
def _indexed_words(path, sha, stamp):
    index = _read(path)
    return _recorded_lines(index.get('lines', [])) if index.get('audio_sha256') == sha else []


@lru_cache(maxsize=16)
def _transcript_windows(path, sha, stamp):
    report = _read(path)
    if path.name == 'music-playability-evidence.json':
        if (report.get('manifest') or {}).get('audio_sha256') != sha:
            return []
        return [(0, _entries(report.get('lyrics') or {}))]
    if path.name == 'music-lyric-independent-repair.json':
        return [(region['start'], _entries(region['response'])) for region in report.get('regions', [])
                if region.get('status') == 'completed']
    lyrics = report.get('lyrics') or {}
    if lyrics.get('status') == 'succeeded':
        return [(0, _entries(lyrics.get('measurement') or lyrics.get('output') or {}))]
    return []


@lru_cache(maxsize=32)
def _cloud_words(path, stamp, reviewed_stamp):
    report = _read(path)
    decisions = report.get('output', {}).get('line_alignments', [])
    if reviewed_stamp:
        decisions = _read(path.with_name('music-reviewed-lyrics.json')).get('line_alignments', decisions)
    windows = []
    for e in report.get('evidence', []):
        if e.get('kind') in ('full', 'window'):
            allowed = {row['line_number'] for row in e.get('quality', {}).get('lines', [])
                       if row.get('structural_checks_passed')}
            windows.append((_entries(e['response']), e.get('start', 0), allowed))
    return _recorded_lines(d for d in decisions if d.get('accepted')) + _paired(decisions, windows)


@lru_cache(maxsize=64)
def _section_words(path, sha, stamps):
    job = _read(path.parent/'job.json')
    if job.get('mapping', {}).get('audio_sha256') != sha:
        return []
    decisions = _read(path/'decisions.json')
    windows = []
    for name in ('section-0.json', 'section-1.json'):
        if (path/name).is_file():
            sample = _read(path/name)
            windows.append((_entries(sample['response']), sample['start'], None))
    for sample_path in sorted(path.glob('phrase-*-False-*.json')):
        index = int(sample_path.name.split('-')[1])
        sample = _read(sample_path)
        windows.append((_entries(sample['response']), sample['start'], {index+1}))
    return _recorded_lines(d for d in decisions.values() if d.get('accepted')) + _paired(decisions.values(), windows)


class WordArchives:
    def __init__(self, state):
        self.state = state

    def manifests(self):
        return (self.state/'song-cloud-jobs').glob('*/reference/reference-manifest.json')

    def decisions(self):
        return (self.state/'timing-repairs').glob('*/*/decisions.json')

    @staticmethod
    def section_files(decision):
        work = decision.parent
        return [work.parent/'job.json', decision, work/'section-0.json', work/'section-1.json',
                *sorted(work.glob('phrase-*-False-*.json'))]

    def revision(self):
        """Observe every file that can contribute words, without reading the transcript bodies."""
        # Traversal order breaks ties between equally close word observations.
        try:
            files = []
            for manifest in self.manifests():
                root = manifest.parents[1]
                files.append(manifest)
                files.extend(root/name for name in ('music-lyric-words.json', 'music-cue-alignment.json',
                                                     'music-reviewed-lyrics.json', *TRANSCRIPTS))
            for decision in self.decisions():
                files.extend(self.section_files(decision))
            return digest([(str(path), _file_stamp(path)) for path in files])
        except OSError:
            return None

    def candidates(self, sha, sections):
        by_text = {}
        requested = [(row['text'], row['start_seconds']) for section in sections for row in section.get('lyrics', [])
                     if row.get('text') and finite(row.get('start_seconds'))]

        def add(rows):
            for text, words in rows:
                by_text.setdefault(tuple(tokens(text)), []).append(words)

        # Folder names come from the two research stores. The recording hash is
        # authoritative even when a song was copied or its title was changed.
        for manifest in self.manifests():
            try:
                if _manifest_sha(manifest, _stamp(manifest)) != sha:
                    continue
                index = manifest.parents[1]/'music-lyric-words.json'
                if index_stamp := _stamp(index):
                    indexed = _indexed_words(index, sha, index_stamp)
                    if indexed:
                        add(indexed)
                        continue
                path = manifest.parents[1]/'music-cue-alignment.json'
                if stamp := _stamp(path):
                    add(_cloud_words(path, stamp, _stamp(path.with_name('music-reviewed-lyrics.json'))))
                for name in TRANSCRIPTS:
                    path = manifest.parents[1]/name
                    if stamp := _stamp(path):
                        for offset, entries in _transcript_windows(path, sha, stamp):
                            if entries:
                                for text, start in requested:
                                    words = _sample(text, start, entries, offset)
                                    if words:
                                        add([(text, words)])
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue
        section_keys = {digest(s['id']) for s in sections}
        for path in self.decisions():
            work = path.parent
            if work.name not in section_keys:
                continue
            try:
                files = self.section_files(path)
                add(_section_words(work, sha, tuple((p.name, _stamp(p)) for p in files)))
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue
        return by_text


def project_words(song, mapping, archives):
    arrangement = copy.deepcopy(song.get('arrangement'))
    if not arrangement:
        return arrangement
    sha = _manifest(song).get('audio_sha256')
    sections = arrangement['sections']
    usable = sha and mapping.get('audio_sha256') == sha and len(mapping.get('anchors', [])) >= 2
    archive = None
    if usable:
        offsets, points = grid(song, mapping)
    for section in sections:
        segments = []
        claims = {}
        if usable:
            origin = offsets[section['id']][0]
            segments = section_segments(points, origin, section['bars'], mapping.get('review', {}).get('unmapped_ranges', []))
        for line in section.get('lyrics', []):
            source = line.pop('word_timings', None)
            binding = line.pop('word_timing_audio_sha256', None)
            if not segments or not line.get('text'):
                continue
            onset = saved_lyric_onset(line, section, offsets, points, mapping)
            when = at_position(onset-origin, segments) if onset is not None else None
            # Research saves line cues on the section tempo clock. Recognise its
            # exact projection, so a non-uniform recording grid can't displace
            # the evidence. Explicit marker edits still use the saved beat.
            if (onset is not None and 'repair_position' not in line and
                    research_lyric_position(sections, line.get('start_seconds')) ==
                    (line.get('start_bar'), line.get('start_beat'))):
                when = line['start_seconds']
            if when is None:
                continue
            words = match_word_timings(line['text'], source) if binding == sha else []
            if not words:
                if archive is None:
                    archive = archives.candidates(sha, sections)
                matches = archive.get(tuple(tokens(line['text'])), [])
                words = min(matches, key=lambda w: abs(w[0]['start_seconds']-when), default=[])
            # A moved marker or a repeated chorus must still identify the same onset.
            if not words or abs(words[0]['start_seconds']-when) > .151:
                continue
            ending = (line.get('repair_position') or {}).get('end')
            end_time = at_position(ending, segments) if ending is not None else line.get('end_seconds')
            if finite(end_time) and words[-1]['end_seconds'] > end_time+.151:
                continue
            if not interval(words[0]['start_seconds'], words[-1]['end_seconds'], segments):
                continue
            projected = []
            for word in words:
                start, end = interval(word['start_seconds'], word['end_seconds'], segments)
                projected.append({**word, 'start': start, 'end': end})
            line['word_timings'] = projected
            observation = tuple((w['start_seconds'], w['end_seconds']) for w in words)
            claims.setdefault(observation, []).append((abs(words[0]['start_seconds']-when), line))
        for owners in claims.values():
            if len(owners) > 1:
                owners.sort(key=lambda pair: pair[0])
                unique = owners[1][0] - owners[0][0] > 1e-8
                for _, row in owners[1 if unique else 0:]:
                    row.pop('word_timings')
        if any(line.get('word_timings') for line in section.get('lyrics', [])):
            pulses = offsets[section['id']][1]
            for chord in section.get('chords', []):
                if chord.get('repair_position') or (chord.get('bar') is not None and chord.get('beat') is not None):
                    continue
                pos = at_time(chord.get('start_seconds'), segments)
                if pos is not None and 0 <= pos < section['bars']:
                    chord.update(bar=int(pos)+1, beat=1+(pos % 1)*pulses)
    return arrangement


def playback_arrangement(song, store, archives, alignment=None):
    """Resolve the same saved or live listening grid as the playback transport."""
    if manifest := _manifest(song):
        try:
            mapping = store.status(song)
            if mapping.get('timing') == 'unverified':
                saved, _ = reference_alignment.load(store, song, mapping)
                if saved.get('stale'):
                    mapping = {}
                else:
                    settings = reference_alignment.validate(alignment, song['bpm']) if alignment else saved
                    mapping = reference_alignment.adjusted(mapping, settings, song['bpm'])
            elif mapping.get('can_prepare_review'):
                sections = research_grid_sections(song, manifest['decoded_duration_seconds'])
                anchors, _ = research_beat_anchors(sections, song['audio_quality'].get('beat_anchors'))
                mapping = {**mapping, 'anchors': anchors}
            return project_words(song, mapping, archives)
        except (OSError, StudioError, ValueError, KeyError, TypeError):
            pass  # Missing evidence must never prevent opening a playable chart.
    return project_words(song, {}, archives)
