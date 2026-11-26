import hashlib
import json
import wave
from copy import deepcopy
from zipfile import ZipFile

import pytest

from scripts import benchmark_song_detection as benchmark
from scripts import compare_detector_runs
from scripts.song_form_recovery import clock_coordinates
from scripts.song_lyric_repair import transcript_recovery
from studio.song_reference_store import manually_counted_sections
from studio.song_research_quality import readiness


def test_chord_benchmark_distinguishes_spelling_quality_and_abstention():
    def corpus(labels):
        return {'audio_sha256':'c'*64, 'harmony':[
            {'start':i,'end':i+1,'label':label} for i,label in enumerate(labels)]}
    expected=corpus(['Db','F#:5','C:min7','D:maj/3','N','X','F:maj'])
    observed=corpus(['C#:maj','Gb5','C:min','D:maj','N','E:maj','X'])
    score=benchmark.compare(expected,observed)
    assert score['harmony']=={'annotated_seconds':6,'covered_seconds':5,'exact_label_seconds':3}


def test_pinned_tonal_measurement_and_scored_harmony(tmp_path):
    np = pytest.importorskip('numpy')
    pytest.importorskip('scipy')
    from scripts.song_cloud_chroma import analyse
    # Compose the audio from a score before invoking the detector.
    notes = {'C:maj':(48,60,64,67),'F:maj':(41,60,65,69),'G:maj':(43,59,62,67)}
    sequence = ['C:maj','F:maj','G:maj','C:maj']*2
    rate = 22050
    t = np.arange(2*rate)/rate
    passages = [sum(np.sin(2*np.pi*440*2**((note-69)/12)*t) for note in notes[chord])*.16
                for chord in sequence]
    wav = tmp_path/'score.wav'
    with wave.open(str(wav),'wb') as stream:
        stream.setparams((1,2,rate,0,'NONE','not compressed'))
        stream.writeframes((np.concatenate(passages)*32000).astype('<i2').tobytes())
    sha=hashlib.sha256(wav.read_bytes()).hexdigest()
    output=tmp_path/'measurement.json'
    analyse(wav,output,{'reference_sha256':sha,'grid':list(range(0,17,2))})
    result=json.loads(output.read_text())
    expected={'audio_sha256':sha,'harmony':[{'start':2*i,'end':2*i+2,'label':label}
                                           for i,label in enumerate(sequence)]}
    measured={'audio_sha256':result['audio_sha256'],'harmony':[
        {'start':r['start_time'],'end':r['end_time'],'label':r['chord'] if r['supported'] else 'X'}
        for r in result['chord_segments']]}
    score=benchmark.compare(expected,measured)
    print('Scored synthetic progression:',score['harmony'],result['quality']['tonality'])
    assert score['exact_label_fraction_of_annotated_time'] >= .75
    tonal=result['quality']['tonality']
    assert all(m['candidate']=='C major' for m in tonal['methods'].values())
    supported=all(m['correlation']>=.65 and m['margin']>=.06 for m in tonal['methods'].values())
    assert tonal['key']==('C major' if supported else None)
    from scripts.benchmark_guitarset import evaluate
    import shutil
    ffmpeg=shutil.which('ffmpeg')
    if not ffmpeg:
        try:
            import imageio_ffmpeg
        except ImportError:
            return
        ffmpeg=imageio_ffmpeg.get_ffmpeg_exe()
    with ZipFile(tmp_path/'audio.zip','w') as archive:
        archive.write(wav,'fixture_comp_mic.wav')
    chords=[{'time':2*i,'duration':2,'value':symbol} for i,symbol in enumerate(sequence)]
    with ZipFile(tmp_path/'annotations.zip','w') as archive:
        archive.writestr('fixture_comp.jams',json.dumps({'annotations':[
            {'namespace':'chord','data':[]},{'namespace':'chord','data':chords}]}))
    measured=evaluate(tmp_path/'audio.zip',tmp_path/'annotations.zip',ffmpeg)
    assert measured['tracks'][0]['reference_sha256']==sha
    assert measured['totals']['exact_label_seconds'] >= 12


def test_key_estimator_abstains_on_static_or_conflicting_evidence():
    np=pytest.importorskip('numpy')
    pytest.importorskip('scipy')
    from scripts.song_cloud_chroma import tonal_estimate
    triad=np.array([[1,0,0,0,1,0,0,1,0,0,0,0]]*20,dtype=float)
    assert tonal_estimate(triad,triad,np.ones(20))['status']=='insufficient'
    stream=np.tile([1,.1,.45,.1,.7,.5,.1,.85,.1,.37,.1,.28],(20,1))
    assert tonal_estimate(stream,stream,np.ones(20))['key']=='C major'
    assert tonal_estimate(stream,np.roll(stream,2,axis=1),np.ones(20))['status']=='ambiguous'


def test_repeated_phrase_needs_two_controls_and_one_occurrence_in_complete_excerpt():
    phrase='sing it again'
    def row(text,t):
        return {'text':text,'start_seconds':t,'accepted':t is not None,'line_number':0}
    rows=[row(phrase,1),row('first control',10),row(phrase,None),row('second control',18)]
    for i,item in enumerate(rows):
        item['line_number']=i+1
    region={'status':'completed','start':8,'end':20,'response':{'words':[
        {'word':word,'start':5+i*.2,'end':5.1+i*.2} for i,word in enumerate(phrase.split())]}}
    def recover(group,excerpt):
        return transcript_recovery({'line_alignments':group},[excerpt])['line_alignments'][2]
    fixed=recover(rows,region)
    assert fixed['accepted'] and fixed['start_seconds']==13 and fixed['end_seconds'] is None
    assert not recover(rows,dict(region,end=16))['accepted']
    assert not recover([*rows[:3],row(phrase,None),rows[-1]],region)['accepted']
    double=deepcopy(region)
    double['response']['words'] += [dict(w,start=w['start']+2,end=w['end']+2) for w in region['response']['words']]
    assert not recover(rows,double)['accepted']
    assert rows[2]['accepted'] is False


def test_geometry_and_acoustic_boundaries_survive_the_reference_clock():
    section={'id':'intro','bars':2,'start_bar':1,'start_seconds':0,'end_seconds':4,
             'lyrics':[{'start_seconds':1.1}], 'chords':[{'start_seconds':1.1,'end_seconds':2.5}]}
    evidence={'boundaries':[0,2.5,4],'bars':[[0,.4,1.1,1.8],None]}
    song={'meter':'4/4','arrangement':{'sections':[section]},'audio_quality':{'beat_anchors':evidence}}
    clock_coordinates(song)
    assert section['lyrics'][0]['start_beat']==3
    assert section['chords'][0]['beat']==3 and section['chords'][0]['duration_beats']==2
    manifest={'audio_sha256':'abc','decoded_duration_seconds':4}
    song['audio_quality'].update(source_manifest=manifest, standalone_grid=dict(evidence,section_mapping_available=False))
    assert manually_counted_sections(song,manifest)[0]['end_seconds']==4
    assert not manually_counted_sections(song,dict(manifest,audio_sha256='different'))
    section['bars']=3
    assert not manually_counted_sections(song,manifest)


def test_playable_draft_with_disputed_music_gets_a_review_grade():
    song={'bpm':120,'key':'D major','meter':'4/4','arrangement':{'sections':[
        {'name':'Verse','bars':4,'lyrics':[{'text':'phrase'}],'chords':[{'chord':'D'}]}]}}
    quality={'playback_valid':True,'agent_review':{'acceptable_for_estimated_playback':True},
             'independent_bar_check':{'status':'model_agreement'},'lyrics':[{'status':'audio_estimate'}],
             'chord_analysis':{'tonality':{'status':'estimated','key':'D major'}}}
    assert readiness(song,quality)['evidence']=='corroborated_estimate'
    quality['independent_bar_check']['status']='disputed'
    grade=readiness(song,quality)
    assert grade['playback']=='validated' and grade['evidence']=='needs_review' and not grade['independently_verified']


def test_public_dedicated_benchmark_validates_identity_and_counts_failures():
    sample={'audio_sha256':'b'*64,'receipt':{'id':'one','input':{'audio':'url','detector':'beats'},
            'version':'version','status':'aborted','created_at':'2026-01-01T00:00:00Z',
            'completed_at':'2026-01-01T00:01:00Z'}}
    cold=[sample]
    warm=[deepcopy(sample)]
    warm[0]['receipt'].update(id='two',status='succeeded',started_at='2026-01-01T00:00:01Z')
    report=compare_detector_runs.compare(cold,warm)
    assert report['public']['succeeded']==0 and report['public']['timing']['execution']['observed']==0
    assert report['dedicated']['timing']['queue']['median_seconds']==1
    with pytest.raises(ValueError):
        compare_detector_runs.compare(cold,cold)
    warm[0]['audio_sha256']='c'*64
    with pytest.raises(ValueError):
        compare_detector_runs.compare(cold,warm)


def test_release_package_verifies_worker_bytes_and_all_ui_references(tmp_path):
    from deploy import research_optimisation_release as release
    bundle = tmp_path/'candidate.pyz'
    release.pack(bundle)
    with ZipFile(bundle) as archive:
        manifest, files = release.read_payload(archive)
        build = json.loads(files[release.UI+'showtime-build.json'])
        for entry in build.values():
            for asset in (entry['file'], *entry.get('css', []), *entry.get('assets', [])):
                assert release.UI+asset in manifest
        damaged = tmp_path/'damaged.pyz'
        worker = 'payload/studio/cloud-analysis/song_cloud_chroma.py'
        with ZipFile(damaged, 'w') as copy:
            for name in archive.namelist():
                copy.writestr(name, b'corrupt' if name == worker else archive.read(name))
    with ZipFile(damaged) as archive, pytest.raises(ValueError, match='checksum mismatch'):
        release.read_payload(archive)
