import copy,wave
from studio.reference_count_in import prepare
from test_songs import song

def test_four_bars_end_at_opening_with_saved_offset_without_changing_source(tmp_path):
    value=song();value['bpm']=133;section=value['arrangement']['sections'][0];section.pop('bpm',None)
    source=tmp_path/'reference.wav'
    with wave.open(str(source),'wb') as w:
        w.setparams((2,2,48000,0,'NONE','not compressed'));w.writeframes(b'\x01\0\x02\0'*48000)
    original=source.read_bytes();saved={'offset_seconds':.6211278195488723,'bpm':133}
    mapping={'anchors':[{'seconds':0.,'section_id':section['id'],'bar':1,'beat':1}]}
    plan={'anchors':copy.deepcopy(mapping['anchors']),'cues':[]};old=copy.deepcopy((value,mapping,plan,saved))
    path,frames,result,padding,count=prepare(source,48000,mapping,plan,value,saved,48000,'4',{})
    assert abs((count['end']-count['start'])-16*60/133)<1e-9
    assert count['end']==saved['offset_seconds'] and count['bars']==4
    assert abs(result['count_in']['start'])<=1/48000
    assert abs(result['anchors'][0]['seconds']+saved['offset_seconds']-result['count_in']['end'])<1e-9
    with wave.open(str(path)) as w:
        assert w.getnframes()==frames==48000+padding
        assert w.readframes(padding)==bytes(padding*4)
        assert w.readframes(48000)==b'\x01\0\x02\0'*48000
    assert source.read_bytes()==original and (value,mapping,plan,saved)==old

def test_count_in_off_reuses_original(tmp_path):
    source=tmp_path/'reference.wav'
    assert prepare(source,123,{}, {}, {},{},48000,'off',{})==(source,123,{},0,None)
