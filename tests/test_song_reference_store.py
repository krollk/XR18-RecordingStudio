import asyncio
import copy
import hashlib
import json
from pathlib import Path
from unittest.mock import AsyncMock
import wave
import pytest
from studio.engine import Engine
from studio.service import Studio
from studio.storage import StudioError
from studio.song_reference_store import structure
from test_songs import song


def fixture(studio):
    value=song(); data=b'exact original provider bytes'
    value['audio_quality']={'source_manifest':{'audio_sha256':hashlib.sha256(data).hexdigest(),
        'decoded_duration_seconds':30,'url':'https://www.youtube.com/watch?v=abcdefghijk'}}
    folder=studio.config.routing_backup.parent/'song-cloud-jobs'/'job'/'reference'
    folder.mkdir(parents=True);(folder/'reference.webm').write_bytes(data)
    sid=value['arrangement']['sections'][0]['id']
    mapping={'audio_sha256':value['audio_quality']['source_manifest']['audio_sha256'],
             'structure_sha256':structure(value),'verified':True,
             'anchors':[{'seconds':.2,'section_id':sid,'bar':1,'beat':1},
                        {'seconds':.81,'section_id':sid,'bar':1,'beat':2}]}
    return value,mapping,folder


def test_retained_bytes_survive_job_loss_and_reject_corruption(config,fake_engine):
    studio=Studio(config,fake_engine);value,mapping,job=fixture(studio)
    store=studio.songs.reference.store;folder=store.retain(value)
    (job/'reference.webm').unlink()
    assert store.retain(value)==folder
    (folder/'reference.webm').write_bytes(b'wrong recording')
    with pytest.raises(StudioError,match='fingerprint'):store.retain(value)


def test_manual_counts_prepare_unverified_review_map_from_matching_downbeats(config,fake_engine):
    studio = Studio(config,fake_engine)
    value, _, _ = fixture(studio)
    store = studio.songs.reference.store
    value['meter'] = '4/4'
    quality = value['audio_quality']
    signature = quality['source_manifest']['audio_sha256']
    value['arrangement']['sections'] = [
        {'id':'intro','bars':1}, {'id':'verse','bars':2}]
    quality['standalone_grid'] = {'section_mapping_available':False,
                                   'audio_sha256':'wrong', 'boundaries':[0.5,7,18,30]}
    store.retain(value)
    assert not store.prepare_research_grid(value)
    quality['standalone_grid']['audio_sha256'] = signature
    assert store.prepare_research_grid(value)
    timing = store.status(value)
    assert timing['timing'] == 'unverified'
    assert [(r['section_id'],r['seconds']) for r in timing['anchors'] if r['beat']==1] == [
        ('intro',0.5), ('verse',7), ('verse',18)]
    assert not store.prepare_research_grid(value)


def test_maps_reject_wrong_audio_and_structure_and_never_import_verified(config,fake_engine):
    studio=Studio(config,fake_engine);value,mapping,_=fixture(studio);store=studio.songs.reference.store
    assert store.import_map(value,mapping)['timing']=='unverified'
    changed=copy.deepcopy(value);changed['arrangement']['sections'][0]['bars']+=1
    assert store.status(changed)['timing']=='missing'
    with pytest.raises(StudioError,match='arrangement'):store.import_map(changed,mapping)
    mapping['audio_sha256']='0'*64
    with pytest.raises(StudioError,match='different recording'):store.import_map(value,mapping)


def test_explicit_bpm_grid_preserves_song_and_existing_maps(config,fake_engine):
    studio=Studio(config,fake_engine);value,mapping,_=fixture(studio);store=studio.songs.reference.store
    store.import_map(value,mapping)
    original_path=store.map_path(value);original_bytes=original_path.read_bytes()
    changed=copy.deepcopy(value);changed['arrangement']['sections'][0]['bars']+=1
    snapshot=copy.deepcopy(changed)
    assert store.status(changed)['timing']=='missing'
    result=store.create_bpm_grid(changed)
    assert result['timing']=='unverified' and result['anchors'][0]['seconds']==0
    assert result['anchors'][1]['seconds']==pytest.approx(60/changed['bpm'])
    assert all(a['seconds']<30 for a in result['anchors'])
    assert 'not measured' in result['review']['summary']
    assert changed==snapshot and original_path.read_bytes()==original_bytes
    assert store.create_bpm_grid(value)['anchors']==mapping['anchors']


def projected_research(studio):
    from studio.song_playability import apply_plan
    value, _, _ = fixture(studio)
    value['arrangement']['sections'] = value['arrangement']['sections'][:2]
    structure = {'downbeats':[.86,3,5,7,9,11,13,15,17,19,21,23,25,27,29]}
    plan = {'sections':[{'id':'intro','start_index':0},{'id':'verse','start_index':4}]}
    return apply_plan(value,structure,{'chord_segments':[]},{'line_alignments':[]},
                      value['audio_quality']['source_manifest'],plan)[0]


async def test_saving_research_prepares_section_timeline_without_playing(config,fake_engine,monkeypatch):
    studio=Studio(config,fake_engine)
    value=projected_research(studio)
    request={'action':'save','songs':[value],'revision':studio.songs.read()['revision']}
    library=await studio.songs.command(request)
    saved=library['songs'][0]
    store=studio.songs.reference.store
    timing=store.status(saved)
    assert timing['timing']=='unverified' and timing['asset']=='retained'
    assert timing['anchors'][0]['seconds']==.86
    verse=next(a for a in timing['anchors'] if a['section_id']=='verse')
    assert verse['seconds']==9
    async def clip(_source, output, _start, _end):
        with wave.open(str(output),'wb') as pcm:
            pcm.setparams((1,2,8000,0,'NONE','not compressed'))
            pcm.writeframes(b'\0\0'*8000)
    monkeypatch.setattr('studio.timing_repair.excerpt',clip)
    opened=await studio.songs.command({'action':'timing-repair-timeline-open','song_id':saved['id'],
                                      'section_id':'verse','revision':library['revision'],'include_timeline':True})
    assert opened['status']=='ready' and opened['timeline']['audio'].startswith('/api/timing-review-audio/')
    assert opened['timeline']['segments'] and opened['timeline']['peaks']
    assert studio.songs.read()['revision']==library['revision']
    assert studio.state=='idle' and not fake_engine.calls


async def test_opening_existing_research_recovers_missing_map_and_preserves_alignment(config,fake_engine):
    from studio import reference_alignment
    studio=Studio(config,fake_engine)
    value=projected_research(studio)
    library=studio.songs.save({'songs':[value],'revision':studio.songs.read()['revision']})
    store=studio.songs.reference.store
    path=store.map_path(value)
    path.unlink()  # Recreate a draft saved before the handoff prepared a map.
    assert store.status(value)['can_prepare_review']
    request={'action':'timing-repair-timeline-open','song_id':value['id'],'section_id':'intro','revision':library['revision']}
    opened=await studio.songs.command(request)
    assert opened['mapping']['anchors'][0]['seconds']==.86
    previous=path.read_bytes()
    reference_alignment.save(store,value,store.status(value),{'offset_seconds':.1,'bpm':value['bpm']},None)
    adjustment=path.with_suffix('.alignment.json')
    saved_adjustment=adjustment.read_bytes()
    assert not store.prepare_research_grid(value) and path.read_bytes()==previous
    assert adjustment.read_bytes()==saved_adjustment
    value['arrangement']['sections'][0]['bars']+=1
    assert not store.status(value).get('can_prepare_review') and not store.prepare_research_grid(value)
    reopened=await studio.songs.command(request)
    assert reopened['mapping']['anchors'][0]['seconds']==.96


@pytest.mark.parametrize('change',[lambda a:a.reverse(),lambda a:a.append(a[0]),
    lambda a:a[0].update(seconds=float('nan')),lambda a:a[0].update(beat=99)])
def test_invalid_anchors_cannot_start(config,fake_engine,change):
    studio=Studio(config,fake_engine);value,mapping,_=fixture(studio);change(mapping['anchors'])
    with pytest.raises(StudioError):studio.songs.reference.store.import_map(value,mapping)


async def test_start_requires_idle_and_acknowledgement(config,fake_engine):
    studio=Studio(config,fake_engine);value,_,_=fixture(studio)
    studio.state='recording'
    with pytest.raises(StudioError):await studio.songs.command({'action':'reference-start','song':value,'accept_unverified':True})
    studio.state='idle'
    with pytest.raises(StudioError,match='Acknowledge'):await studio.songs.command({'action':'reference-start','song':value})
    assert not any(command=='play' for command,_ in fake_engine.calls)


async def test_stale_reference_run_cannot_control_another_song(config,fake_engine):
    studio=Studio(config,fake_engine);transport=studio.songs.reference
    transport.run={'id':'old'};studio.state='songs';studio.songs.session={'run_id':'new','reference':False}
    assert transport.position() is None
    with pytest.raises(StudioError,match='ended or changed'):
        await transport.command({'action':'reference-stop','run_id':'old'})


def test_position_uses_same_sample_rounding_as_seek(config,fake_engine):
    studio=Studio(config,fake_engine);transport=studio.songs.reference
    anchors=[{'seconds':.2,'section_id':'intro','bar':1,'beat':1},
             {'seconds':.810009,'section_id':'intro','bar':1,'beat':2},
             {'seconds':1.4,'section_id':'intro','bar':1,'beat':3}]
    transport.run={'id':'test','rate':48000,'song':{'id':'song'},'map':{'anchors':anchors}}
    studio.state='songs';studio.songs.session={'run_id':'test','reference':True}
    studio.engine_status={'reference_frame':round(.810009*48000),'mode':'paused'}
    assert transport.position()['anchor']==anchors[1]


def test_review_preserves_uncertainty_and_rejects_ranges_over_clicks(config,fake_engine):
    studio=Studio(config,fake_engine);value,mapping,_=fixture(studio);store=studio.songs.reference.store
    sid=value['arrangement']['sections'][0]['id']
    mapping['review']={'summary':'Onset screened; bar phase uncertain.',
        'sections':[{'section_id':sid,'note':'Section name remains estimated.'}],
        'unmapped_ranges':[{'start':1.,'end':30.,'reason':'Unmeasured tail.'}]}
    result=store.import_map(value,mapping)
    assert result['timing']=='unverified' and result['review']['sections'][0]['note']=='Section name remains estimated.'
    mapping['review']['unmapped_ranges'][0]['start']=.1
    with pytest.raises(StudioError,match='contain click'):store.validate_map(value,mapping)


def test_unmapped_gap_clears_musical_position(config,fake_engine):
    studio=Studio(config,fake_engine);transport=studio.songs.reference
    transport.run={'id':'test','rate':48000,'song':{'id':'song'},'map':{
        'anchors':[{'seconds':0.,'section_id':'intro','bar':1,'beat':1},{'seconds':3.,'section_id':'intro','bar':2,'beat':1}],
        'review':{'unmapped_ranges':[{'start':1.,'end':2.,'reason':'gap'}]}}}
    studio.state='songs';studio.songs.session={'run_id':'test','reference':True}
    studio.engine_status={'reference_frame':72000,'mode':'paused'}
    assert transport.position()['anchor'] is None


async def test_prepare_builds_cache_without_playing(config,fake_engine,monkeypatch):
    studio=Studio(config,fake_engine);value,mapping,_=fixture(studio)
    studio.songs.reference.store.import_map(value,mapping);studio.console.ip='127.0.0.1'
    monkeypatch.setattr(studio.songs.reference.store, 'prepare_live', lambda song, rate, clips, *, source=None: (
        Path('reference.wav'), 96000, mapping, {'anchors': mapping['anchors'], 'cues': []}))
    result=await studio.songs.command({'action':'reference-prepare','song':value,'accept_unverified':True})
    assert result['prepared'] and studio.state=='idle'
    assert not any(command=='play' for command,_ in fake_engine.calls)


def test_backup_includes_original_and_map_not_render_cache(config,fake_engine):
    studio=Studio(config,fake_engine);value,mapping,_=fixture(studio);store=studio.songs.reference.store
    store.import_map(value,mapping);folder,_=store.asset(value)
    (folder/'play-derived.wav').write_bytes(b'derived')
    files,_=studio.backups.inventory()
    assert any(p.endswith('/reference.webm') for p in files)
    assert any('/map-' in p for p in files)
    assert not any('play-derived' in p for p in files)


async def test_reference_transport_excludes_recording_and_controls_frozen_map(config,fake_engine,monkeypatch):
    studio=Studio(config,fake_engine);value,mapping,_=fixture(studio)
    studio.songs.reference.store.import_map(value,mapping)
    studio.console.ip='127.0.0.1'
    monkeypatch.setattr(studio,'_click_operation',AsyncMock())
    monkeypatch.setattr(studio,'_restore_returns',AsyncMock())
    monkeypatch.setattr(studio.songs.reference.store, 'prepare_live', lambda song, rate, clips, *, source=None: (
        Path('reference.wav'), 96000, mapping, {'anchors': mapping['anchors'], 'cues': []}))
    original=fake_engine.call
    async def capable(command,**values):
        result=await original(command,**values)
        return {**result,'reference_playback':True,'reference_live':True,'reference_frame':9600,'reference_pending':False}
    fake_engine.call=capable
    run=await studio.command('songs',{'action':'reference-start','song':value,'accept_unverified':True})
    assert studio.state=='songs' and studio.songs.session['reference']
    assert studio.songs.reference.position()['anchor']==mapping['anchors'][0]
    with pytest.raises(StudioError):
        await studio.command('arm',{'record_click':True,'run_id':run['run_id']})
    await studio.command('songs',{'action':'reference-pause','run_id':run['run_id']})
    assert studio.songs.reference.position()['paused']
    await studio.command('songs',{'action':'reference-seek','run_id':run['run_id'],**mapping['anchors'][1]})
    assert ('seek',{'seconds':.81}) in fake_engine.calls
    payload = {'action':'reference-align','run_id':run['run_id'],'offset_seconds':-.125,'bpm':140}
    await studio.command('songs',payload)
    await studio.command('songs',payload)
    live = await studio.command('songs',{'action':'reference-status','song':value})
    assert live['alignment'] == {'offset_seconds':-.125,'bpm':140}
    assert live['alignment_dirty']
    assert live['anchors'][0]['seconds'] == pytest.approx(.075)
    assert live['position']['seconds'] == pytest.approx(.2)
    with pytest.raises(StudioError, match='one way'):
        await studio.command('songs', {**payload, 'delta_seconds':.1})
    await studio.command('songs',{'action':'reference-save-alignment','run_id':run['run_id']})
    await studio.command('songs',{'action':'reference-stop','run_id':run['run_id']})
    assert studio.state=='idle' and studio.songs.reference.position() is None
    idle = await studio.command('songs',{'action':'reference-status','song':value})
    assert idle['alignment'] == live['alignment']
    assert idle['anchors'] == live['anchors']


async def test_reference_section_jump_keeps_the_run_and_uses_a_two_bar_lead(
        config, native_process, tmp_path, monkeypatch):
    engine = Engine(config.socket)
    studio = Studio(config, engine)
    studio.console.ip = '127.0.0.1'
    monkeypatch.setattr(studio, '_click_operation', AsyncMock())
    monkeypatch.setattr(studio, '_restore_returns', AsyncMock())
    transport = studio.songs.reference
    value, mapping, _ = fixture(studio)
    destination = value['arrangement']['sections'][1]
    destination['meter'] = '3/4'
    section_id = destination['id']
    mapping['structure_sha256'] = structure(value)
    mapping['anchors'] += [
        {'seconds': 5 + index * .4, 'section_id': section_id, 'bar': 1, 'beat': index + 1}
        for index in range(3)
    ]
    transport.store.import_map(value, mapping)
    audio = tmp_path / 'reference.wav'
    frames = 9 * 48000
    with wave.open(str(audio), 'wb') as output:
        output.setparams((2, 2, 48000, 0, 'NONE', 'not compressed'))
        output.writeframes(bytes(frames * 4))
    monkeypatch.setattr(transport.store, 'prepare_live', lambda song, rate, clips, *, source=None: (
        audio, frames, mapping, {'anchors': mapping['anchors'], 'cues': []}))

    run = await studio.command('songs', {'action': 'reference-start', 'song': value, 'accept_unverified': True})
    run_id = run['run_id']
    try:
        with pytest.raises(StudioError, match='ended or changed'):
            await studio.command('songs', {'action': 'reference-jump-section', 'run_id': 'stale', 'section_id': section_id})
        result = await studio.command('songs', {'action': 'reference-jump-section', 'run_id': run_id, 'section_id': section_id})
        assert studio.songs.session['run_id'] == run_id
        position = result['position']
        assert position['anchor'] is None and position['run_id'] == run_id
        assert (position['count_in']['section_id'], position['count_in']['bars'], position['count_in']['beats']) == (section_id, 2, 3)
        assert position['count_in']['bpm'] == pytest.approx(150)
        with pytest.raises(StudioError, match='lead-in'):
            await studio.command('songs', {'action': 'reference-seek', 'run_id': run_id, **mapping['anchors'][0]})
        for _ in range(450):
            studio.engine_status = await engine.call('status')
            position = transport.position()
            if position['anchor'] and position['anchor']['section_id'] == section_id:
                break
            await asyncio.sleep(.01)
        assert position['anchor'] == mapping['anchors'][2]
        assert position['count_in'] is None
    finally:
        await studio.command('songs', {'action': 'reference-stop', 'run_id': run_id})
