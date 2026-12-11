"""Place research chord candidates on continuous beats of the reference recording."""
import math
import re


UNCERTAIN_CHORD = 'Harmonic measurements disagree or lack a clear chord; review this audio passage.'


def section_segments(points, origin, bars, gaps=()):
    segments = []
    for (a, x, pulse), (b, y, _) in zip(points, points[1:]):
        if (y >= origin-1 and x <= origin+bars and b > a and 0 < y-x <= pulse+1e-8
                and not any(g['start'] < b and g['end'] > a for g in gaps)):
            segments.append({'start': a, 'end': b, 'from': x-origin, 'to': y-origin})
    return segments


def at_time(seconds, segments, ending=False):
    if type(seconds) not in (int, float) or not math.isfinite(seconds):
        return None
    for s in segments:
        if s['start'] <= seconds < s['end'] or (ending and seconds == s['end']):
            return s['from']+(seconds-s['start'])/(s['end']-s['start'])*(s['to']-s['from'])
    return None


def at_position(position, segments):
    if type(position) not in (int, float) or not math.isfinite(position):
        return None
    for s in segments:
        if s['from']-1e-9 <= position <= s['to']+1e-9:
            return s['start']+(position-s['from'])/(s['to']-s['from'])*(s['end']-s['start'])
    return None


def interval(start, end, segments):
    """Both endpoints and every intervening beat must be mapped."""
    a, b = at_time(start, segments), at_time(end, segments, ending=True)
    if a is None or b is None or end <= start:
        return None
    cursor = start
    for s in segments:
        if s['end'] <= cursor: continue
        if s['start'] > cursor+1e-7: break
        cursor = s['end']
        if cursor >= end-1e-7: return a, b
    return None


def mapped_chord_span(start, end, segments, bars):
    span = interval(start, end, segments)
    return span if span and 0 <= span[0] < span[1] <= bars+1e-8 else None


def chord_symbol(label):
    if label in ('N','X','no_chord'):return None
    if re.fullmatch(r'[A-G][#b]?5',label):return label
    match=re.fullmatch(r'([A-G](?:#|b)?):(maj|min|dim|aug|sus2|sus4|7|maj7|min7)(?:/(b?\d+))?',label)
    if not match:raise ValueError('Unsupported measured chord label: '+str(label))
    root,kind,inversion=match.groups()
    symbol=root+{'maj':'','min':'m','dim':'dim','aug':'aug','sus2':'sus2','sus4':'sus4',
                 '7':'7','maj7':'maj7','min7':'m7'}[kind]
    if inversion:
        semitones={'1':0,'b2':1,'2':2,'b3':3,'3':4,'4':5,'b5':6,'5':7,'b6':8,'6':9,'b7':10,'7':11}
        pcs={'C':0,'C#':1,'Db':1,'D':2,'D#':3,'Eb':3,'E':4,'F':5,'F#':6,'Gb':6,'G':7,'G#':8,'Ab':8,'A':9,'A#':10,'Bb':10,'B':11}
        if inversion not in semitones:raise ValueError('Unsupported chord inversion.')
        notes=['C','Db','D','Eb','E','F','Gb','G','Ab','A','Bb','B'] if 'b' in root else ['C','C#','D','D#','E','F','F#','G','G#','A','A#','B']
        symbol+='/'+notes[(pcs[root]+semitones[inversion])%12]
    return symbol


def measured_chord(event, start, end, segments, bars, pulses, source_url=None):
    try:
        symbol = chord_symbol(event['chord'])
    except ValueError:
        if event.get('supported') is False:
            return None
        raise
    span = mapped_chord_span(start, end, segments, bars)
    if symbol is None or span is None:
        return None
    left, right = span
    row = {'chord':symbol, 'bar':math.floor(left)+1, 'beat':1+(left%1)*pulses,
           'start_seconds':start, 'end_seconds':end, 'duration_beats':(right-left)*pulses,
           'repair_position':{'start':left, 'end':right}, 'timing_basis':'estimated', 'source_url':source_url}
    if event.get('supported') is False:
        row['timing_review'] = {'status':'unresolved', 'reasons':[UNCERTAIN_CHORD]}
    return row
