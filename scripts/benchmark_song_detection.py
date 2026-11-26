"""Compare pinned, annotated research evidence offline. No provider calls."""
import argparse
import json
import math
import re
import statistics
from pathlib import Path


def timing(observed, expected, tolerance):
    observed = sorted(observed)
    expected = sorted(expected)
    i = j = 0
    errors = []
    while i < len(observed) and j < len(expected):
        delta = observed[i]-expected[j]
        if abs(delta) <= tolerance:
            errors.append(abs(delta))
            i += 1
            j += 1
        elif delta < 0:
            i += 1
        else:
            j += 1
    return {'matched':len(errors),'expected':len(expected),'observed':len(observed),
            'missing':len(expected)-len(errors),'extra':len(observed)-len(errors),
            'median_error_seconds':statistics.median(errors) if errors else None}


def harmony_label(label):
    # Harte labels and the worker can spell the same root or triad differently.
    match = re.fullmatch(r'([A-G])([#b]*)(?::([^/]+)|(5))?(/.+)?', label)
    if not match:
        return label
    letter, accidental, quality, fifth, bass = match.groups()
    naturals = {'C':0, 'D':2, 'E':4, 'F':5, 'G':7, 'A':9, 'B':11}
    root = (naturals[letter] + accidental.count('#') - accidental.count('b')) % 12
    return root, quality or fifth or 'maj', bass


def compare(expected, observed):
    fingerprint=expected['audio_sha256']
    if not re.fullmatch(r'[0-9a-f]{64}',fingerprint) or fingerprint != observed.get('audio_sha256'):
        raise ValueError('Annotation and output must use the same exact recording fingerprint.')
    gold_sections={row['id']:row for row in expected.get('sections',[])}
    sections={row['id']:row for row in observed.get('sections',[])}
    comparable=gold_sections.keys() & sections.keys()
    bars={key:{'expected':gold_sections[key].get('bars'),'observed':sections.get(key,{}).get('bars')}
          for key in gold_sections}
    boundaries={key:abs(sections[key]['start']-gold_sections[key]['start']) for key in sorted(comparable)
                if sections[key].get('start') is not None and gold_sections[key].get('start') is not None}
    gold_harmony=checked_intervals(expected.get('harmony',[]))
    harmony=checked_intervals(observed.get('harmony',[]))
    known=[row for row in harmony if row.get('label') not in (None,'','X')]
    gold_harmony = [row for row in gold_harmony if row.get('label') not in (None,'','X')]
    span=sum(row['end']-row['start'] for row in gold_harmony)
    overlap=agreement=0
    left = right = 0
    while left < len(gold_harmony) and right < len(known):
        gold, row = gold_harmony[left], known[right]
        seconds = min(gold['end'],row['end']) - max(gold['start'],row['start'])
        if seconds > 0:
            overlap += seconds
            if harmony_label(row['label']) == harmony_label(gold['label']):
                agreement += seconds
        if gold['end'] <= row['end']:
            left += 1
        if row['end'] <= gold['end']:
            right += 1
    def lyric(field, tolerance):
        pairs={row['id']:row[field] for row in observed.get('lyrics',[]) if row.get(field) is not None}
        truth={row['id']:row[field] for row in expected.get('lyrics',[]) if row.get(field) is not None}
        errors=[abs(pairs[key]-truth[key]) for key in pairs.keys() & truth.keys()]
        return {'expected':len(truth),'observed':len(pairs),'matched_within_tolerance':sum(x<=tolerance for x in errors),
                'median_error_seconds':statistics.median(errors) if errors else None}

    return {'audio_sha256':fingerprint,'section_bars':bars,'extra_sections':sorted(sections.keys()-gold_sections.keys()),
            'harmony_coverage':overlap/span if span else None,
            'exact_label_fraction_of_annotated_time':agreement/span if span else None,
            'section_start_error_seconds':boundaries,'downbeats':timing(observed.get('downbeats',[]),expected.get('downbeats',[]),.07),
            'harmony':{'annotated_seconds':span,'covered_seconds':overlap,'exact_label_seconds':agreement},
            'key':{'expected':expected.get('key'),'observed':observed.get('key')},
            'lyric_onsets':lyric('start',.35),'lyric_endings':lyric('end',.7),'usage':observed.get('usage')}


def checked_intervals(rows):
    rows=sorted(rows,key=lambda row:row['start'])
    previous_end=0
    for row in rows:
        start,end=row['start'],row['end']
        if not math.isfinite(start) or not math.isfinite(end) or not previous_end <= start < end:
            raise ValueError('Harmony intervals must be finite and non-overlapping.')
        previous_end=end
    return rows


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('annotations',type=Path)
    parser.add_argument('results',type=Path)
    args=parser.parse_args()
    print(json.dumps(compare(json.loads(args.annotations.read_text(encoding='utf8')),
                             json.loads(args.results.read_text(encoding='utf8'))),indent=2,allow_nan=False))
