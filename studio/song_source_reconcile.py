"""Complete sourced lyric import independently of model-generated row counts."""
import copy,re
from bisect import bisect_right
from .song_sources import normalized,same_artist
from .song_map import to_song


def candidate_for_audio(candidates,manifest):
    eligible=[c for c in candidates if same_artist(c['artist'],manifest['artist'])
        and normalized(c['title'])==normalized(manifest['title'])
        and abs(c['duration_seconds']-manifest['decoded_duration_seconds'])<=2
        and not re.search(r'\blive\b|demo|remix|howling|extended|long version',c['album'],re.I)]
    eligible.sort(key=lambda c:(normalized(c['album'])!=normalized(manifest['album']),
        abs(c['duration_seconds']-manifest['decoded_duration_seconds']),c['id']))
    if not eligible:raise ValueError('No retrieved lyric candidate matches the official audio duration; source text was not substituted.')
    return eligible[0]


def reconcile_map(song,manifest,candidate,metadata):
    if not metadata.get('album_recording_confirmed') or abs(metadata['duration_seconds']-manifest['decoded_duration_seconds'])>2:
        raise ValueError('Published album evidence did not resolve the recording-duration conflict.')
    source=copy.deepcopy(song['source_map'])
    source['song'].update(recording=metadata['recording'],duration_seconds=manifest['decoded_duration_seconds'],
        bpm=metadata.get('bpm'),key=metadata.get('key'),time_signature=metadata.get('meter'),first_downbeat_seconds=None)
    sections=source['sections']
    starts=[s.get('start_seconds') for s in sections]
    if not starts or any(type(t) not in (int,float) for t in starts) or starts[0]!=0 or any(b<=a for a,b in zip(starts,starts[1:])):
        raise ValueError('Source section starts are unavailable or unordered; lyric rows cannot be placed safely.')
    for s in sections:s['lyrics']=[]
    for n,row in enumerate(candidate['rows'],1):
        i=max(0,bisect_right(starts,row['start_seconds'])-1)
        sections[i]['lyrics'].append({'text':row['text'],'start_seconds':row['start_seconds'],'end_seconds':None,
            'start_bar':None,'start_beat':None,'line_number':n,'cue_bar':None})
    source['sources']=metadata['sources']+[{'description':'Complete retrieved lyric candidate; different catalogue timings require cloud phrase checks.', 'url':candidate['url']}]
    source['verification_notes']=metadata['issues']+[
        f'All {len(candidate["rows"])} lyric cues imported directly from {candidate["url"]}; the model does not recreate or count lyric rows.',
        'Lyric candidate album: '+candidate['album']+'. It supplies text and provisional times, not the selected audio recording. Cloud phrase matching is required.',
        'The initial form was incomplete. Section names and boundaries will use cloud segmentation and remain estimates.']
    result=to_song(source,allow_legacy_lyrics=False)
    result['id']=song['id']
    result['cloud_form_required']=True
    result['lyric_candidate_requires_audio_match']=True
    return result
