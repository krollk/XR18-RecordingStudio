"""Basic research completeness is separate from audio timing verification."""
import math
import re

RESEARCH_TIMEOUT_SECONDS = 900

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
    review=quality.get('agent_review')
    if not isinstance(review,dict) or review.get('acceptable_for_estimated_playback') is not True:
        missing.append('accepted agent review' if review else 'agent review')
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
