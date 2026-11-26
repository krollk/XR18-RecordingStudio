"""Basic research completeness is separate from audio timing verification."""
import math
import re

RESEARCH_TIMEOUT_SECONDS = 900


def readiness(song, quality):
    missing = completion_issues(song, quality)
    review = quality.get('agent_review') or {}
    concerns = list(missing)
    if (quality.get('independent_bar_check') or {}).get('status') != 'model_agreement':
        concerns.append('Independent bar agreement pending')
    if review.get('acceptable_for_estimated_playback') is not True:
        concerns.append('Evidence review pending or flagged')
    if review.get('issues'):
        concerns.append('Evidence reviewer identified issues')
    aligned = quality.get('lyrics') or []
    if len(aligned) < assessment(song)['text_rows'] or not aligned or any(
            row.get('status') != 'audio_estimate' for row in aligned) or song.get('unplaced_lyrics'):
        concerns.append('Vocal coverage needs review')
    harmonic = quality.get('chord_analysis') or {}
    if harmonic.get('quality_unresolved_intervals'):
        concerns.append('Chord qualities need listening review')
    tonal = harmonic.get('tonality') or {}
    if tonal.get('status') != 'estimated':
        concerns.append('Acoustic key unresolved')
    elif song.get('key') and str(song['key']).casefold() != str(tonal.get('key')).casefold():
        concerns.append('Compare sourced and acoustic key labels')
    return {'playback':'validated' if quality.get('playback_valid') else 'pending',
            'evidence':'needs_review' if concerns else 'corroborated_estimate',
            'independently_verified':quality.get('all_timings_verified') is True,
            'open_checks':concerns}

def completion_issues(song, quality):
    missing=list(assessment(song)['missing'])
    if not quality.get('playback_valid'):
        missing.append('cloud playback validation')
    if quality.get('lyric_candidate_accepted') is False:
        missing.append('sufficient lyric/audio agreement')
    if quality.get('section_boundaries_need_review'):
        missing.append('confirmation of section boundaries')
    if quality.get('chord_gaps_need_review'):
        missing.append('confirmation of uncertain chord passages')
    return missing


def assessment(song):
    sections=(song.get('arrangement') or {}).get('sections',[])
    unplaced=song.get('unplaced_lyrics',[])
    rows=[r for s in sections for r in s.get('lyrics',[])]+unplaced
    chords=[r for s in sections for r in s.get('chords',[])]
    unsegmented=not sections or (len(sections)==1 and bool(re.search(
        r'complete|unsegmented|unverified|whole|unknown',sections[0].get('name',''),re.I)))
    missing=[]
    bpm=song.get('bpm')
    if type(bpm) not in (int,float) or not math.isfinite(bpm) or not 30<=bpm<=300:missing.append('BPM')
    if not song.get('key'):missing.append('musical key')
    if not (song.get('meter') or song.get('time_signature')):missing.append('time signature')
    if unsegmented:missing.append('song structure')
    if sections and any(type(s.get('bars')) is not int or s['bars']<=0 for s in sections):
        missing.append('section bar counts')
    if not any(r.get('text') for r in rows):missing.append('lyrics')
    if not chords:missing.append('chord progression')
    return {'status':'incomplete' if missing else 'source_based','missing':missing,
        'issues':['Missing '+', '.join(missing)+'.'] if missing else [],
        'lyric_rows':len(rows),'text_rows':sum(bool(r.get('text')) for r in rows),
        'unplaced_lyric_rows':len(unplaced),
        'timed_lyric_rows':sum(type(r.get('start_seconds')) in (int,float) for r in rows),
        'sections':0 if unsegmented else len(sections),'chord_events':len(chords),
        'total_bars':sum(s['bars'] for s in sections) if sections and all(type(s.get('bars')) is int and s['bars']>0 for s in sections) else None,
        'timed_chord_events':sum(type(c.get('bar')) is int and type(c.get('beat')) in (int,float) for c in chords),
        'bpm':bpm,'key':song.get('key'),'audio_verified':False}


def detection_summary(song, quality):
    sections=(song.get('arrangement') or {}).get('sections',[])
    with_bars=sum(type(section.get('bars')) is int and section['bars']>0 for section in sections)
    grid=quality.get('grid') or {}
    lyric_report=quality.get('lyrics') or []
    onsets=sum(row.get('status')=='audio_estimate' for row in lyric_report)
    total_lyrics=max(len(lyric_report),assessment(song)['lyric_rows'])
    harmony=quality.get('chord_analysis') or {}
    chords=harmony.get('time_domain_events',0)
    chart=quality.get('published_chart') or {}
    chart_rows=sum(len(row.get('chords',[])) for row in chart.get('sections',[]))
    placed_chords=assessment(song)['timed_chord_events']
    gaps=harmony.get('unresolved_intervals',[])
    gap_seconds=sum(gap['end_seconds']-gap['start_seconds'] for gap in gaps)
    check=(quality.get('independent_bar_check') or {}).get('status')
    review=quality.get('agent_review') or {}
    details = {
        'model_agreement':'Beat counts and downbeat phase agree where compared.',
        'beat_count_only':'Beat counts agree. Downbeat phase could not be compared.',
        'disputed':'Models disagree on some beat counts or downbeats.',
    }
    def routine(label, status, detail):
        return {'label':label,'status':status,'detail':detail}
    bars_detail = f'{with_bars} of {len(sections)} sections have counts.' if sections else 'Section counts unavailable.'
    if grid:
        bars_detail += (f' {grid.get("measured_bar_intervals",0)} model intervals and '
                        f'{grid.get("estimated_head_bars",0)+grid.get("estimated_tail_bars",0)} estimated opening or ending bars.')
    if quality.get('section_boundaries_need_review'):
        bars_detail += ' Section boundaries need review.'
    standalone=quality.get('standalone_grid') or {}
    if standalone and not standalone.get('section_mapping_available'):
        bars_detail += ' Audio grid retained; section mapping unavailable.'
    if chords:
        chord_detail=f'{chords} audio intervals. {gap_seconds:.1f} seconds need review.' if gaps else f'{chords} audio intervals.'
    else:
        chord_detail='Audio harmony unavailable.'
    chord_detail += f' {placed_chords} changes placed on bars.'
    if harmony.get('quality_unresolved_intervals'):
        chord_detail += f" {harmony['quality_unresolved_intervals']} intervals have unresolved chord quality."
    if chart_rows:
        chord_detail += f' {chart_rows} published chord candidates (require recording review).'
    tonal = harmony.get('tonality') or {}
    key_detail = f"Sourced key: {song['key']}." if song.get('key') else 'No sourced key.'
    if tonal:
        key_detail += (' Acoustic estimate: '+tonal['key']+'.' if tonal.get('key')
                       else ' Acoustic evidence: '+tonal['status']+'.')
    grade = readiness(song, quality)
    return {
        'readiness':routine('Readiness', 'partial' if grade['open_checks'] else 'available',
                            f"Playback {grade['playback']}. Musical evidence: {grade['evidence'].replace('_',' ')}."
                            + (' '+', '.join(grade['open_checks'])+'.' if grade['open_checks'] else '')),
        'bars':routine('Section bars','available' if sections and with_bars==len(sections) else 'partial' if with_bars or standalone else 'unavailable',bars_detail),
        'beat_check':routine('Beat cross-check','available' if check=='model_agreement' else 'partial' if check in details else 'unavailable',details.get(check,'Beat cross-check unavailable.')),
        'key':routine('Musical key','partial' if song.get('key') or tonal else 'unavailable',key_detail),
        'chords':routine('Harmony','partial' if gaps or chart_rows or chords and not placed_chords else 'available' if chords else 'unavailable',chord_detail),
        'lyrics':routine('Lyric timing','available' if total_lyrics and onsets==total_lyrics else 'partial' if total_lyrics else 'unavailable',
                         f'{onsets} of {total_lyrics} lines have audio onset estimates.' if total_lyrics else 'Lyric timing unavailable.'),
        'review':routine('Evidence review','available' if review else 'unavailable',
                         ('Model review completed.' if review else 'Model review pending.') +
                         (' Independent verification recorded.' if quality.get('all_timings_verified') else ' Independent verification pending.')),
    }
