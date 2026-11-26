import copy
import asyncio
from types import SimpleNamespace
from studio.song_cue import analysis_variants,pair_decision
from studio.song_playability import align_rows

def cue(start,end):return {'start_seconds':start,'end_seconds':end,'structural_checks_passed':True,'rejection_reasons':[]}

def test_collapsed_last_word_allows_only_a_prefix_hypothesis():
    response={'words':[{'text':w,'start':i,'end':i+(.001 if i==4 else .5)}
                       for i,w in enumerate(['Indeed','a','fool','am','I'])]}
    assert 'Indeed a fool am' in analysis_variants('Indeed a fool am I',response)


def test_context_repair_requires_stable_neighbouring_controls(monkeypatch):
    from scripts import song_lyric_repair
    async def run(control_start):
        class Client:
            def __init__(self,*args):assert args[-1]['_uncapped']
            async def __aenter__(self):return self
            async def __aexit__(self,*args):pass
            async def align(self,rows,*bounds):
                return {'lines':[cue(control_start,11),cue(14,15)]},{}
        monkeypatch.setattr('studio.song_cue.CueClient',Client)
        rows=[{'line_number':1,'text':'control phrase','accepted':True,'start_seconds':10},
              {'line_number':2,'text':'disputed phrase','accepted':False,'start_seconds':14}]
        runner=SimpleNamespace(remaining=lambda:100,folder=__import__('pathlib').Path('.'),save=lambda *a:None)
        budget={'_uncapped':True}
        transport=SimpleNamespace(job_budget=lambda current:budget,save=lambda *a:None)
        return await song_lyric_repair.repair_context(runner,transport,None,{'decoded_duration_seconds':20},{'line_alignments':rows})
    assert asyncio.run(run(10))['line_alignments'][1]['accepted']
    assert not asyncio.run(run(10.5))['line_alignments'][1]['accepted']


def test_overlapping_repeats_do_not_delete_source_lines(monkeypatch):
    from scripts import song_lyric_repair
    from pathlib import Path
    class Client:
        calls=0
        def __init__(self,*args):assert args[-1]['_uncapped']
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        async def align(self,*args):raise AssertionError('Ambiguous repeats must not be merged by forced alignment')
    monkeypatch.setattr('studio.song_cue.CueClient',Client)
    rows=[{'line_number':i,'text':'same repeated phrase','start_seconds':10,'accepted':False} for i in (1,2)]
    song={'arrangement':{'sections':[{'lyrics':copy.deepcopy(rows)}]}}
    runner=SimpleNamespace(remaining=lambda:100,folder=Path('.'),save=lambda *a:None)
    transport=SimpleNamespace(job_budget=lambda current:{'_uncapped':True},save=lambda *a:None)
    output=asyncio.run(song_lyric_repair.repair_occurrences(runner,transport,None,
        {'audio_sha256':'test','decoded_duration_seconds':30},song,{'line_alignments':rows}))
    assert len(output['line_alignments'])==2 and output['occurrence_groups']==[]
    assert song['arrangement']['sections'][0]['lyrics']==rows

def test_conflicting_occurrences_clear_ending_measurement(monkeypatch):
    from scripts import song_lyric_repair
    async def unchanged(*args):return args[-1]
    monkeypatch.setattr(song_lyric_repair,'repair_occurrences',unchanged)
    monkeypatch.setattr(song_lyric_repair,'repair_context',unchanged)
    output={'line_alignments':[
        {'line_number':i,'text':text,'accepted':True,'start_seconds':166.26,
         'end_seconds':172,'ending_measured':True,'scope':'line boundaries'}
        for i,text in ((23,'first phrase'),(24,'different phrase'))]}
    result=asyncio.run(song_lyric_repair.inspect(SimpleNamespace(key=None),None,None,{}, {},output))
    assert all(not r['accepted'] and not r['ending_measured'] and r['end_seconds'] is None
               for r in result['line_alignments'])
    assert output['line_alignments'][0]['accepted']
def test_crop_edge_onset_cannot_be_promoted():
    row={'line_number':1,'text':'Yeah','start_seconds':10}
    result=pair_decision(row,cue(9,11),cue(8.6,11),(9,12),(8.6,12))
    assert not result['accepted']
def test_uncertain_ending_does_not_invent_a_cutoff():
    row={'line_number':1,'text':'Sanctuary','start_seconds':245.99}
    result=pair_decision(row,cue(245.15,250.01),cue(245.15,248.45),(244.49,250.99),(244.09,250.99))
    assert result['accepted'] and result['scope']=='line onset'
    assert result['end_seconds'] is None and not result['ending_measured']
def test_variant_changes_analysis_only():
    row={'line_number':1,'text':'And the world and the world and the world','start_seconds':169.13}
    variants=analysis_variants(row['text']);assert variants==['and the world and the world']
    result=pair_decision(row,cue(169.22,172.32),cue(169.24,172.32),(168.5,173),(168.1,173),True)
    assert result['text']==row['text'] and result['analysis_variant_used']
    assert not result['word_timings_verified']
    assert result['scope']=='line onset'
    assert result['end_seconds'] is None and not result['ending_measured']
def test_only_matching_line_identity_is_applied_and_chords_are_preserved():
    row={'line_number':1,'text':'Hey-yeah-ah-ah','start_seconds':201.17,'end_seconds':None,'start_bar':118,'start_beat':1.67}
    song={'arrangement':{'sections':[{'lyrics':[row],'chords':[{'chord':'D','start_seconds':200}]}]}}
    before=copy.deepcopy(song)
    evidence={'line_number':1,'text':row['text'],'accepted':True,'start_seconds':201.28,'end_seconds':201.9,'scope':'line boundaries'}
    report=align_rows(song,{'provider':'Cue','line_alignments':[evidence]},252.541)
    assert report[0]['status']=='audio_estimate' and row['start_seconds']==201.28
    assert song['arrangement']['sections'][0]['chords']==before['arrangement']['sections'][0]['chords']
    assert row['text']==before['arrangement']['sections'][0]['lyrics'][0]['text']
def test_fabricated_coverage_does_not_override_wrong_text():
    row={'line_number':1,'text':'source','start_seconds':10}
    song={'arrangement':{'sections':[{'lyrics':[row]}]}}
    report=align_rows(song,{'line_alignments':[{'line_number':1,'text':'different','accepted':True,'start_seconds':12,'end_seconds':13}]},20)
    assert report[0]['status']=='source_estimate' and row['start_seconds']==10
