"""Run with the member-menu release on PYTHONPATH. All song and archive data is synthetic."""
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from studio.edits import digest
from studio.playback_words import WordArchives, playback_arrangement
from studio.practice_opus import FORMAT
from studio.showtime import Showtime
from studio.song_reference_store import ReferenceStore, structure


class CatalogueReceipts(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.archives = WordArchives(self.root)
        store = ReferenceStore(SimpleNamespace(root=self.root, safe=lambda path: path), self.root)
        self.audio = b'synthetic reference'
        self.sha = hashlib.sha256(self.audio).hexdigest()
        self.song = {
            'id': 'one', 'title': 'Test', 'meter': '4/4', 'bpm': 120,
            'audio_quality': {'source_manifest': {'audio_sha256': self.sha, 'decoded_duration_seconds': 4}},
            'arrangement': {'sections': [{'id': 'verse', 'name': 'Verse', 'bars': 1,
                'lyrics': [{'text': 'Hello', 'start_seconds': 0, 'start_bar': 1, 'start_beat': 1}]}], 'cues': []},
        }
        self.saved = {'one': self.song}
        self.map_path = store.map_path(self.song)
        self.map_path.parent.mkdir(parents=True)
        self.ref_path = self.map_path.parent / 'reference.webm'
        self.ref_path.write_bytes(self.audio)
        self.map_path.write_text(json.dumps({'audio_sha256': self.sha, 'structure_sha256': structure(self.song),
            'anchors': [{'section_id': 'verse', 'bar': 1, 'beat': i + 1, 'seconds': i * .5} for i in range(4)]}))
        self.job = self.root / 'song-cloud-jobs' / 'first'
        (self.job / 'reference').mkdir(parents=True)
        (self.job / 'reference/reference-manifest.json').write_text(json.dumps({'audio_sha256': self.sha}))
        self.index = self.job / 'music-lyric-words.json'
        self.write_index(.2)
        self.songs = SimpleNamespace(
            word_archives=self.archives, reference=SimpleNamespace(store=store),
            saved_song=lambda identifier: copy.deepcopy(self.saved[identifier]),
            showtime_sources=lambda relevant: copy.deepcopy(list(self.saved.values())),
            playback_arrangement=lambda song: playback_arrangement(song, store, self.archives),
            speech=SimpleNamespace(prepare=lambda *_: ({}, [])))
        self.show = Showtime(SimpleNamespace(songs=self.songs, state='idle',
                             config=SimpleNamespace(sample_rate=48000, routing_backup=self.root / 'routing')))

    def write_index(self, end):
        self.index.write_text(json.dumps({'audio_sha256': self.sha, 'lines': [
            {'text': 'Hello', 'word_timings': [{'text': 'Hello', 'start': 0, 'end': end}]}]}))

    async def pack(self):
        manifest, _ = await self.show.pack('one', FORMAT)
        return manifest

    def revision(self, fmt=FORMAT):
        return self.show.catalogue(fmt)['songs'][0].get('pack_revision')

    async def test_warm_catalogue_skips_projection_including_after_manifest_eviction(self):
        self.assertIsNone(self.revision())
        pack = await self.pack()
        self.assertEqual(pack['song']['arrangement']['sections'][0]['lyrics'][0]['word_timings'][0]['end_seconds'], .2)
        self.show.packs.clear()
        with patch.object(self.songs, 'playback_arrangement', side_effect=AssertionError('warm catalogue projected a song')):
            self.assertEqual(self.revision(), pack['revision'])
            self.assertIsNone(self.revision(None))

    async def test_archive_replacement_even_with_preserved_size_and_mtime(self):
        old = await self.pack()
        original = self.index.stat()
        replacement = self.job / 'new-index'
        replacement.write_text(self.index.read_text().replace('0.2', '0.4'))
        os.utime(replacement, ns=(original.st_atime_ns, original.st_mtime_ns))
        replacement.replace(self.index)
        self.assertIsNone(self.revision())
        new = await self.pack()
        self.assertEqual(new['song']['arrangement']['sections'][0]['lyrics'][0]['word_timings'][0]['end_seconds'], .4)
        self.assertNotEqual(new['revision'], old['revision'])
        self.assertEqual(self.revision(), new['revision'])

    async def test_saved_research_evidence_invalidates_even_if_manifest_is_identical(self):
        old = await self.pack()
        self.song['audio_quality']['beat_anchors'] = {'boundaries': [0, 1]}
        self.assertIsNone(self.revision())
        self.assertEqual((await self.pack())['revision'], old['revision'])
        self.assertEqual(self.revision(), old['revision'])

    async def test_projection_race_suppresses_receipt_until_stable_cache_hit(self):
        old = await self.pack()
        project = self.songs.playback_arrangement
        def change_after_read(song):
            value = project(song)
            self.write_index(.2)  # Same manifest content, but a different observation of the inputs.
            return value
        with patch.object(self.songs, 'playback_arrangement', side_effect=change_after_read):
            self.assertEqual((await self.pack())['revision'], old['revision'])
        self.assertIsNone(self.revision())
        with patch.object(self.show, 'build_pack', side_effect=AssertionError('rebuilt identical pack')):
            self.assertEqual((await self.pack())['revision'], old['revision'])
        self.assertEqual(self.revision(), old['revision'])

    async def test_each_reference_input_invalidates(self):
        for path in (self.map_path, self.map_path.with_suffix('.alignment.json'), self.ref_path):
            with self.subTest(path=path.name):
                old = await self.pack()
                self.assertEqual(self.revision(), old['revision'])
                if path.exists():
                    content = path.read_bytes()
                    before = path.stat()
                    replacement = path.with_name('replacement')
                    replacement.write_bytes(content)
                    os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
                    replacement.replace(path)
                else:
                    path.write_text('{}')
                self.assertIsNone(self.revision())

    async def test_archive_inputs_appearing_and_disappearing_omit_receipts(self):
        section = self.root / 'timing-repairs' / 'job' / digest('verse')
        section.mkdir(parents=True)
        (section / 'decisions.json').write_text('{}')
        for path in (self.job / 'music-reviewed-lyrics.json', self.job / 'music-cue-alignment.json',
                     self.job / 'music-lyric-independent-repair.json', self.job / 'music-playability-evidence.json',
                     self.job / 'music-cloud-measurements.json', section.parent / 'job.json',
                     section / 'section-0.json', section / 'section-1.json', section / 'phrase-0-False-0.json'):
            with self.subTest(path=path.name):
                await self.pack()
                path.write_text('{}')
                self.assertIsNone(self.revision())
                await self.pack()
                path.unlink()
                self.assertIsNone(self.revision())

    async def test_archive_order_preserves_word_ties_and_invalidates_receipts_when_it_changes(self):
        first_manifest = self.job / 'reference/reference-manifest.json'
        second = self.job.with_name('second')
        second_manifest = second / 'reference/reference-manifest.json'
        second_manifest.parent.mkdir(parents=True)
        second_manifest.write_bytes(first_manifest.read_bytes())
        (second / self.index.name).write_text(self.index.read_text().replace('0.2', '0.4'))
        order = [second_manifest, first_manifest]
        glob = Path.glob
        def enumerate_jobs(directory, pattern, *args, **kwargs):
            if directory.name == 'song-cloud-jobs':
                return iter(order)
            return glob(directory, pattern, *args, **kwargs)
        with patch.object(Path, 'glob', enumerate_jobs):
            old = await self.pack()
            self.assertEqual(old['song']['arrangement']['sections'][0]['lyrics'][0]['word_timings'][0]['end_seconds'], .4)
            self.assertEqual(self.revision(), old['revision'])
            order.reverse()
            self.assertIsNone(self.revision())
            new = await self.pack()
            self.assertEqual(new['song']['arrangement']['sections'][0]['lyrics'][0]['word_timings'][0]['end_seconds'], .2)
            self.assertNotEqual(new['revision'], old['revision'])
            self.assertEqual(self.revision(), new['revision'])

    async def test_warm_catalogue_shares_one_archive_scan_across_songs(self):
        self.saved['two'] = {**self.song, 'id': 'two'}
        one = await self.pack()
        two, _ = await self.show.pack('two', FORMAT)
        with patch.object(self.archives, 'revision', wraps=self.archives.revision) as scans:
            rows = self.show.catalogue(FORMAT)['songs']
            self.assertEqual([row['pack_revision'] for row in rows], [one['revision'], two['revision']])
            self.assertEqual(scans.call_count, 1)

    async def test_unreadable_archive_snapshot_omits_receipt_and_retry_reuses_manifest(self):
        old = await self.pack()
        with patch.object(self.archives, 'revision', return_value=None):
            self.assertIsNone(self.revision())
            self.assertEqual((await self.pack())['revision'], old['revision'])
        self.assertIsNone(self.revision())
        with patch.object(self.show, 'build_pack', side_effect=AssertionError('rebuilt identical pack')):
            self.assertEqual((await self.pack())['revision'], old['revision'])
        self.assertEqual(self.revision(), old['revision'])

    async def test_asset_request_uses_existing_manifest_without_projecting(self):
        old = await self.pack()
        with patch.object(self.songs, 'playback_arrangement', side_effect=AssertionError('asset projected a song')):
            asset_pack, _ = await self.show.pack('one', FORMAT, asset_request=True)
        self.assertEqual(asset_pack['revision'], old['revision'])


if __name__ == '__main__':
    unittest.main()
