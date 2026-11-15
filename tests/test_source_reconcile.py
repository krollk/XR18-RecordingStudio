import copy
from studio.song_source_reconcile import candidate_for_audio,reconcile_map
from test_songs import source_map


def test_every_cue_survives_an_incomplete_model_map():
    source=source_map()
    first=source['sections'][0]
    first['start_seconds']=0
    source['sections']=[first]
    song={'id':'preserve-id','source_map':source}
    candidate={'rows':[{'text':'Test cue '+str(n),'start_seconds':float(n+1)} for n in range(48)],
        'url':'https://lrclib.net/api/get/123','album':'Compilation'}
    manifest={'decoded_duration_seconds':253}
    metadata={'album_recording_confirmed':True,'duration_seconds':253,'recording':'Original album',
        'bpm':120,'key':'D major','meter':'4/4','sources':[],'issues':[]}
    before=copy.deepcopy(song)
    result=reconcile_map(song,manifest,candidate,metadata)
    rows=[r for s in result['arrangement']['sections'] for r in s['lyrics']]
    assert len(rows)==48 and [r['line_number'] for r in rows]==list(range(1,49))
    assert [r['start_seconds'] for r in rows]==[r['start_seconds'] for r in candidate['rows']]
    assert result['id']=='preserve-id' and song==before
    assert result['lyric_candidate_requires_audio_match']


def test_recording_identity_is_not_chosen_from_lyric_album_label():
    manifest={'artist':'The Cult','title':'She Sells Sanctuary','album':'Love','decoded_duration_seconds':252.541}
    rows=[{'id':1,'artist':'Cult','title':'She Sells Sanctuary','album':'Love','duration_seconds':258},
        {'id':2,'artist':'Cult','title':'She Sells Sanctuary','album':'Pure Cult','duration_seconds':253},
        {'id':3,'artist':'Cult','title':'She Sells Sanctuary','album':'Live Cult','duration_seconds':252.541}]
    assert candidate_for_audio(rows,manifest)['id']==2


def test_cloud_fallback_preserves_all_cues_and_builds_contiguous_bars():
    from studio.song_playability import form_from_cloud,apply_plan
    song={'id':'test','meter':'4/4','arrangement':{'sections':[{'id':'old','name':'Unknown form','lyrics':[
        {'text':'Alpha beta','start_seconds':5,'line_number':1},
        {'text':'Gamma delta','start_seconds':13,'line_number':2}], 'chords':[]}],'cues':[]}}
    structure={'downbeats':list(range(0,24,2)),'segments':[{'start':0,'end':4,'label':'intro'},
        {'start':4,'end':12,'label':'verse'},{'start':12,'end':24,'label':'chorus'}]}
    words={'words':[{'text':t,'type':'word','start':a,'end':b} for t,a,b in [
        ('Alpha',5,5.5),('beta',5.6,6),('Gamma',13,13.5),('delta',13.6,14)]]}
    manifest={'decoded_duration_seconds':24}
    plan=form_from_cloud(song,structure,words,manifest)
    updated,quality=apply_plan(song,structure,{'chord_segments':[]},words,manifest,plan)
    sections=updated['arrangement']['sections']
    assert [s['bars'] for s in sections]==[2,4,6]
    assert [r['line_number'] for s in sections for r in s['lyrics']]==[1,2]
    assert all(r['status']=='audio_estimate' for r in quality['lyrics'])
    assert quality['all_timings_verified'] is False
