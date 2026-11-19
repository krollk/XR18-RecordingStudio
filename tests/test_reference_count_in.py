import copy,wave
import pytest
from studio.reference_count_in import prepare
from studio.storage import StudioError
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
    path.unlink()
    virtual = prepare(source,48000,mapping,plan,value,saved,48000,'4',{},virtual=True)
    assert virtual == (source, frames, result, padding, count)
    assert list(tmp_path.iterdir()) == [source]

def test_count_in_off_reuses_original(tmp_path):
    source=tmp_path/'reference.wav'
    assert prepare(source,123,{}, {}, {},{},48000,'off',{})==(source,123,{},0,None)


def test_jump_to_retained_downbeat_uses_the_aligned_destination_grid(tmp_path):
    value = song()
    destination = value['arrangement']['sections'][1]
    destination['meter'] = '3/4'
    source = tmp_path / 'reference.wav'
    origin, target, second = .5, 14., 14.5
    anchors = [
        {'seconds': origin, 'section_id': value['arrangement']['sections'][0]['id'], 'bar': 1, 'beat': 1},
        {'seconds': target, 'section_id': destination['id'], 'bar': 1, 'beat': 1},
        {'seconds': second, 'section_id': destination['id'], 'bar': 1, 'beat': 2},
    ]
    mapping = {'anchors': anchors}
    plan = {'anchors': anchors, 'cues': []}
    alignment = {'offset_seconds': .25, 'bpm': value['bpm'] * 1.25}
    path, frames, result, padding, count = prepare(
        source, 20 * 48000, mapping, plan, value, alignment, 48000, '2', {}, destination['id'])
    assert path == source and frames == 20 * 48000 and padding == 0
    assert count['bpm'] == 150 and count['beats'] == 3 and count['bars'] == 2
    assert count['end'] == pytest.approx(origin + .25 + (target - origin) * .8)
    assert count['end'] - count['start'] == pytest.approx(6 * .4)
    assert result['count_in']['isolated'] and 'count_in' not in plan
    with pytest.raises(StudioError, match='mapped first beat'):
        prepare(source, frames, {'anchors': [anchors[0]]}, plan, value, alignment, 48000, '2', {}, destination['id'])
