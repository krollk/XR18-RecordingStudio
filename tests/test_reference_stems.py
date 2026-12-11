import asyncio
from array import array
from contextlib import nullcontext
import copy
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess

import pytest

from studio import practice_opus, practice_pcm, reference_stems as stems, reference_alignment as alignment, stem_storage
from studio.reference_mix import mix_options
from studio.song_reference_store import ReferenceStore
from studio.service import Studio
from studio.showtime import Showtime
from studio.storage import StudioError, atomic_json
from studio.stem_jobs import delivery_url
from studio.timing_timeline import acceptance_snapshot, lane_accepted
from studio.engine import Engine
from test_song_reference_store import fixture


def generation(studio, song, frames=4800):
    root, source = studio.songs.reference.store.asset(song)
    key = stems.generation_key(source['audio_sha256'])
    root = root / 'stems' / key
    root.mkdir(parents=True, exist_ok=True)
    files = {}
    for name in stems.SOURCES:
        path = root / (name + '.wav')
        path.write_bytes(b'fixture')
        files[name] = stems.item(path)
    path = root / 'pcm-0000.pcm'
    path.write_bytes(bytes(frames * 24))
    manifest = {'version': 1, 'generation': key, 'audio_sha256': source['audio_sha256'],
                'files': files, 'chunks': [stems.item(path, start_frame=0, frames=frames)],
                'sample_rate': 48000, 'frames': frames, 'pcm_gain': 1}
    atomic_json(root / 'manifest.json', manifest)
    return root, manifest



async def test_song_library_reference_audio_tracks_retained_files(config, fake_engine):
    studio = Studio(config, fake_engine)
    songs = studio.songs
    recording, _, _ = fixture(studio)
    without_reference = copy.deepcopy(recording)
    without_reference.pop('audio_quality')
    without_reference['id'] = 'other'
    saved = songs.save({'songs': [recording, without_reference], 'revision': songs.read()['revision']})

    async def availability(view='catalog'):
        result = await songs.command({'action': 'read', 'view': view})
        assert all('reference_audio' not in record for record in result['songs'])
        return result['reference_audio']

    identifier = recording['id']
    assert await availability() == {identifier: 'missing', 'other': 'missing'}
    folder = songs.reference.store.retain(recording)
    assert await availability() == {identifier: 'reference', 'other': 'missing'}

    root, manifest = generation(studio, recording)
    await songs.stems.publish({'song_id': identifier, 'id': 'a'*32, 'status': 'converting',
        'audio_sha256': manifest['audio_sha256'], 'generation': manifest['generation']}, manifest)
    assert await availability() == await availability('full') == {identifier: 'stems', 'other': 'missing'}

    (root / 'guitar.wav').unlink()
    assert (await availability())[identifier] == 'reference'
    (folder / 'reference.webm').unlink()
    assert (await availability())[identifier] == 'missing'
    assert songs.read()['revision'] != saved['revision']


def test_direct_playback_reuses_verified_wavs_across_restart_and_rechecks_changes(config, fake_engine, monkeypatch):
    studio = Studio(config, fake_engine)
    song, _, _ = fixture(studio)
    root, manifest = generation(studio, song)
    song['_reference_stems'] = {key: manifest[key] for key in ('generation', 'audio_sha256')}
    store = studio.songs.reference.store
    paths = tuple(root / (name + '.wav') for name in stems.SOURCES)
    assert stems.playback_sources(store, song) == (paths, manifest['frames'])

    restarted = ReferenceStore(store.storage, store.state)
    digest = stems.digest
    hashed = []
    def track_digest(path):
        hashed.append(path)
        return digest(path)
    monkeypatch.setattr(stems, 'digest', track_digest)
    assert stems.playback_sources(restarted, song) == (paths, manifest['frames'])
    assert not hashed
    # A lost offline chunk must still fail pack validation while live playback
    # reads only its retained WAVs.
    (root / 'pcm-0000.pcm').unlink()
    assert stems.playback_sources(restarted, song) == (paths, manifest['frames'])
    with pytest.raises(StudioError, match='damaged'):
        stems.load(restarted, song, verify=True)
    guitar = root / 'guitar.wav'
    stamp = guitar.stat()
    guitar.write_bytes(b'corrupt')
    os.utime(guitar, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    with pytest.raises(StudioError, match='damaged'):
        stems.playback_sources(restarted, song)
    assert hashed[-1] == guitar


@pytest.mark.parametrize('url', ['http://replicate.delivery/a', 'https://evil.example/a',
    'https://replicate.delivery.evil/a', 'https://storage.googleapis.com/other/a',
    'https://user:secret@replicate.delivery/a', 'https://replicate.delivery:444/a'])
def test_cloud_audio_download_destinations_are_bounded(url):
    with pytest.raises(StudioError): delivery_url(url)


def test_defaults_and_last_enabled_stem():
    options = mix_options()
    assert options['reference_source'] == 'master'
    assert all(s == {'enabled': True, 'volume': 1} for s in options['stems'].values())
    with pytest.raises(StudioError, match='one stem'):
        mix_options({'stems': {name: {'enabled': False, 'volume': 1} for name in stems.STEMS}})
    options['reference_source'] = 'stems'
    options['stems']['vocals']['enabled'] = False
    assert alignment.settings(options, {'bpm': 120, 'offset_seconds': .2}, 120)['stem_gains'] == [0, 1, 1, 1, 1]


async def test_publish_preserves_approved_timings_master_alignment_and_concurrent_edits(config, fake_engine):
    studio = Studio(config, fake_engine)
    songs = studio.songs
    song, mapping, _ = fixture(studio)
    section = song['arrangement']['sections'][0]
    section['chords'] = [{'chord': 'D', 'bar': 1, 'beat': 1, 'timing_basis': 'transcription',
                          'repair_position': {'start': .2, 'end': .8}}]
    section['lyrics'] = [{'text': 'Retain this approved line', 'repair_position': {'start': .3, 'end': .6}}]
    section['timing_acceptance'] = {lane: {'snapshot': acceptance_snapshot(song, section, lane)} for lane in ('chords', 'lyrics')}
    saved = songs.save({'songs': [song], 'revision': songs.read()['revision']})
    songs.reference.store.import_map(song, mapping)
    alignment.save(songs.reference.store, song, mapping, {'bpm': song['bpm'], 'offset_seconds': .123}, None)
    path = songs.reference.store.map_path(song)
    before = [p.read_bytes() for p in (path, path.with_suffix('.alignment.json'))]
    _, manifest = generation(studio, song)
    original = copy.deepcopy(saved['songs'][0])
    saved['songs'][0]['title'] = 'Concurrent title edit'
    songs.save(saved)
    job = {'song_id': song['id'], 'id': 'a'*32, 'status': 'converting',
           'audio_sha256': manifest['audio_sha256'], 'generation': manifest['generation']}
    await songs.stems.publish(job, manifest)
    updated = songs.saved_song(song['id'])
    assert updated['title'] == 'Concurrent title edit'
    assert updated['arrangement'] == original['arrangement']
    assert all(lane_accepted(updated, updated['arrangement']['sections'][0], lane) for lane in ('chords', 'lyrics'))
    assert [p.read_bytes() for p in (path, path.with_suffix('.alignment.json'))] == before
    history = list(songs.versions._history(songs.document.version_index(), song['id']))
    assert history[0]['kind'] == 'stems' and history[0]['song']['_reference_stems'] == updated['_reference_stems']
    # An older browser saving unchanged timing cannot erase the new association.
    original['title'] = 'Later browser edit'
    songs.save({'songs': [original], 'revision': songs.read()['revision']})
    assert songs.saved_song(song['id'])['_reference_stems'] == updated['_reference_stems']
    assert [p.read_bytes() for p in (path, path.with_suffix('.alignment.json'))] == before


async def test_completed_stems_change_pack_revision_and_have_verified_assets(config, fake_engine):
    studio = Studio(config, fake_engine)
    song, mapping, _ = fixture(studio)
    studio.songs.save({'songs': [song], 'revision': studio.songs.read()['revision']})
    studio.songs.reference.store.import_map(song, mapping)
    packs = Showtime(studio)
    old, _ = await packs.pack(song['id'])
    _, manifest = generation(studio, song)
    job = {'song_id': song['id'], 'id': 'b'*32, 'status': 'converting',
           'audio_sha256': manifest['audio_sha256'], 'generation': manifest['generation']}
    await studio.songs.stems.publish(job, manifest)
    new, paths = await packs.pack(song['id'])
    assert new['version'] == 2 and new['revision'] != old['revision']
    assert new['reference']['anchors'] == old['reference']['anchors']
    pcm = new['reference']['pcm']
    assert pcm['channels'] == 12 and pcm['frames'] == 4800
    assert all(stems.digest(path) == sha for sha, path in paths.items())
    compact, compact_paths = await packs.pack(song['id'], practice_opus.FORMAT)
    assert compact['version'] == 3 and compact['revision'] != new['revision']
    assert compact['stem_generation'] == new['stem_generation']
    assert compact['reference']['anchors'] == new['reference']['anchors']
    assert compact['reference']['asset'] == new['reference']['asset']
    assert all(stems.digest(path) == sha for sha, path in compact_paths.items())
    assert (await packs.pack(song['id']))[0] == new
    root, _ = stems.load(studio.songs.reference.store, studio.songs.saved_song(song['id']), verify=True)
    (root / 'guitar.wav').write_bytes(b'corrupt')
    with pytest.raises(StudioError, match='damaged'):
        stems.load(studio.songs.reference.store, studio.songs.saved_song(song['id']), verify=True)


async def test_reclaimed_pcm_serves_both_pack_formats_and_restores_from_backup(config, fake_engine, tmp_path):
    studio = Studio(config, fake_engine)
    song, mapping, _ = fixture(studio)
    studio.songs.save({'songs': [song], 'revision': studio.songs.read()['revision']})
    studio.songs.reference.store.import_map(song, mapping)
    root, manifest = generation(studio, song)
    stems.ffmpeg('-f', 'lavfi', '-i', 'sine=frequency=523:sample_rate=48000:duration=0.1',
                 '-ac', 2, '-c:a', 'pcm_f32le', root / 'master.wav')
    for name in stems.STEMS:
        shutil.copyfile(root / 'master.wav', root / f'{name}.wav')
    sources = [root / f'{name}.wav' for name in stems.SOURCES]
    manifest['files'] = dict(zip(stems.SOURCES, map(stems.item, sources)))
    manifest['chunks'] = stems.pack_pcm(root, sources, manifest['frames'], 1, lambda: None, lambda *_: None)
    atomic_json(root / 'manifest.json', manifest)
    job = {'song_id': song['id'], 'status': 'converting',
           'audio_sha256': manifest['audio_sha256'], 'generation': manifest['generation']}
    await studio.songs.stems.publish(job, manifest)

    state = config.routing_backup.parent
    selected = {manifest['generation']}
    report = stem_storage.maintain(studio.storage, state, 'report', selected, lambda: None)
    assert report['generations'][0]['binding'] == 'current'
    assert report['generations'][0]['pcm_candidate_bytes'] > 0
    assert not (root / stems.PCM_RECIPE).exists()
    assert (root / 'pcm-0000.pcm').is_file()
    before = (root / 'manifest.json').read_bytes()
    compact = stem_storage.maintain(studio.storage, state, 'apply', selected, lambda: None)
    assert not compact['errors'] and compact['reclaimed_bytes'] > 0
    assert (root / 'manifest.json').read_bytes() == before
    assert not list(root.glob('*.pcm'))
    legacy = tmp_path / 'legacy-release'
    legacy.mkdir()
    with pytest.raises(StudioError, match='Rehydrate'):
        stem_storage.check_legacy_release(studio.storage, legacy)
    song = studio.songs.saved_song(song['id'])
    assert stems.playback_sources(studio.songs.reference.store, song) == (tuple(sources), 4800)

    packs = Showtime(studio)
    opus, paths = await packs.pack(song['id'], practice_opus.FORMAT)
    assert opus['version'] == 3 and opus['reference']['pcm']['frames'] == 4800
    assert all(stems.digest(path) == sha for sha, path in paths.items())
    assert not practice_pcm.cache_path(studio.storage, root).exists()
    pcm, paths = await packs.pack(song['id'])
    assert pcm['version'] == 2 and pcm['reference']['pcm']['chunks'][0]['asset'] == manifest['chunks'][0]['sha256']
    assert all(stems.digest(path) == sha for sha, path in paths.items())

    files, _ = studio.backups.inventory()
    prefix = root.relative_to(studio.storage.root).as_posix() + '/'
    assert prefix + stems.PCM_RECIPE in files
    assert prefix + 'pcm-0000.pcm' not in files
    backup = config.drive / 'test-backup'
    backup.mkdir()
    for name, path in files.items():
        if name.startswith(prefix):
            shutil.copyfile(path, backup / path.name)
    # Rollback rehydrates the original paths using only the backed-up assets.
    practice_pcm.rehydrate(studio.storage, backup, manifest)
    assert practice_pcm.matches(studio.storage, backup, manifest['chunks'][0])
    restored = stem_storage.maintain(studio.storage, state, 'rehydrate', selected, lambda: None)
    assert not restored['errors'] and practice_pcm.matches(studio.storage, root, manifest['chunks'][0])
    stem_storage.check_legacy_release(studio.storage, legacy)


def test_compaction_preserves_pcm_if_rebuilt_checksums_differ(config, fake_engine, monkeypatch):
    studio = Studio(config, fake_engine)
    song, _, _ = fixture(studio)
    root, manifest = generation(studio, song)
    old = (root / 'pcm-0000.pcm').read_bytes()
    monkeypatch.setattr(practice_pcm, 'pack_pcm', lambda *_: [{**manifest['chunks'][0], 'sha256': 'f' * 64}])
    with pytest.raises(StudioError, match='differs'):
        stem_storage.compact(studio.storage, root, manifest, lambda: None)
    assert (root / 'pcm-0000.pcm').read_bytes() == old
    assert not (root / stems.PCM_RECIPE).exists()


def test_failed_job_maintenance_keeps_downloads(config, fake_engine):
    studio = Studio(config, fake_engine)
    song, _, _ = fixture(studio)
    ref = studio.songs.reference.store.retain(song)
    jobs = studio.songs.stems
    job = {'id': 'e' * 32, 'song_id': song['id'], 'status': 'failed', 'prediction_id': 'original-prediction',
           'audio_sha256': ref.name, 'output_format': 'mp3', 'resume_available': True}
    jobs.save(job)
    stage = ref / ('stem-work-' + job['id'])
    stage.mkdir()
    retained = [stage / 'input.wav', *(stage / f'{name}.mp3' for name in stems.CLOUD_SOURCES)]
    for path in retained:
        path.write_bytes(b'retained download')
    scratch = stage / 'original.raw'
    scratch.write_bytes(b'intermediate')
    practice = ref / 'stems' / '.practice-pcm-build-abc12345'
    practice.mkdir(parents=True)
    (practice / 'raw').write_bytes(b'intermediate')
    result = stem_storage.maintain(studio.storage, config.routing_backup.parent, 'apply', set(), lambda: None)
    assert not result['errors']
    assert not scratch.exists()
    assert not practice.exists()
    assert all(path.read_bytes() == b'retained download' for path in retained)
    assert jobs.status(song['id'])['prediction_id'] == 'original-prediction'


def test_practice_opus_preserves_channels_and_exact_frames_across_chunk_boundaries(config, fake_engine):
    studio = Studio(config, fake_engine)
    song, _, _ = fixture(studio)
    root, manifest = generation(studio, song)
    counts = (25241, 8933, 733)
    manifest['chunks'] = []
    start = 0
    for index, frames in enumerate(counts):
        samples = array('h', (round(5000 * math.sin(2 * math.pi * (193 + channel * 71) * frame / stems.RATE))
                              for frame in range(start, start + frames) for channel in range(12)))
        path = root / f'pcm-{index:04}.pcm'
        path.write_bytes(samples.tobytes())
        manifest['chunks'].append(stems.item(path, frames=frames, start_frame=start))
        start += frames
    manifest['frames'] = start
    storage = studio.songs.reference.store.storage
    cache, chunks = practice_opus.chunks(storage, root, manifest, lambda: None)
    assert practice_opus.chunks(storage, root, manifest, lambda: pytest.fail('Expected cached Opus')) == (cache, chunks)
    assert [chunk['frames'] for chunk in chunks] == list(counts)
    assert [chunk['trim_start'] for chunk in chunks] == [0, 5760, 5760]
    assert sum(chunk['bytes'] for chunk in chunks) < sum(chunk['bytes'] for chunk in manifest['chunks']) / 4
    for chunk in chunks:
        data = (cache / chunk['name']).read_bytes()
        position = 24
        for index, size in enumerate(struct.unpack_from('<6I', data)):
            stream = data[position:position + size]
            position += size
            decoded = subprocess.run(['ffmpeg', '-v', 'error', '-f', 'ogg', '-i', 'pipe:0', '-f', 's16le', 'pipe:1'],
                                     input=stream, capture_output=True, check=True).stdout
            assert len(decoded) == chunk['encoded_frames'] * 4
            actual = array('h', decoded)[chunk['trim_start'] * 2:(chunk['trim_start'] + chunk['frames']) * 2]
            for side in range(2):
                expected = [math.sin(2 * math.pi * (193 + (index * 2 + side) * 71) * frame / stems.RATE)
                            for frame in range(chunk['start_frame'], chunk['start_frame'] + chunk['frames'])]
                values = actual[side::2]
                similarity = sum(a * b for a, b in zip(values, expected)) / math.sqrt(
                    sum(a * a for a in values) * sum(b * b for b in expected))
                assert similarity > .94
        assert position == len(data)


async def test_uncertain_submission_is_not_repeated_after_restart(config, fake_engine, monkeypatch):
    jobs = Studio(config, fake_engine).songs.stems
    job = {'song_id': 'song', 'id': 'c'*32, 'status': 'submitting', 'audio_sha256': 'a'*64}
    jobs.save(job)
    monkeypatch.setattr(jobs, 'launch', lambda _: pytest.fail('Must not submit an uncertain prediction twice'))
    await jobs.recover()
    assert jobs.status('song')['status'] == 'uncertain'


async def test_song_history_restores_stem_association_and_cached_readdition_needs_no_paid_call(config, fake_engine):
    studio = Studio(config, fake_engine)
    songs = studio.songs
    song, mapping, _ = fixture(studio)
    songs.save({'songs': [song], 'revision': songs.read()['revision']})
    songs.reference.store.import_map(song, mapping)
    major = songs.versions.command({'action': 'version-major', 'song_id': song['id'], 'revision': songs.read()['revision']})
    _, manifest = generation(studio, song)
    job = {'song_id': song['id'], 'id': 'd'*32, 'status': 'converting',
           'audio_sha256': manifest['audio_sha256'], 'generation': manifest['generation']}
    await songs.stems.publish(job, manifest)
    preview = songs.versions.command({'action': 'version-preview', 'song_id': song['id'], 'version_id': major['id']})
    songs.versions.command({'action': 'version-restore', 'song_id': song['id'], 'version_id': major['id'],
                            'revision': preview['revision'], 'basis': preview['basis']})
    assert not songs.saved_song(song['id']).get('_reference_stems')
    # No cloud connection is configured in this fixture. A ready cache can be
    # explicitly reattached after restoring a pre-stems song version.
    result = await songs.stems.start(song['id'])
    assert result['status'] == 'ready'
    assert songs.saved_song(song['id'])['_reference_stems']['generation'] == manifest['generation']
    inventory, _ = studio.backups.inventory()
    assert any('/stems/' in key and key.endswith('/manifest.json') for key in inventory)


async def test_duplicate_starts_and_explicit_cancel_do_not_submit_twice(config, fake_engine, monkeypatch):
    studio = Studio(config, fake_engine)
    song, _, _ = fixture(studio)
    studio.songs.save({'songs': [song], 'revision': studio.songs.read()['revision']})
    studio.songs.reference.store.retain(song)
    jobs = studio.songs.stems
    launched = []
    monkeypatch.setattr('studio.provider_credentials.runtime_token', lambda _: 'fixture-key')
    monkeypatch.setattr(jobs, 'launch', lambda job: launched.append(job['id']))
    first = await jobs.start(song['id'])
    second = await jobs.start(song['id'], retry=True)
    assert first['id'] == second['id'] and launched == [first['id']]
    assert (await jobs.cancel(song['id']))['status'] == 'cancelled'
    assert studio.songs.saved_song(song['id']).get('_reference_stems') is None


@pytest.mark.parametrize('conversion_error', [None, 409, 422])
async def test_completed_download_recovery_never_queries_expired_provider_outputs(config, fake_engine, monkeypatch,
                                                                                 conversion_error):
    from unittest.mock import AsyncMock
    studio = Studio(config, fake_engine)
    song, _, folder = fixture(studio)
    studio.songs.save({'songs': [song], 'revision': studio.songs.read()['revision']})
    folder = studio.songs.reference.store.retain(song)
    jobs = studio.songs.stems
    job = {'id': 'f'*32, 'song_id': song['id'], 'status': 'converting', 'prediction_id': 'savedprediction',
           'generation': 'a'*64, 'audio_sha256': studio.songs.reference.store.asset(song)[1]['audio_sha256']}
    jobs.save(job)
    stage = folder / ('stem-work-' + job['id']); stage.mkdir()
    for name in ('input', 'vocals', 'guitar', 'bass', 'drums', 'piano', 'other'):
        (stage / (name + '.wav')).write_bytes(b'completed download')
    async def finish(job, *_):
        if conversion_error:
            raise StudioError('Local conversion failed.', conversion_error)
        jobs.save(job, status='ready')
    monkeypatch.setattr(jobs, 'finish', AsyncMock(side_effect=finish))
    monkeypatch.setattr(jobs, 'client', lambda: pytest.fail('Completed downloads must not require cloud access'))
    await jobs.run(job)
    saved = jobs.status(song['id'])
    if conversion_error:
        assert saved['status'] == 'failed'
        assert saved['resume_available'] is (conversion_error == 409)
        assert (stage / 'input.wav').is_file()
    else:
        assert saved['status'] == 'ready'


@pytest.mark.parametrize('output_format', [None, 'mp3'])
async def test_interrupted_download_reports_progress_and_resumes_existing_prediction(config, fake_engine, monkeypatch, output_format):
    studio = Studio(config, fake_engine)
    song, _, _ = fixture(studio)
    studio.songs.save({'songs': [song], 'revision': studio.songs.read()['revision']})
    folder = studio.songs.reference.store.retain(song)
    jobs = studio.songs.stems
    job = {'id': 'b'*32, 'song_id': song['id'], 'status': 'running', 'prediction_id': 'existing-prediction',
           'generation': 'a'*64, 'audio_sha256': studio.songs.reference.store.asset(song)[1]['audio_sha256']}
    if output_format:
        job['output_format'] = output_format
    jobs.save(job)
    stage = folder / ('stem-work-' + job['id'])
    stage.mkdir()
    (stage / 'input.wav').write_bytes(b'prepared reference')
    downloads = []
    predictions = []

    class Response:
        status = 200

        def __init__(self, source):
            self.source = source
            self.content = self

        async def iter_chunked(self, _):
            yield b'wave data'
            if self.source == 'guitar' and downloads.count('guitar') == 1:
                raise TimeoutError()

    class DownloadSession:
        def get(self, url, *, allow_redirects):
            source = url.rsplit('/', 1)[1]
            assert not allow_redirects
            progress = jobs.status(song['id'])['progress']
            assert progress['source'] == source
            assert progress['completed'] == stems.CLOUD_SOURCES.index(source)
            downloads.append(source)
            return nullcontext(Response(source))

    def download_client(*, timeout, trust_env):
        assert not trust_env and timeout.sock_read == 30
        return nullcontext(DownloadSession())

    async def request(_, method, path):
        assert method == 'GET' and path == '/predictions/existing-prediction'
        predictions.append(path)
        return {'status': 'succeeded', 'metrics': {'predict_time': None}, 'output': {
            name: 'https://replicate.delivery/' + name for name in stems.CLOUD_SOURCES}}

    async def finish(job, *_):
        suffix = '.' + (output_format or 'wav')
        assert all((stage / (name + suffix)).read_bytes() == b'wave data' for name in stems.CLOUD_SOURCES)
        jobs.save(job, status='ready')

    monkeypatch.setattr(jobs, 'client', nullcontext)
    monkeypatch.setattr(jobs, 'request', request)
    monkeypatch.setattr('studio.stem_jobs.aiohttp.ClientSession', download_client)
    monkeypatch.setattr(jobs, 'finish', finish)
    await jobs.run(job)
    failed = jobs.status(song['id'])
    assert failed['status'] == 'failed' and failed['resume_available']
    assert failed['progress']['completed'] == 1 and 'timed out' in failed['message']
    with pytest.raises(StudioError, match='Resume the existing'):
        await jobs.start(song['id'], retry=True)
    with pytest.raises(StudioError, match='no longer matches'):
        await jobs.start(song['id'], retry=True, resume_id='c'*32)
    with pytest.raises(StudioError, match='original cloud output format'):
        await jobs.start(song['id'], retry=True, resume_id=job['id'], output_format='wav' if output_format else 'mp3')
    resumed = await jobs.start(song['id'], retry=True, resume_id=job['id'])
    assert resumed['id'] == job['id'] and resumed['prediction_id'] == job['prediction_id']
    await jobs.tasks[song['id']]
    assert jobs.status(song['id'])['status'] == 'ready'
    assert downloads == ['vocals', 'guitar', *stems.CLOUD_SOURCES[1:]]
    assert len(predictions) == 2


async def test_publication_uses_actual_generation_without_overwriting_history(config, fake_engine, monkeypatch, tmp_path):
    studio = Studio(config, fake_engine)
    song, _, folder = fixture(studio)
    studio.songs.save({'songs': [song], 'revision': studio.songs.read()['revision']})
    root, manifest = generation(studio, song)
    folder = studio.songs.reference.store.asset(song)[0]
    before = {p.name: p.read_bytes() for p in root.iterdir()}
    output = tmp_path / 'new-assets'; output.mkdir()
    jobs = studio.songs.stems
    job = {'id': 'e'*32, 'song_id': song['id'], 'status': 'converting', 'generation': 'f'*64,
           'audio_sha256': manifest['audio_sha256']}
    jobs.save(job)
    monkeypatch.setattr(stems, 'assemble', lambda *_: (output, manifest))
    await jobs.finish(job, tmp_path, folder / 'stems' / job['generation'])
    assert jobs.status(song['id'])['generation'] == manifest['generation']
    assert {p.name: p.read_bytes() for p in root.iterdir()} == before


async def test_low_space_fails_before_any_cloud_submission(config, fake_engine, monkeypatch):
    studio = Studio(config, fake_engine)
    song, _, _ = fixture(studio)
    studio.songs.save({'songs': [song], 'revision': studio.songs.read()['revision']})
    jobs = studio.songs.stems
    job = {'id': '9'*32, 'song_id': song['id'], 'status': 'queued', 'generation': 'f'*64,
           'audio_sha256': studio.songs.reference.store.asset(song)[1]['audio_sha256']}
    jobs.save(job)
    def full(*_): raise StudioError('Insufficient free space')
    monkeypatch.setattr(studio.storage, 'check', full)
    monkeypatch.setattr(jobs, 'client', lambda: pytest.fail('No cloud submission is allowed without disk reserve'))
    await jobs.run(job)
    assert jobs.status(song['id'])['status'] == 'failed'
    assert 'space' in jobs.status(song['id'])['message']


def test_prepare_upload_bounds_size_and_preserves_the_reference_timeline(tmp_path, monkeypatch):
    rate, frames = 44100, 18041
    raw = tmp_path / 'source.raw'
    values = array('f', (math.sin(2 * math.pi * frequency * frame / rate) * .3
                         for frame in range(frames) for frequency in (197, 341)))
    raw.write_bytes(values.tobytes())
    source = tmp_path / 'source.wav'
    stems.ffmpeg('-f', 'f32le', '-ar', rate, '-ac', 2, '-i', raw, '-c:a', 'pcm_f32le', source)
    stage = tmp_path / 'stage'
    stage.mkdir()
    master = stems.prepare_upload(source, stage)
    assert master.name == 'input.wav'
    original = master.read_bytes()

    monkeypatch.setattr(stems, 'UPLOAD_LIMIT_BYTES', master.stat().st_size - 1)
    upload = stems.prepare_upload(source, stage)
    assert upload.name == 'upload.flac' and upload.stat().st_size <= stems.UPLOAD_LIMIT_BYTES
    assert master.read_bytes() == original
    recovered = tmp_path / 'decoded.raw'
    stems.ffmpeg('-i', upload, '-f', 'f32le', recovered)
    with recovered.open('rb') as stream:
        decoded = stems.floats(stream, frames * 2 + 1)
    assert len(decoded) == frames * 2
    assert max(abs(a * stems.INPUT_ATTENUATION - b) for a, b in zip(values, decoded)) <= 2 ** -23

    monkeypatch.setattr(stems, 'UPLOAD_LIMIT_BYTES', 1)
    with pytest.raises(StudioError, match='even as FLAC. No paid split was created') as error:
        stems.prepare_upload(source, stage)
    assert error.value.status == 413


async def test_upload_413_stops_before_prediction_creation(config, fake_engine, monkeypatch):
    from contextlib import asynccontextmanager

    studio = Studio(config, fake_engine)
    song, _, _ = fixture(studio)
    studio.songs.save({'songs': [song], 'revision': studio.songs.read()['revision']})
    jobs = studio.songs.stems
    source = studio.songs.reference.store.asset(song)[1]
    job = {'id': '7'*32, 'song_id': song['id'], 'status': 'queued', 'generation': 'a'*64,
           'audio_sha256': source['audio_sha256']}
    jobs.save(job)
    calls = []

    class Rejected:
        status = 413

        @property
        def content(self):
            return self

        async def iter_chunked(self, _):
            yield b'oversized input'

    class Session:
        @asynccontextmanager
        async def request(self, method, url, **kwargs):
            calls.append((method, url))
            yield Rejected()

    @asynccontextmanager
    async def client():
        yield Session()

    def prepare(_, stage, checkpoint):
        upload = stage / 'upload.flac'
        upload.write_bytes(b'fixture upload')
        return upload

    monkeypatch.setattr(jobs, 'client', client)
    monkeypatch.setattr(stems, 'prepare_upload', prepare)
    await jobs.run(job)
    result = jobs.status(song['id'])
    assert calls == [('POST', 'https://api.replicate.com/v1/files')]
    assert result['status'] == 'failed' and 'prediction_id' not in result
    assert result['upload_format'] == 'flac' and result['upload_bytes'] == len(b'fixture upload')
    assert 'No paid split was created' in result['message']


async def test_mp3_split_persists_settings_before_cloud_submission(config, fake_engine, monkeypatch):
    studio = Studio(config, fake_engine)
    song, _, _ = fixture(studio)
    studio.songs.save({'songs': [song], 'revision': studio.songs.read()['revision']})
    studio.songs.reference.store.retain(song)
    jobs = studio.songs.stems
    submissions = []

    def prepare(_, stage, checkpoint):
        checkpoint()
        path = stage / 'input.wav'
        path.write_bytes(b'prepared reference')
        return path

    async def request(_, method, path, **payload):
        if (method, path) == ('POST', '/files'):
            return {'urls': {'get': 'https://replicate.delivery/input.wav'}}
        if (method, path) == ('POST', '/predictions'):
            saved = jobs.status(song['id'])
            assert saved['status'] == 'submitting' and saved['output_format'] == 'mp3'
            submissions.append(payload['json'])
            return {'id': 'mp3-prediction'}
        assert (method, path) == ('GET', '/predictions/mp3-prediction')
        return {'status': 'failed'}

    monkeypatch.setattr('studio.provider_credentials.runtime_token', lambda _: 'test')
    monkeypatch.setattr(stems, 'prepare_upload', prepare)
    monkeypatch.setattr(jobs, 'client', nullcontext)
    monkeypatch.setattr(jobs, 'request', request)
    started = await jobs.start(song['id'], output_format='mp3')
    await jobs.tasks[song['id']]
    assert started['generation'] == stems.generation_key(started['audio_sha256'], 'mp3')
    assert started['generation'] != stems.generation_key(started['audio_sha256'])
    assert submissions == [{'version': stems.VERSION, 'input': {
        **stems.separation_settings('mp3'), 'audio': 'https://replicate.delivery/input.wav'}}]
    result = jobs.status(song['id'])
    assert result['output_format'] == 'mp3' and result['prediction_id'] == 'mp3-prediction'


def test_assemble_preserves_frames_combines_piano_and_restores_common_gain(tmp_path):
    if not __import__('shutil').which('ffmpeg'): pytest.skip('FFmpeg required')
    rate, frames = 44100, 4410
    values = array('f', (math.sin(2*math.pi*220*(i//2)/rate) * .01 for i in range(frames*2)))
    raw = tmp_path / 'tone.raw'
    raw.write_bytes(values.tobytes())
    for name in ('input', 'vocals', 'guitar', 'bass', 'drums', 'piano', 'other'):
        scale = 1 if name == 'input' else 1/6
        stems.ffmpeg('-f', 'f32le', '-ar', rate, '-ac', 2, '-i', raw, '-af', f'volume={scale}',
                     '-c:a', 'pcm_f32le', tmp_path / (name + '.wav'))
    root, result = stems.assemble(tmp_path, 'a'*64)
    assert result['frames'] == 4800 and result['alignment_correlation'] > .999
    assert result['provider_peak'] < .002
    assert result['chunks'][0]['bytes'] == 4800 * 24
    assert not list(root.glob('*.pcm'))
    from types import SimpleNamespace
    retained = tmp_path / 'retained'
    destination = retained / 'stems' / result['generation']
    destination.parent.mkdir(parents=True)
    root.rename(destination)
    store = SimpleNamespace(asset=lambda _: (retained, {'audio_sha256': 'a'*64}),
        storage=SimpleNamespace(safe=lambda p: p, check=lambda _: None, config=SimpleNamespace(reserve_bytes=0)))
    with practice_pcm.pcm_directory(store.storage, destination, result, lambda: None) as pcm_root:
        pcm = array('h')
        pcm.frombytes((pcm_root / result['chunks'][0]['name']).read_bytes())
        # Other contains piano plus Other. The other individual sources use equal levels.
        assert abs(pcm[100*12+10] - pcm[100*12+2]*2) <= 2
    bound = {'_reference_stems': {'audio_sha256': 'a'*64, 'generation': result['generation']}}
    for rate, count in ((48000, 4800), (44100, 4410)):
        path, actual = stems.playback(store, bound, rate)
        assert path.is_file() and actual == count
    with (tmp_path / 'vocals.wav').open('ab') as stream: stream.write(b'ignored WAV trailer')
    stems.ffmpeg('-i', tmp_path / 'vocals.wav', '-t', .05, '-c:a', 'pcm_f32le', tmp_path / 'short.wav')
    (tmp_path / 'short.wav').replace(tmp_path / 'vocals.wav')
    with pytest.raises(StudioError, match='frame count'): stems.assemble(tmp_path, 'a'*64)


def test_ffmpeg_pcm_packing_preserves_stereo_order_and_exact_chunk_boundaries(tmp_path):
    chunk_frames = stems.CHUNK_SECONDS * stems.RATE
    frames = chunk_frames + 17
    positions = (0, chunk_frames - 1, chunk_frames, frames - 1)
    expected = array('h', [0]) * (frames * 12)
    sources = []
    raw = tmp_path / 'input.raw'
    for index, name in enumerate(stems.SOURCES):
        values = array('f', [0]) * (frames * 2)
        for frame, value in zip(positions, (1., -1., (index + 1) / 8, (index - 6) / 8)):
            values[frame * 2 + index % 2] = value
            expected[frame * 12 + index * 2 + index % 2] = round(value / 2 * 32767)
        raw.write_bytes(values.tobytes())
        path = tmp_path / (name + '.wav')
        stems.ffmpeg('-f', 'f32le', '-ar', stems.RATE, '-ac', 2, '-i', raw, '-c:a', 'pcm_f32le', path)
        sources.append(path)
    output = tmp_path / 'generation'
    output.mkdir()
    progress = []
    chunks = stems.pack_pcm(output, sources, frames, 2., lambda: None,
                            lambda _, step: progress.append(step['completed']))
    assert [(chunk['start_frame'], chunk['frames']) for chunk in chunks] == [(0, chunk_frames), (chunk_frames, 17)]
    assert progress == [0, 1, 2]
    assert b''.join((output / chunk['name']).read_bytes() for chunk in chunks) == expected.tobytes()
    assert all(stems.item(output / chunk['name'])['sha256'] == chunk['sha256'] for chunk in chunks)
    with pytest.raises(StudioError, match='frame count'):
        stems.pack_pcm(output, sources, frames + 1, 2., lambda: None, lambda *_: None)
    assert not list(tmp_path.glob('stem-pcm-*'))


def test_interrupted_ffmpeg_pack_cleans_its_temporary_segments(tmp_path, monkeypatch):
    output = tmp_path / 'generation'
    output.mkdir()

    def interrupted(*args, checkpoint):
        Path(args[-1].replace('%04d', '0000')).write_bytes(b'partial')
        checkpoint()

    def cancel():
        raise InterruptedError()

    monkeypatch.setattr(stems, 'ffmpeg', interrupted)
    with pytest.raises(InterruptedError):
        stems.pack_pcm(output, stems.SOURCES, 10, 1., cancel, lambda *_: None)
    assert list(tmp_path.iterdir()) == [output]
    assert not list(output.iterdir())


@pytest.mark.parametrize('gapless_tag', [0, 1])
def test_mp3_cloud_stems_normalize_to_wav_and_keep_reference_alignment(tmp_path, gapless_tag):
    rate = stems.INPUT_RATE
    frames = 44117
    raw = tmp_path / 'master.raw'
    values = array('f', (.09 * math.sin(2 * math.pi * (220 + i / 100) * i / rate)
                         for i in range(frames) for _ in range(2)))
    raw.write_bytes(values.tobytes())
    args = ('-f', 'f32le', '-ar', rate, '-ac', 2, '-i', raw)
    stems.ffmpeg(*args, '-c:a', 'pcm_f32le', tmp_path / 'input.wav')
    stem = tmp_path / 'stem.mp3'
    stems.ffmpeg(*args, '-af', 'volume=0.1666666667', '-c:a', 'libmp3lame', '-b:a', '320k',
                 '-write_xing', gapless_tag, stem)
    for name in stems.CLOUD_SOURCES:
        (tmp_path / (name + '.mp3')).write_bytes(stem.read_bytes())
    root, result = stems.assemble(tmp_path, 'a' * 64, output_format='mp3')
    assert result['frames'] == math.ceil(frames * stems.RATE / rate)
    assert result['alignment_correlation'] > .99
    assert result['settings']['output_format'] == 'mp3'
    assert result['separation_key'] != stems.generation_key('a' * 64)
    assert {entry['name'] for entry in result['files'].values()} == {name + '.wav' for name in stems.SOURCES}
    assert all((root / item['name']).is_file() for item in result['files'].values())
    assert result['chunks'][0]['bytes'] == result['frames'] * 24
    stems.ffmpeg(*args, '-t', .2, '-c:a', 'libmp3lame', tmp_path / 'bass.mp3')
    with pytest.raises(StudioError, match='frame count'):
        stems.assemble(tmp_path, 'a' * 64, output_format='mp3')


@pytest.mark.parametrize('direct', [False, True])
async def test_native_float_sources_switch_without_reset_and_seek_together(config, native_process, tmp_path, direct):
    rate, frames = 48000, 48000
    raw, path = tmp_path / 'sources.raw', tmp_path / 'sources.wav'
    values = array('f')
    for i in range(frames):
        value = math.sin(i * 2 * math.pi * 220 / rate) * .1
        values.extend([value, value] + [value / 5] * 10)
    padding = 0
    if direct:
        tracks = []
        padding = 46719
        for index in range(6):
            stereo = array('f', [0]) * (frames * 2)
            stereo[::2] = values[index * 2::12]
            stereo[1::2] = values[index * 2 + 1::12]
            raw.write_bytes(stereo.tobytes())
            wave_path = tmp_path / f'source-{index}.wav'
            stems.ffmpeg('-f', 'f32le', '-ar', rate, '-ac', 2, '-i', raw, '-c:a', 'pcm_f32le', wave_path)
            tracks.append({'path': str(wave_path), 'outputs': [index * 2 + 1, index * 2 + 2]})
    else:
        raw.write_bytes(values.tobytes())
        stems.ffmpeg('-f', 'f32le', '-ar', rate, '-ac', 12, '-i', raw, '-c:a', 'pcm_f32le', path)
        tracks = [{'path': str(path), 'outputs': list(range(1, 13))}]
    engine = Engine(config.socket)
    options = mix_options({'click': False})
    settings = alignment.settings(options, {'bpm': 120, 'offset_seconds': 0}, 120)
    shift = padding / rate
    plan = {'stem_sources': True, 'anchors': [{'seconds': shift + .1, 'beat': 1}, {'seconds': shift + .8, 'beat': 2}], 'cues': []}
    result = await engine.call('play', rate=rate, frames=frames + padding, reference=True,
        reference_plan=plan, reference_settings=settings, tracks=tracks, reference_padding_frames=padding)
    assert result['reference_stems']
    await asyncio.sleep(.06)
    before = await engine.call('status')
    if direct:
        assert 0 < before['reference_frame'] < padding
        assert before['meters'][16:18] == [0, 0]
    for i in range(10):
        settings['stem_mode'] = i % 2 == 0
        settings['stem_gains'] = [0, 1, 0, 0, 0]
        result = await engine.call('reference-update', settings=settings)
        assert result['reference_epoch'] == before['reference_epoch']
        assert result['reference_frame'] >= before['reference_frame']
    await engine.call('pause')
    await asyncio.sleep(.03)
    await engine.call('seek', seconds=shift + .5)
    for _ in range(100):
        result = await engine.call('status')
        if not result['reference_pending']: break
        await asyncio.sleep(.005)
    assert result['reference_frame'] == padding + 24000
    await engine.call('resume')
    await asyncio.sleep(.06)
    resumed = await engine.call('status')
    assert resumed['reference_frame'] > padding + 24000
    assert resumed['meters'][16] > 0
    await engine.call('stop')
