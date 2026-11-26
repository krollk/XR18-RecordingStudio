"""Reconcile cloud segments with the application's section and pickup rules."""
import copy,math
from bisect import bisect_right
from studio.song_playability import finite,form_from_cloud,grid_from,recording_clock

def form(song,structure,lyrics,manifest):
    clean=copy.deepcopy(structure);segments=[]
    for segment in clean['segments']:
        label=str(segment.get('label','section')).lower()
        # The detector's terminal marker is an instant, not a one-bar section.
        if label in ('end','silence'):continue
        if label=='start':label='intro'
        if label=='inst':label='instrumental'
        current={**segment,'label':label}
        if segments and segments[-1]['label']==label:
            segments[-1]['end']=current.get('end')
        else:segments.append(current)
    clean['segments']=segments
    plan=form_from_cloud(song,clean,lyrics,manifest)
    sections=song['arrangement']['sections'];grid,_=grid_from(structure,manifest['decoded_duration_seconds'],song['meter'])
    starts=[e['start_index'] for e in plan['sections']]
    seconds=[grid[i] for i in starts]
    rows=[r for s in sections for r in s['lyrics']]
    for s in sections:s['lyrics']=[]
    for row in rows:
        t=row['start_seconds'];index=max(0,bisect_right(seconds,t)-1)
        if index+1<len(sections):
            following=index+1;bar=starts[following]
            tolerance=min(1,(grid[bar+1]-grid[bar])/2)
            if 0<seconds[following]-t<=tolerance and sections[following]['name'].lower().split()[0] not in ('intro','instrumental','solo'):
                index=following;row['pickup_seconds']=round(seconds[index]-t,4)
        sections[index]['lyrics'].append(row)
    plan['limitations'].append('Vocal pickups within half a bar (maximum one second) belong to the following vocal section. A sustained ending may continue across an instrumental boundary; the lyric clock supports this.')
    return plan

def clock_coordinates(song):
    """Map audio seconds to the clock actually used in playback, not a different grid."""
    sections=song['arrangement']['sections']
    clock = recording_clock((song.get('audio_quality') or {}).get('beat_anchors'), sections)

    def beat_at(seconds):
        index = min(len(clock)-2, bisect_right(clock,seconds)-1)
        return index + (seconds-clock[index])/(clock[index+1]-clock[index])

    def local_position(section, seconds):
        start, end = section['start_seconds'], section['end_seconds']
        if not finite(seconds) or not start <= seconds < end:
            return None
        # Calculate from this section's origin. Subtracting absolute bar
        # coordinates at a shared boundary can round the first chord to bar 0.
        bars = section['bars']
        if clock:
            return min(beat_at(seconds)/4-(section['start_bar']-1), math.nextafter(bars,-math.inf))
        return min((seconds-start)*bars/(end-start), math.nextafter(bars, -math.inf))

    def lyric_position(seconds):
        for section in sections:
            local = local_position(section, seconds)
            if local is not None:
                return section['start_bar']+math.floor(local), 1+4*(local%1)
        return None

    for s in sections:
        for row in s['lyrics']:
            position = lyric_position(row.get('start_seconds'))
            if position is not None:
                row.update(start_bar=position[0], start_beat=position[1])
        for i,event in enumerate(s['chords']):
            local = local_position(s, event['start_seconds'])
            if local is not None:
                event.update(bar=math.floor(local)+1,beat=1+4*(local%1))
                next_start=s['chords'][i+1]['start_seconds'] if i+1<len(s['chords']) else s['end_seconds']
                end=min(next_start,event.get('end_seconds',next_start))
                if clock:
                    event['duration_beats'] = max(0,beat_at(end)-beat_at(event['start_seconds']))
                else:
                    event['duration_beats']=max(0,(end-event['start_seconds'])*s['bars']*4/(s['end_seconds']-s['start_seconds']))
    return song
