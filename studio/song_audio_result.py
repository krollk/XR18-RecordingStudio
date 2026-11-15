"""Convert measured audio evidence into a separately validated rehearsal draft."""
import copy
import math
import statistics

from .song_agent import validate_result


def build_result(baseline, analysed, music, lyrics, manifest, *, execution_location='raspberry_pi_cpu', api_usage=None):
    if execution_location not in ('raspberry_pi_cpu','openai_cloud'):
        raise ValueError('Unknown audio analysis execution location')
    cloud = execution_location == 'openai_cloud'
    sections = analysed['arrangement']['sections']
    expected_rows = sum(len(s['lyrics']) for s in baseline['source_map']['sections'])
    if (len(sections) != len(baseline['source_map']['sections']) or len(music['sections']) != len(sections)
            or len(lyrics['lines']) != expected_rows):
        raise ValueError('Audio evidence does not cover the complete song')
    if [s['id'] for s in sections] != [s['section_id'] for s in music['sections']]:
        raise ValueError('Measured sections differ from the supplied arrangement')
    expected_numbers=[r['line_number'] for s in baseline['source_map']['sections'] for r in s['lyrics']]
    if [r.get('line_number') for r in lyrics['lines']] != expected_numbers:
        raise ValueError('Measured lyric row identities differ from the supplied song')
    source = copy.deepcopy(baseline['source_map'])
    source['song'].update(duration_seconds=manifest['decoded_duration_seconds'],
                          bpm=music['estimated_bpm'], first_downbeat_seconds=None,
                          recording='Official digital Beggars Banquet album recording — 50th Anniversary Edition')
    source['timing_changes'] = []
    source['verification_notes'] = list(analysed.get('analysis_score_notes', []))
    source['verification_notes'] += [
        ('Measured in the OpenAI cloud against the official digital reference automatically retrieved by the Pi. '
         'Saved lyric timestamps were withheld from inference. API usage is recorded separately.' if cloud else
         'Measured on the Raspberry Pi against the automatically retrieved official digital reference. '
         'Saved lyric timestamps were withheld from inference. No paid API calls.'),
        'Timing statuses are heuristic evidence, not calibrated confidence. '
        'Word endings, chord voicings, first downbeat and final partial fade bar are not verified.',
        'Separation uses checkpointed 30-second cores with four seconds of context on each side. '
        'Chunk boundary effects are not independently calibrated.',
    ]
    source['sources'].append({'description':'Automatically retrieved official digital album audio', 'url':manifest['url']})
    quality = {'status':'partial', 'audio_sha256':manifest['audio_sha256'],
               'all_timings_verified':False, 'paid_api_calls':None if cloud else 0,
               'execution_location':execution_location,
               'methods':['HTDemucs vocal/bass/drums/other separation '+('in OpenAI cloud' if cloud else 'on Pi CPU'),
                          'Medium English unprompted transcription; medium vocals, medium mix and small vocals alignment',
                          'Percussion tempo, three-view harmonic fitting and two-stem root-change contrast'],
               'acceptance_thresholds':{**lyrics['thresholds'], 'chord_maximum_view_spread_seconds':.2},
               'validation_results':{'saved_timestamps_used_for_inference':False, 'decoded_audio_hash_checked':True},
               'lyric_measurements':[], 'chord_measurements':[], 'unresolved':[]}
    if cloud: quality['api_usage'] = copy.deepcopy(api_usage or [])
    cursor, line_index, chord_index = 1, 0, 0
    musical = {(c['section_id'],c['index']):c for c in music['chords']}
    for section, original, measured in zip(source['sections'], analysed['arrangement']['sections'], music['sections']):
        count = measured['bar_count']
        start, end = measured['start_seconds'], measured['end_seconds']
        section.update(start_seconds=start, end_seconds=end, start_bar=cursor,
                       end_bar=cursor+count-1, bar_count=count)
        source['timing_changes'].append({'start_seconds':start, 'start_bar':cursor,
            'bpm':measured['bpm'], 'time_signature':None,
            'description':'Measured section fit; constant tempo within section is an approximation'})
        if measured.get('bar_count_basis'):
            quality['unresolved'].append(section['name']+': '+measured['bar_count_basis'])
        previous = -1
        for row in section['lyrics']:
            report = copy.deepcopy(lyrics['lines'][line_index])
            onset = report['measured_start_estimate']
            values = [v for v in report['pass_onsets'].values() if type(v) in (int,float) and math.isfinite(v)]
            if onset is not None and (type(onset) not in (int,float) or not math.isfinite(onset)):
                raise ValueError('Invalid measured lyric onset')
            supported = (onset is not None and len(values)>=2 and max(values)-min(values)<=1.0
                         and abs(onset-statistics.median(values))<=.001
                         and max(0, start-(end-start)/count)<=onset<end and onset>previous)
            anchor = report.get('transcribed_first_word')
            corroborated = (supported and len(values)>=3 and max(values)-min(values)<=.35
                            and type(anchor) in (int,float) and math.isfinite(anchor) and abs(anchor-onset)<=.5
                            and type(report.get('transcription_text_match')) in (int,float)
                            and report['transcription_text_match']>=.6 and report['status']=='corroborated_estimate')
            status = 'corroborated' if corroborated else 'needs_review'
            old_onset = row.get('start_seconds')
            report.update(saved_start_seconds=old_onset, delta_seconds=round(onset-old_onset,3)
                          if onset is not None and old_onset is not None else None)
            row.update(start_seconds=onset if supported else None, end_seconds=None,
                       start_bar=None, start_beat=None, cue_bar=None)
            if supported:
                # Use timestamps in playback: stale score coordinates must not override them.
                row['cue_bar'] = max(1, cursor+math.floor((onset-start)/(end-start)*count))
                previous = onset
            quality['lyric_measurements'].append({'index':line_index, 'status':status,
                'evidence':{**report, 'applied_to_draft':supported}})
            if status!='corroborated': quality['unresolved'].append(f"Lyric line {line_index+1}: alignment needs review")
            line_index += 1
        previous = -1
        for index, chord in enumerate(section['chords']):
            report = musical.get((original['id'],index))
            onset = report['start_seconds'] if report else None
            supported = onset is not None and start<=onset<end and onset>=previous
            views = report.get('measurements',{}) if report else {}
            values = [views.get(name) for name in ('bass','other')]
            corroborated = (supported and report['status']=='corroborated_change_estimate'
                            and all(type(v) in (int,float) and math.isfinite(v) for v in values)
                            and abs(values[0]-values[1])<=.2 and abs(onset-statistics.median(values))<=.001)
            chord.update(start_seconds=onset if supported else None, bar=None, beat=None, timing_basis='estimated')
            # Measured changes can move off the old grid. The renderer uses seconds
            # when coordinates are null, and still scales them for rehearsal tempo.
            if supported: previous = onset
            quality['chord_measurements'].append({'index':chord_index,
                'status':'corroborated' if corroborated else 'estimated' if supported else 'unmeasured',
                'evidence':report or {'reason':'Unsupported chord symbol or missing score coordinate'}})
            chord_index += 1
        cursor += count
    lyric_count = sum(m['status']=='corroborated' for m in quality['lyric_measurements'])
    chord_count = sum(m['status']=='corroborated' for m in quality['chord_measurements'])
    quality['unresolved'].append(f'{chord_index-chord_count} chord events remain score/grid estimates or unmeasured; voicings are not established.')
    source['verification_notes'].append(f'{lyric_count}/{line_index} lyric onsets and {chord_count}/{chord_index} chord changes passed heuristic agreement checks. All remaining items need review.')
    source['verification_notes'].append('Lyric lines needing review: '+', '.join(str(m['index']+1) for m in quality['lyric_measurements'] if m['status']!='corroborated'))
    song, assessment = validate_result(source, quality, manifest, baseline['source_map'],
                                       {'title':source['song']['title'], 'artist':source['song']['artist']})
    song['verification_notes'][-1] = ('Cloud' if cloud else 'Pi')+' audio analysis: partial. Consult the per-item quality report before relying on uncertain cues.'
    song['title'] += ' — '+('cloud' if cloud else 'Pi')+' audio checked'
    song['audio_quality'] = quality
    assessment.update(corroborated_lyrics=lyric_count, corroborated_chords=chord_count)
    return source, quality, song, assessment
