import copy
import pytest
from studio import reference_alignment as alignment,reference_verification as verification
from studio.service import Studio
from studio.storage import StudioError
from test_song_reference_store import fixture

def test_checks_persist_and_uncheck_without_mutating_saved_music(config,fake_engine):
    store=Studio(config,fake_engine).songs.reference.store
    song,mapping,_=fixture(Studio(config,fake_engine));store.import_map(song,mapping)
    original=copy.deepcopy(song);before=store.map_path(song).read_bytes()
    state=verification.status(store,song,mapping);sid=song['arrangement']['sections'][0]['id']
    verification.check(store,song,mapping,sid,True,state['basis'])
    assert verification.status(store,song,mapping)['sections']==[sid]
    assert store.map_path(song).read_bytes()==before and song==original
    assert not store.map_path(song).with_suffix('.alignment.json').exists()
    verification.check(store,song,mapping,sid,False,state['basis'])
    assert verification.status(store,song,mapping)['sections']==[]

def test_saved_alignment_change_requires_fresh_listener_check(config,fake_engine):
    studio=Studio(config,fake_engine);song,mapping,_=fixture(studio);store=studio.songs.reference.store;store.import_map(song,mapping)
    state=verification.status(store,song,mapping);sid=song['arrangement']['sections'][0]['id']
    verification.check(store,song,mapping,sid,True,state['basis'])
    alignment.save(store,song,mapping,{'offset_seconds':.2,'bpm':song['bpm']},None)
    fresh=verification.status(store,song,mapping)
    assert fresh['sections']==[] and fresh['needs_review']
    with pytest.raises(StudioError,match='changed'):verification.check(store,song,mapping,sid,True,state['basis'])

async def test_section_check_does_not_send_transport_commands(config,fake_engine):
    studio=Studio(config,fake_engine);song,mapping,_=fixture(studio);transport=studio.songs.reference
    transport.store.import_map(song,mapping)
    state=await transport.command({'action':'reference-status','song':song})
    before=copy.deepcopy(fake_engine.calls)
    await transport.command({'action':'reference-verify-section','song':song,
        'section_id':song['arrangement']['sections'][0]['id'],'checked':True,'basis':state['verification']['basis']})
    assert fake_engine.calls==before
