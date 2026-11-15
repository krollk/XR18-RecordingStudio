"""Audio/score comparison. All measurements are estimates, never score proof.

The fitting stage receives chord positions in beats, not saved recording times.
Heavy imports are deferred so the queue and shape tests stay lightweight.
"""
from pathlib import Path
import json
import re


def chord_intervals(symbol):
    match = re.fullmatch(r'([A-G])([#b]?)(m|maj|sus4|sus2)?(7)?', symbol)
    if not match:
        return None
    root, accidental, quality, seventh = match.groups()
    pitch = ({'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}[root]
             + {'': 0, '#': 1, 'b': -1}[accidental]) % 12
    intervals = {'m': [0, 3, 7], 'sus4': [0, 5, 7], 'sus2': [0, 2, 7]}.get(quality, [0, 4, 7])
    if seventh:
        intervals = intervals + [11 if quality == 'maj' else 10]
    return pitch, [(pitch+i) % 12 for i in intervals]


def score_events(song):
    events = []
    origin = 0
    for section in song['arrangement']['sections']:
        if (section.get('meter') or song.get('meter')) != '4/4' or not section.get('bars'):
            raise ValueError('Audio/score fitting currently requires known 4/4 sections.')
        chords = section.get('chords', [])
        for i, chord in enumerate(chords):
            if not chord.get('bar') or chord.get('beat') is None:
                continue
            parsed = chord_intervals(chord['chord'])
            if parsed is None:
                continue
            start = origin + (chord['bar']-1)*4 + chord['beat']-1
            next_start = (origin + (chords[i+1]['bar']-1)*4 + chords[i+1]['beat']-1
                          if i+1 < len(chords) and chords[i+1].get('bar') and chords[i+1].get('beat') is not None
                          else origin+section['bars']*4)
            end = min(next_start, start+chord['duration_beats']) if chord.get('duration_beats') else next_start
            events.append({'start': start, 'end': end, 'symbol': chord['chord'], 'root': parsed[0],
                           'pitches': parsed[1], 'section_id': section['id'], 'index': i})
        origin += section['bars']*4
    return events


def fit_music(song, features, duration):
    import numpy as np
    from scipy.optimize import differential_evolution
    from scipy.ndimage import median_filter
    events = score_events(song)
    if len(events) < 12:
        raise ValueError('Insufficient scored harmony for independent musical timing alignment.')
    samples = []
    templates = []
    roots = []
    for event in events:
        for beat in np.arange(event['start']+.25, event['end']-.15, .5):
            a = np.zeros(12)
            a[event['pitches']] = 1
            samples.append(beat)
            templates.append(a/np.linalg.norm(a))
            roots.append(event['root'])
    samples, templates, roots = np.array(samples), np.array(templates).T, np.array(roots)
    raw_beats = features['drums_beats']
    if len(raw_beats) < 12:
        raise ValueError('Too few measured percussion beats to fit musical timing.')
    beat_seconds = float(np.median(np.diff(raw_beats)))
    bounds = [(-1, 4), (beat_seconds*.92, beat_seconds*1.08)]
    fits = {}
    for name in ('other', 'mix', 'bass'):
        chroma = features[name+'_chroma']
        chroma = chroma/np.maximum(np.linalg.norm(chroma, axis=0), 1e-8)
        def similarity(times, selected):
            idx = np.clip(np.rint(times*22050/512).astype(int), 0, chroma.shape[1]-1)
            return (chroma[roots[selected], idx] if name == 'bass' else
                    np.sum(templates[:, selected]*chroma[:, idx], axis=0))
        all_samples = np.ones(len(samples), dtype=bool)
        fit = differential_evolution(lambda x: -np.mean(similarity(x[0]+samples*x[1], all_samples)),
                                     bounds, seed=7, tol=1e-6)
        section_fits = {}
        origin = 0
        for sec in song['arrangement']['sections']:
            hi = origin + sec['bars']*4
            selected = (samples >= origin) & (samples < hi)
            # A single repeated chord does not locate a section in the recording.
            if selected.sum() >= 16 and len(set(roots[selected])) >= 3:
                expected = fit.x[0]+origin*fit.x[1]
                local = differential_evolution(lambda x: -np.mean(similarity(x[0]+(samples[selected]-origin)*x[1], selected)),
                    [(max(0, expected-3), expected+3), (beat_seconds*.94, beat_seconds*1.06)], seed=7, tol=1e-5)
                section_fits[sec['id']] = {'start': float(local.x[0]), 'beat_seconds': float(local.x[1]),
                                         'similarity': float(-local.fun)}
            origin = hi
        fits[name] = {'origin': float(fit.x[0]), 'beat_seconds': float(fit.x[1]), 'sections': section_fits}
    sections = song['arrangement']['sections']
    starts = []
    estimates = []
    global_origin = float(np.median([f['origin'] for f in fits.values()]))
    global_beat = float(np.median([f['beat_seconds'] for f in fits.values()]))
    origin = 0
    for sec in sections:
        values = [f['sections'][sec['id']]['start'] for f in fits.values() if sec['id'] in f['sections']]
        start = max(0, float(np.median(values)) if values else global_origin+origin*global_beat)
        starts.append(start)
        estimates.append({'section_id': sec['id'], 'name': sec['name'], 'start_beat_index': origin,
                          'start_seconds': round(start, 3), 'fit_spread_seconds': round(max(values)-min(values), 3) if values else None,
                          'status': 'corroborated_estimate' if len(values)==3 and max(values)-min(values)<=.5 else 'estimated'})
        origin += sec['bars']*4
    # A same-root coda cannot anchor itself. Interpolate it between measured
    # neighbours by score beats, rather than extrapolating the global tempo.
    for i, estimate in enumerate(estimates):
        if i and estimate['fit_spread_seconds'] is None:
            left = next((k for k in range(i-1,-1,-1) if estimates[k]['fit_spread_seconds'] is not None), None)
            right = next((k for k in range(i+1,len(estimates)) if estimates[k]['fit_spread_seconds'] is not None), None)
            if left is not None and right is not None:
                fraction = ((estimate['start_beat_index']-estimates[left]['start_beat_index']) /
                            (estimates[right]['start_beat_index']-estimates[left]['start_beat_index']))
                starts[i] = starts[left]+fraction*(starts[right]-starts[left])
                estimate['start_seconds'] = round(starts[i],3)
    if any(b <= a for a, b in zip(starts, starts[1:])):
        raise ValueError('Musical section fits are not ordered; do not apply them: '+str(starts))
    for i, sec in enumerate(sections):
        end = starts[i+1] if i+1<len(sections) else duration
        count = sec['bars']
        # A fade's estimated bar count must not force a large fictitious tempo
        # change. Extend its grid to the decoded endpoint, explicitly estimated.
        if i == len(sections)-1 and re.search(r'fade|outro', sec['name'], re.I):
            count = max(max((c.get('bar') or 1 for c in sec.get('chords', [])), default=1),
                        round((end-starts[i]) / (4*global_beat)))
            estimates[i]['bar_count_basis'] = 'Estimated from measured tempo to decoded fade endpoint; final partial bar unresolved'
        estimates[i].update(end_seconds=round(end, 3), bar_count=count,
                            bpm=round(count*240/(end-starts[i]), 4))
    # Refine root-changing chords using before/after harmonic contrast in two stems.
    # Score ornaments/same-root changes remain estimates: a chromagram cannot prove them.
    chord_report = []
    by_section = {s['section_id']: s for s in estimates}
    for j, event in enumerate(events):
        sec = by_section[event['section_id']]
        expected = sec['start_seconds']+(event['start']-sec['start_beat_index'])*60/sec['bpm']
        measurements = {}
        if j and event['root'] != events[j-1]['root']:
            previous = events[j-1]
            for name in ('other', 'bass'):
                chroma = features[name+'_chroma']
                if name == 'bass':
                    signal = chroma[event['root']]-chroma[previous['root']]
                else:
                    new = np.mean(chroma[event['pitches']],axis=0)
                    old = np.mean(chroma[previous['pitches']],axis=0)
                    signal = new-old
                signal = median_filter(signal, size=5)
                candidates = np.arange(max(0, expected-.4), min(duration-.25, expected+.4), 512/22050)
                scores = []
                for time in candidates:
                    k = int(time*22050/512)
                    before = signal[max(0,k-12):k-2]
                    after = signal[k+2:k+12]
                    scores.append(float(np.mean(after)-np.mean(before)) if len(before) and len(after) else -1)
                if len(scores):
                    best = int(np.argmax(scores))
                    if 0 < best < len(scores)-1 and scores[best] > .1:
                        measurements[name] = round(float(candidates[best]), 3)
        accepted = len(measurements)==2 and abs(measurements['other']-measurements['bass'])<=.2
        chord_report.append({'section_id':event['section_id'], 'index':event['index'], 'symbol':event['symbol'],
            'score_beat_index':event['start'], 'grid_start_seconds':round(expected,3),
            'start_seconds':round(float(np.median(list(measurements.values()))),3) if accepted else round(expected,3),
            'status':'corroborated_change_estimate' if accepted else 'score_on_measured_grid', 'measurements':measurements})
    return {'status':'audio_compared', 'all_timings_verified':False,
        'scope':'Section fits and score chord onsets; chord voicings and first downbeat are not independently proven.',
        'estimated_origin_seconds':round(global_origin,3), 'estimated_bpm':round(60/global_beat,3),
        'sections':estimates, 'chords':chord_report, 'fits':fits,
        'saved_timestamps_used_for_inference':False}


def lyric_regions(song, music, duration):
    """Musical windows contain no LRC timestamps and preserve every row."""
    result = []
    first = 0
    for sec, measured in zip(song['arrangement']['sections'], music['sections']):
        rows = sec.get('lyrics', [])
        if rows:
            result.append({'first':first, 'last':first+len(rows)-1,
                           'start':max(0, measured['start_seconds']-2),
                           'end':min(duration, measured['end_seconds']+2)})
        first += len(rows)
    return result
