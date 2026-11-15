"""Previously researched album references, never prerecorded timing answers.

An entry resolves identity/score evidence only. Every job retrieves and measures
the recording again (or reuses a fingerprint-matched measurement cache).
"""
import copy
import re

def norm(value):
    return re.sub(r'[^\w]+', '', value.casefold())

SYMPATHY = {
    'url': 'https://www.youtube.com/watch?v=uWepTCBBnLo',
    'track': 'Sympathy For The Devil (50th Anniversary Edition)',
    'album': 'Beggars Banquet', 'channel_id': 'UCNYhhkQqeFLUc-YEDcLpSYQ',
    'evidence': ['https://www.abkco.com/store/beggars-banquet/',
                 'https://images.alfred.com/downloads/rs-monthly/sympathy-for-the-devil.pdf'],
}

MOTORCYCLE = {
    'url':'https://www.youtube.com/watch?v=JCgBAj97d2Q',
    'track':'Motorcycle Emptiness (Remastered)','artist':'Manic Street Preachers',
    'album':'Generation Terrorists','channel_id':'UCEZZSrWEalYfps7ald2v18w',
    'evidence':['https://drumscore.com/sheet-music/browse-by-artist/score/6432-the-manic-street-preachers-motorcycle-emptiness-drum-sheet-music-tab']}

def reference_for(title, artist, recording='', audio_reference_url=''):
    if audio_reference_url:return None
    if (norm(title)==norm('Motorcycle Emptiness') and norm(artist)==norm('Manic Street Preachers') and
        norm(recording) in ('',norm('Original album release'),norm('Official digital album recording'))):
        return copy.deepcopy(MOTORCYCLE)
    if (norm(title) == norm('Sympathy for the Devil') and norm(artist) == norm('The Rolling Stones')
            and norm(recording) in ('', norm('Original album release'), norm('Official digital album recording'),
                 norm('Original studio recording, Beggars Banquet (1968); original album release, catalogue duration 6:18'),
                 norm('Official digital Beggars Banquet album recording — 50th Anniversary Edition'))):
        return copy.deepcopy(SYMPATHY)
    return None


def score_for_analysis(song, reference):
    """Apply the documented D.S./To Coda reading to this exact existing chart.

    This is published-score evidence, not an audio measurement. The original
    song stays untouched. It is deliberately guarded against a different chart.
    """
    song = copy.deepcopy(song)
    notes = []
    if (reference.get('url') == SYMPATHY['url'] and any(
            source.get('url') == SYMPATHY['evidence'][1] for source in song.get('sources', []))):
        sections = song['arrangement']['sections']
        for index, section in enumerate(sections[:-1]):
            if (section['name'] == 'Final chorus' and section['bars'] == 8
                    and sections[index+1]['name'] == 'Coda transition'
                    and section.get('chords') and max(c.get('bar') or 0 for c in section['chords']) == 7):
                section['bars'] = 7
                notes.append('Published Alfred D.S./To Coda reading: final chorus has seven bars before the coda. '
                             'This score correction is not itself audio verification.')
    song['analysis_score_notes'] = notes
    return song
