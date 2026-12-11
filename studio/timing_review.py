"""Per-item review of immutable timing evidence; no automatic acceptance."""
import copy
import math
from .storage import StudioError
from .lyric_words import fit_archived_words, set_word_timings


def items(job):
    result = {}
    for section in job.get('sections', []):
        sid = section['section_id']
        for row in section.get('rows', []):
            result[f"{sid}:lyric:{row['index']}"] = (section, 'lyric', row, row['status'] == 'proposed')
        for index, row in enumerate(section.get('chords', {}).get('events', [])):
            result[f'{sid}:chord:{index}'] = (section, 'chord', row, True)
        for index, row in enumerate(section.get('chords', {}).get('unresolved', [])):
            result[f'{sid}:uncertain:{index}'] = (section, 'uncertain', row, False)
    return result


def overlay(section, event, pulses):
    """Replace only the accepted interval; retain chart fragments outside it."""
    lo, hi = event['repair_position']['start'], event['repair_position']['end']
    chart = section.get('chords', [])
    def position(row):
        if 'repair_position' in row:
            return row['repair_position'].get('start')
        if row.get('bar') is not None and row.get('beat') is not None:
            return row['bar'] - 1 + (row['beat'] - 1) / pulses
        return None
    starts = [position(row) for row in chart]
    output = []
    for row, start in zip(chart, starts):
        if start is None:
            output.append(row); continue
        end = (row.get('repair_position') or {}).get('end')
        if end is None:
            end = start + row['duration_beats'] / pulses if row.get('duration_beats') else min([p for p in starts if p is not None and p > start] + [section['bars']])
        if end <= lo or start >= hi:
            output.append(row); continue
        for a, b in ((start, min(end, lo)), (max(start, hi), end)):
            if b <= a: continue
            part = copy.deepcopy(row)
            part.update(bar=math.floor(a)+1, beat=1+(a % 1)*pulses, duration_beats=(b-a)*pulses, repair_position={'start':a,'end':b})
            if a != start: part['start_seconds'] = None
            output.append(part)
    output.append(copy.deepcopy(event))
    section['chords'] = sorted(output, key=lambda row: (position(row) is None, position(row) or 0))


def apply_selected(job, song):
    from .songs import beats
    choices = job.get('choices', {})
    applied = set(job.get('applied', []))
    selected = [key for key, choice in choices.items() if choice == 'accept' and key not in applied]
    if not selected: raise StudioError('Accept at least one change first.', 422)
    evidence = items(job)
    word_changes = []
    for key in selected:
        if key not in evidence or not evidence[key][3]:
            raise StudioError('Uncertain changes must remain for review.', 422)
        result, kind, row, _ = evidence[key]
        section = next(s for s in song['arrangement']['sections'] if s['id'] == result['section_id'])
        if kind == 'lyric':
            item = section['lyrics'][row['index']]
            if row.get('word_timings') != item.get('word_timings'):
                word_changes.append(item)
            item.update(repair_position=copy.deepcopy(row['repair_position']), start_seconds=row['start_seconds'], end_seconds=row.get('end_seconds'), timing_review={'status':'proposed','accepted':True,'reasons':[],'job_id':job['id']})
            set_word_timings(item, row.get('word_timings'), job['mapping'].get('audio_sha256'))
        else:
            overlay(section, row, beats(section.get('meter') or song['meter'], song.get('pulse','dotted')))
    fit_archived_words(song, word_changes)
    return selected

