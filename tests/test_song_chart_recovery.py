import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from studio.song_chart_recovery import validated_chart, chart_plan, fill_chart_gaps, search


URL = 'https://publisher.example/score'


def fixture():
    song = {'arrangement':{'sections':[
        {'id':'intro','name':'Intro','bars':None}, {'id':'verse','name':'Verse 1','bars':None}]}}
    answer = {'sections':[
        {'section_id':sid,'source_url':URL,'location':'Measures 1–4' if sid=='intro' else 'Measures 5–8',
         'match':'recording_match','match_evidence':'Documented album version', 'bar_count':4,
         'chords':[{'chord':'C','bar':1,'beat':1,'duration_beats':4}]}
        for sid in ('intro','verse')], 'limitation':'Fixture chart.'}
    return song, answer


def test_chart_rejects_unretrieved_link_and_keeps_song_only_labels_untimed():
    song, answer = fixture()
    answer['sections'][1]['source_url']='https://unretrieved.example/score'
    answer['sections'][0]['match']='song_match'
    chart=validated_chart(song,answer,{URL})
    assert len(chart['sections'])==1
    assert chart['sections'][0]['chords']==[{'chord':'C','bar':None,'beat':None,'duration_beats':None}]
    assert chart['audio_verified'] is False
    assert chart_plan(song,chart,list(range(0,18,2))) is None


def test_chart_counts_fit_alternate_grid_only_when_complete_and_consistent():
    song, answer=fixture()
    chart=validated_chart(song,answer,{URL})
    grid=list(range(0,18,2))
    assert [row['start_index'] for row in chart_plan(song,chart,grid)['sections']]==[0,4]
    assert chart_plan(song,chart,grid[:-1]) is None
    song['arrangement']['sections'][1]['start_seconds']=10
    assert chart_plan(song,chart,grid) is None


def test_source_timed_chords_only_fill_unknown_intervals_not_audio_measurements():
    song, answer=fixture();chart=validated_chart(song,answer,{URL})
    intro,verse=song['arrangement']['sections']
    measured={'chord':'G','start_seconds':0,'end_seconds':2}
    intro.update(bars=4,start_bar=1,chords=[measured]);verse.update(bars=4,start_bar=5,chords=[])
    assert fill_chart_gaps(song,chart,list(range(0,18,2)),[{'start_seconds':8,'end_seconds':10}])==1
    assert intro['chords']==[measured]
    assert verse['chords'][0]['source_url']==URL
    assert verse['chords'][0]['timing_basis']=='estimated'
    assert verse['chords'][0]['start_seconds']==8
    assert verse['chords'][0]['end_seconds']==10


async def test_chart_request_stable_when_draft_section_ids_change():
    song, answer=fixture()
    song.update(title='Fixture',artist='Artist',recording='Album')
    for i,row in enumerate(answer['sections'],1):row['section_id']=str(i)
    response={'status':'completed','output':[
        {'type':'web_search_call','action':{'sources':[{'url':URL}]}},
        {'type':'message','content':[{'type':'output_text','text':json.dumps(answer)}]}]}
    request=AsyncMock(return_value=response)
    runner=SimpleNamespace(audio=SimpleNamespace(native_request=request))
    manifest={'album':'Album','decoded_duration_seconds':16}
    first=await search(runner,song,manifest)
    song['arrangement']['sections'][0]['id']='new-intro-id'
    second=await search(runner,song,manifest)
    assert request.await_args_list[0].args[1:] == request.await_args_list[1].args[1:]
    assert first['sections'][0]['section_id']=='intro'
    assert second['sections'][0]['section_id']=='new-intro-id'
