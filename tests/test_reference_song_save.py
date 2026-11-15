import copy,json
from studio.service import Studio
from studio import reference_alignment as alignment,reference_verification as verification
from test_song_reference_store import fixture

def setup(config,engine):
    studio=Studio(config,engine);song,mapping,_=fixture(studio)
    library=studio.songs.save({'songs':[song],'revision':studio.songs.read()['revision']})
    store=studio.songs.reference.store;store.import_map(song,mapping)
    alignment.save(store,song,mapping,{'offset_seconds':.621,'bpm':song['bpm']},None)
    state=verification.status(store,song,mapping)
    for section in song['arrangement']['sections']:
        verification.check(store,song,mapping,section['id'],True,state['basis'])
    return studio,song,mapping,library

def test_save_after_checks_retains_offset_and_all_checks(config,fake_engine):
    studio,song,mapping,library=setup(config,fake_engine)
    studio.songs.save({'songs':[song],'revision':library['revision']})
    store=studio.songs.reference.store
    assert alignment.load(store,song,mapping)[0]['offset_seconds']==.621
    assert len(verification.status(store,song,mapping)['sections'])==len(song['arrangement']['sections'])

def test_structure_edit_preserves_identical_anchors_offset_and_earlier_checks(config,fake_engine):
    studio,song,mapping,library=setup(config,fake_engine);changed=copy.deepcopy(song)
    changed['arrangement']['sections'][1]['bars']+=1
    studio.songs.save({'songs':[changed],'revision':library['revision']})
    store=studio.songs.reference.store;new_map=store.status(changed)
    assert new_map['anchors']==mapping['anchors']
    assert alignment.load(store,changed,new_map)[0]['offset_seconds']==.621
    state=verification.status(store,changed,new_map)
    assert state['sections']==[song['arrangement']['sections'][0]['id']] and state['needs_review']

def test_nonstructural_section_edit_only_clears_its_own_check(config,fake_engine):
    studio,song,mapping,library=setup(config,fake_engine);changed=copy.deepcopy(song)
    changed['arrangement']['sections'][1]['name']='Updated verse'
    studio.songs.save({'songs':[changed],'revision':library['revision']})
    state=verification.status(studio.songs.reference.store,changed,mapping)
    assert set(state['sections'])=={s['id'] for i,s in enumerate(song['arrangement']['sections']) if i!=1}

def test_existing_listener_checks_migrate_before_structure_key_changes(config,fake_engine):
    studio,song,mapping,library=setup(config,fake_engine);store=studio.songs.reference.store
    state=verification.status(store,song,mapping)
    store.map_path(song).with_suffix('.verification.json').write_text(json.dumps({'basis':state['basis'],'sections':state['sections']}))
    verification.record_path(store,song).unlink()
    changed=copy.deepcopy(song);changed['arrangement']['sections'][-1]['bars']+=1
    studio.songs.save({'songs':[changed],'revision':library['revision']})
    current=store.status(changed)
    assert verification.status(store,changed,current)['sections']==[s['id'] for s in song['arrangement']['sections'][:-1]]
    assert alignment.load(store,changed,current)[0]['offset_seconds']==.621

def test_incompatible_structure_reports_review_even_without_matching_map(config,fake_engine):
    studio,song,mapping,library=setup(config,fake_engine);changed=copy.deepcopy(song)
    changed['arrangement']['sections'].pop(0)
    studio.songs.save({'songs':[changed],'revision':library['revision']})
    store=studio.songs.reference.store;current=store.status(changed)
    assert current['timing']=='missing'
    state=verification.status(store,changed,current)
    assert state['needs_review'] and not state['available'] and not state['sections']
