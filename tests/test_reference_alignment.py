import copy
import pytest
from studio import reference_alignment as alignment
from studio.service import Studio
from studio.storage import StudioError
from test_song_reference_store import fixture

def test_saved_alignment_survives_reload_without_changing_song_or_map(config,fake_engine):
    studio=Studio(config,fake_engine);song,mapping,_=fixture(studio);original=copy.deepcopy(song)
    store=studio.songs.reference.store;store.import_map(song,mapping)
    value,revision=alignment.load(store,song,mapping)
    assert value=={'offset_seconds':0,'bpm':song['bpm']} and revision is None
    saved,revision=alignment.save(store,song,mapping,{'offset_seconds':.25,'bpm':150},revision)
    assert alignment.load(store,song,mapping)==(saved,revision)
    assert store.status(song)['anchors']==mapping['anchors'] and song==original
    with pytest.raises(StudioError,match='another session'):alignment.save(store,song,mapping,saved,None)
    files,_=studio.backups.inventory()
    assert any(name.endswith('.alignment.json') for name in files)

def test_offset_and_tempo_transform_positions_without_editing_anchors():
    source={'anchors':[{'seconds':1},{'seconds':2},{'seconds':3}], 'review':{'unmapped_ranges':[{'start':3,'end':4}]}}
    result=alignment.adjusted(source,{'offset_seconds':.2,'bpm':240},120)
    assert [a['seconds'] for a in result['anchors']]==[1.2,1.7,2.2]
    assert source['anchors'][1]['seconds']==2
    assert result['review']['unmapped_ranges'][0]['start']==2.2

@pytest.mark.parametrize('value',[{'offset_seconds':float('nan')},{'bpm':0},{'offset_seconds':121},{'bpm':500}])
def test_invalid_alignment_rejected(value):
    with pytest.raises(StudioError):alignment.validate(value,120)

def test_replaced_map_cannot_receive_stale_saved_alignment(config,fake_engine):
    studio=Studio(config,fake_engine);song,mapping,_=fixture(studio);store=studio.songs.reference.store
    store.import_map(song,mapping);alignment.save(store,song,mapping,{'offset_seconds':1,'bpm':140},None)
    newer=copy.deepcopy(mapping);newer['anchors'][1]['seconds']+=.1
    store.import_map(song,newer)
    assert alignment.load(store,song,newer)[0]['offset_seconds']==0
    with pytest.raises(StudioError,match='timing map changed'):
        alignment.save(store,song,mapping,{'offset_seconds':2,'bpm':140},alignment.load(store,song,newer)[1])
