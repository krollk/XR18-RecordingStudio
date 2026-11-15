"""Conservative agreement checks; never claim calibrated timing accuracy."""
import difflib
import json
import math
from pathlib import Path
import re
import statistics

BASE = Path('/var/lib/xr18-studio/song-cloud-jobs/e4f174a5-32d1-41ad-b376-a8e353b4db1e')
FOLDER = BASE/'replicate'


def norm(word):
    return re.sub('[^a-z]', '', word.lower())


def output(name):
    value = json.loads((FOLDER/(name+'.json')).read_text())
    if value['status'] != 'succeeded': raise ValueError(name+' did not succeed')
    return value['output']


def wordmap(expected, words):
    mapping = {}
    for block in difflib.SequenceMatcher(None, list(map(norm, expected)),
            [norm(w.get('word', '')) for w in words], autojunk=False).get_matching_blocks():
        for i in range(block.size): mapping[block.a+i] = words[block.b+i]
    return mapping


def valid(word, duration=40):
    begin, end = word.get('start'), word.get('end')
    return (all(type(v) in (int, float) and math.isfinite(v) for v in (begin, end))
            and 0 <= begin < end <= duration+.01)


def lyrics(info, stable, whisperx):
    duration = info.get('duration_seconds', 40)
    is_valid = lambda word: valid(word, duration)
    for words in (stable, whisperx):
        timed = [w for w in words if is_valid(w)]
        if any(b['start'] < a['start'] for a,b in zip(timed,timed[1:])):
            raise ValueError('Word timestamps are out of order')
    wanted = info['transcript'].split()
    a = wordmap(wanted, stable)
    b = wordmap(wanted, whisperx)
    rows = []
    for identity in info['complete_line_ids']:
        positions = [i for i, owner in enumerate(info['word_line_ids']) if owner == identity]
        first = positions[0]
        stable_word, independent = a.get(first, {}), b.get(first, {})
        begin = stable_word.get('start')
        if is_valid(stable_word) and (begin < 1 or begin > duration-1):
            rows.append({'line_id': identity, 'excluded': 'crop edge'}); continue
        delta = abs(begin-independent['start']) if is_valid(stable_word) and is_valid(independent) else None
        covered = all(i in a and is_valid(a[i]) for i in positions)
        rows.append({'line_id': identity, 'stable_start': begin,
            'independent_start': independent.get('start'), 'delta_seconds': delta,
            'forced_word_coverage_complete': covered,
            'agrees': covered and delta is not None and delta <= .5})
    checked = [r for r in rows if not r.get('excluded')]
    probabilities = [w['probability'] for w in stable if type(w.get('probability')) in (int, float)]
    median_probability = statistics.median(probabilities) if probabilities else None
    deltas = [r['delta_seconds'] for r in checked if r['delta_seconds'] is not None]
    return {'lines': rows, 'checked': len(checked), 'agree_within_500ms': sum(r['agrees'] for r in checked),
        'median_difference_seconds': statistics.median(deltas) if deltas else None,
        'maximum_difference_seconds': max(deltas) if deltas else None,
        'matched_source_words': len(a), 'expected_source_words': len(wanted),
        'median_model_probability': median_probability,
        'passed': len(checked) >= 6 and all(r['agrees'] for r in checked)
            and len(a) == len(wanted) and median_probability is not None and median_probability >= .5}


def chord_rows(value, offset):
    rows = value.get('chord_segments')
    if not isinstance(rows, list) or not rows: raise ValueError('Missing chord segments')
    result = []
    previous = -1
    for row in rows:
        a, b = row['start_time'], row['end_time']
        if not all(type(v) in (float,int) and math.isfinite(v) for v in (a,b)) or not 0 <= a < b <= 40.2 or a < previous:
            raise ValueError('Invalid chord timestamps')
        result.append({'start': a+offset, 'end': b+offset, 'chord': row['chord']})
        previous = a
    return result


def chords(first, shifted):
    a, b = chord_rows(first,30), chord_rows(shifted,35)
    def at(rows, t):
        return next((r['chord'] for r in rows if r['start'] <= t < r['end']), None)
    samples = [36+i*.025 for i in range(1320)] # Shared interior: 36 to 69 seconds.
    agreement = sum(at(a,t) == at(b,t) and at(a,t) is not None for t in samples)/len(samples)
    changes = []
    for index, row in enumerate(a[1:], 1):
        if not 36 <= row['start'] < 69: continue
        candidates = [other for j,other in enumerate(b[1:],1) if other['chord'] == row['chord']
            and b[j-1]['chord'] == a[index-1]['chord']]
        delta = min((abs(other['start']-row['start']) for other in candidates),default=None)
        changes.append({'start': row['start'], 'chord': row['chord'], 'delta_seconds': delta,
                        'agrees': delta is not None and delta <= .35})
    unknown = (None, 'N', 'X', 'no_chord')
    known = sum(at(a,t) not in unknown for t in samples)/len(samples)
    return {'label_agreement_fraction': agreement, 'known_chord_fraction': known,
        'changes': changes, 'checked': len(changes),
        'agree_within_350ms': sum(r['agrees'] for r in changes),
        'passed': len(changes) >= 3 and all(r['agrees'] for r in changes)
            and agreement >= .95 and known >= .9}


def main():
    info = json.loads((FOLDER/'short-input.json').read_text())
    stable = output('specialist-short-crosscheck')['wordstamps']
    segments = output('specialist-short-whisperx')['segments']
    independent = [word for segment in segments for word in segment.get('words', [])]
    report = {'calibrated_accuracy': False, 'all_timings_verified': False,
        'source_sha256': info['source_sha256'], 'offset_seconds': 30, 'duration_seconds': 40,
        'lyrics': lyrics(info, stable, independent),
        'chords': chords(output('specialist-short-chords-30'),output('specialist-short-chords-35')),
        'limitations': ['Cross-model agreement is not ground-truth accuracy.',
            'Chord checks use one model on shifted crops, so systematic harmonic errors remain possible.',
            'Model probabilities are not calibrated for sung lyrics.']}
    report['short_gate_passed'] = report['lyrics']['passed'] and report['chords']['passed']
    (FOLDER/'short-quality.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == '__main__': main()
