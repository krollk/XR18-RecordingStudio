"""Durable Replicate separation controller. Paid submissions are never retried."""
import asyncio
import contextlib
import copy
import hashlib
import json
import math
import os
import re
from pathlib import Path
import shutil
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4

import aiohttp

from . import reference_stems as audio
from .storage import StudioError, atomic_json, utcnow, sync_dir

PENDING = {'queued', 'preparing', 'submitting', 'running', 'downloading', 'converting'}
DEADLINE = 900
RATE_USD = .000225  # T4 public rate, verified 18 November 2026.


def delivery_url(url):
    parsed = urlsplit(url)
    host = parsed.hostname or ''
    if (parsed.scheme != 'https' or parsed.username or parsed.password or parsed.port not in (None, 443)
            or not (host == 'replicate.delivery' or host.endswith('.replicate.delivery')
                    or host == 'storage.googleapis.com' and parsed.path.startswith('/replicate-files/'))):
        raise StudioError('Unrecognised cloud audio download destination.', 502)
    return url


class StemJobs:
    def __init__(self, songs):
        self.songs = songs
        self.studio = songs.studio
        self.store = songs.reference.store
        self.root = self.store.state / 'reference-stem-jobs'
        self.tasks = {}
        self.lock = asyncio.Lock()
        self.stopping = threading.Event()

    def path(self, song_id):
        if not isinstance(song_id, str) or not 1 <= len(song_id) <= 240:
            raise StudioError('Choose a saved song.', 400)
        return self.root / (hashlib.sha256(song_id.encode()).hexdigest() + '.json')

    def status(self, song_id):
        path = self.path(song_id)
        return json.loads(path.read_text()) if path.is_file() else None

    def save(self, job, **values):
        previous = self.status(job['song_id'])
        if previous and previous.get('id') == job['id'] and previous.get('cancel_requested'):
            job['cancel_requested'] = True
        job.update(values, updated_at=utcnow())
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        atomic_json(self.path(job['song_id']), job)
        return copy.deepcopy(job)

    def launch(self, job):
        self.tasks[job['song_id']] = asyncio.create_task(self.run(job))

    async def recover(self):
        if self.root.is_dir():
            for path in self.root.glob('*.json'):
                if not re.fullmatch('[a-f0-9]{64}\\.json', path.name):
                    continue
                try:
                    job = json.loads(path.read_text())
                except (OSError, ValueError):
                    continue  # Damaged state must not prevent recorder startup.
                if job.get('status') in PENDING:
                    if job['status'] == 'submitting' and not job.get('prediction_id'):
                        self.save(job, status='uncertain', message='The submission reply was lost. Check Replicate before an explicit retry; it may have incurred a charge.')
                    else:
                        self.launch(job)

    async def start(self, song_id, retry=False):
        async with self.lock:
            song = self.songs.saved_song(song_id)
            folder, source = self.store.asset(song)
            if not (folder / 'reference.webm').is_file() or audio.digest(folder / 'reference.webm') != source['audio_sha256']:
                raise StudioError('Retain the exact reference recording before splitting.', 422)
            current = self.status(song_id)
            if current and current['audio_sha256'] == source['audio_sha256']:
                if current['status'] == 'ready':
                    probe = {**song, '_reference_stems': {k: current[k] for k in ('audio_sha256', 'generation')}}
                    try:
                        retained = await asyncio.to_thread(audio.load, self.store, probe, verify=True)
                    except StudioError:
                        retained = None
                    if retained:
                        return await self.publish(current, retained[1])
                    if not retry:
                        return current
                if current['status'] in PENDING:
                    return current
                if not retry:
                    return current
            if any(not task.done() for task in self.tasks.values()):
                raise StudioError('Another reference split is already running.', 409)
            from .provider_credentials import runtime_token
            runtime_token('replicate')  # Preflight before publishing any job.
            job = {'id': uuid4().hex, 'song_id': song_id, 'audio_sha256': source['audio_sha256'],
                   'generation': audio.generation_key(source['audio_sha256']), 'status': 'queued',
                   'created_at': utcnow(), 'message': 'Waiting for Studio to be idle.',
                   'budget_target_usd': .25, 'rate_usd_per_second': RATE_USD, 'deadline_seconds': DEADLINE}
            self.save(job)
            self.launch(job)
            return job

    async def cancel(self, song_id):
        async with self.lock:
            job = self.status(song_id)
            if not job or job['status'] not in PENDING | {'uncertain'}:
                return job
            self.save(job, cancel_requested=True)
            # The worker checks this flag while converting and waiting. Persist
            # provider cancellation before stopping a controller task.
            if job.get('prediction_id'):
                async with self.client() as session:
                    await self.request(session, 'POST', '/predictions/' + job['prediction_id'] + '/cancel')
            task = self.tasks.get(song_id)
            if task:
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            return self.save(job, status='cancelled', message='Split cancelled. Existing reference and stems are unchanged.')

    def client(self):
        from .provider_credentials import runtime_token
        return aiohttp.ClientSession(headers={'Authorization': 'Bearer ' + runtime_token('replicate')},
            timeout=aiohttp.ClientTimeout(total=180, connect=15), trust_env=False)

    async def request(self, session, method, path, **kwargs):
        async with session.request(method, 'https://api.replicate.com/v1' + path,
                                   allow_redirects=False, **kwargs) as response:
            raw = bytearray()
            async for block in response.content.iter_chunked(16384):
                raw.extend(block)
                if len(raw) > 4 * 1024 * 1024:
                    raise StudioError('Cloud split response exceeded its limit.', 502)
            if response.status == 413 and method == 'POST' and path == '/files':
                raise StudioError('Replicate rejected this audio upload as too large. No paid split was created.', 413)
            if response.status >= 300:
                raise StudioError('Cloud split returned HTTP ' + str(response.status) + '.', 502)
            return json.loads(raw)

    def checkpoint(self, job):
        while True:
            latest = self.status(job['song_id'])
            if self.stopping.is_set() or latest and latest.get('cancel_requested'):
                raise InterruptedError('Stem conversion interrupted.')
            if self.studio.state == 'idle':
                return
            time.sleep(.2)

    async def idle(self, job):
        while self.studio.state != 'idle':
            if self.stopping.is_set() or (self.status(job['song_id']) or {}).get('cancel_requested'):
                raise InterruptedError()
            await asyncio.sleep(.25)
        self.checkpoint(job)

    async def publish(self, job, manifest):
        async with self.studio.lock:
            async with self.songs.io_lock:
                # Only attach a generation to a song still using this recording.
                # Do not call timing invalidation, map/alignment saves or a full
                # library save with the old song captured at job start.
                current = self.songs.document.read()
                song = next((s for s in current['value']['songs'] if s['id'] == job['song_id']), None)
                if song is None or self.store.asset(song)[1]['audio_sha256'] != job['audio_sha256']:
                    return self.save(job, status='stale', message='The saved song now uses another reference. The completed stems were retained without changing it.')
                binding = {k: job[k] for k in ('audio_sha256', 'generation')}
                if song.get('_reference_stems') != binding:
                    song['_reference_stems'] = binding
                    index = self.songs.versions.begin(current)
                    self.songs.versions.stage(index, song, 'stems', at=utcnow(), reason='Add reference stems')
                    self.songs.versions.commit(current, index=index, label='Add reference stems')
                return self.save(job, status='ready', message='Five aligned stem groups are ready.',
                                 frames=manifest['frames'], sample_rate=manifest['sample_rate'])

    async def finish(self, job, stage, destination):
        await self.idle(job)
        self.save(job, status='converting', message='Checking alignment and preparing playback assets.')
        output, manifest = await asyncio.to_thread(audio.assemble, stage, job['audio_sha256'], lambda: self.checkpoint(job))
        await self.idle(job)
        destination = destination.parent / manifest['generation']
        self.save(job, generation=manifest['generation'])
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            # Identical, verified content may be reused, but a damaged historic
            # generation is never overwritten under its old version identity.
            probe = self.songs.saved_song(job['song_id'])
            probe['_reference_stems'] = {k: job[k] for k in ('audio_sha256', 'generation')}
            existing = await asyncio.to_thread(audio.load, self.store, probe, verify=True)
            await self.publish(job, existing[1])
            return
        output.rename(destination)
        sync_dir(destination.parent)
        await self.publish(job, manifest)

    async def run(self, job):
        stage = None
        try:
            song = self.songs.saved_song(job['song_id'])
            folder, source = self.store.asset(song)
            if source['audio_sha256'] != job['audio_sha256']:
                raise StudioError('The saved reference changed before separation.', 409)
            stage = self.store.storage.safe(folder / ('stem-work-' + job['id']))
            stage.mkdir(parents=True, exist_ok=True)
            destination = self.store.storage.safe(folder / 'stems' / job['generation'])
            probe = {**song, '_reference_stems': {k: job[k] for k in ('audio_sha256', 'generation')}}
            try:
                existing = await asyncio.to_thread(audio.load, self.store, probe, verify=True)
            except StudioError:
                existing = None
            if existing:
                await self.publish(job, existing[1])
                return
            if (stage / 'input.wav').is_file() and all((stage / (name + '.wav')).is_file()
                    for name in ('vocals', 'guitar', 'bass', 'drums', 'piano', 'other')):
                # Completed local downloads survive the provider's retention
                # deadline; recovery must not query expired output URLs first.
                await self.finish(job, stage, destination)
                return
            duration = source['decoded_duration_seconds']
            self.store.storage.check(self.store.storage.config.reserve_bytes + math.ceil(duration * 7_000_000))
            async with self.client() as session:
                if not job.get('prediction_id'):
                    if job['status'] == 'submitting':
                        self.save(job, status='uncertain', message='Cloud submission outcome is unknown. Check Replicate before retrying.')
                        return
                    await self.idle(job)
                    self.save(job, status='preparing', message='Preparing the exact retained reference.')
                    upload = await asyncio.to_thread(audio.prepare_upload, folder / 'reference.webm', stage,
                                                     checkpoint=lambda: self.checkpoint(job))
                    await self.idle(job)
                    upload_format = upload.suffix[1:]
                    self.save(job, upload_format=upload_format, upload_bytes=upload.stat().st_size,
                              message='Uploading the prepared reference to Replicate.')
                    with upload.open('rb') as stream:
                        form = aiohttp.FormData()
                        form.add_field('content', stream, filename='reference.' + upload_format,
                                       content_type='audio/' + upload_format)
                        uploaded = await self.request(session, 'POST', '/files', data=form)
                    self.save(job, status='submitting', message='Submitting one cloud separation request.')
                    # Persist submitting BEFORE the POST. A lost reply must not
                    # cause a second paid prediction on restart or network retry.
                    prediction = await self.request(session, 'POST', '/predictions',
                        headers={'Cancel-After': str(DEADLINE) + 's'},
                        json={'version': audio.VERSION, 'input': {**audio.SETTINGS, 'audio': uploaded['urls']['get']}})
                    self.save(job, status='running', prediction_id=prediction['id'], message='Separating reference audio in the cloud.')
                while True:
                    if (self.status(job['song_id']) or {}).get('cancel_requested'):
                        await self.request(session, 'POST', '/predictions/' + job['prediction_id'] + '/cancel')
                        raise InterruptedError()
                    prediction = await self.request(session, 'GET', '/predictions/' + job['prediction_id'])
                    if prediction['status'] in ('succeeded', 'failed', 'canceled'):
                        break
                    await asyncio.sleep(2)
                if prediction['status'] != 'succeeded':
                    raise StudioError('Cloud separation ' + prediction['status'] + '. Use Retry for a new paid attempt.', 502)
                self.save(job, status='downloading', message='Retaining cloud stems on the recording drive.',
                          compute_seconds=(prediction.get('metrics') or {}).get('predict_time'),
                          estimated_cost_usd=(prediction.get('metrics') or {}).get('predict_time', 0) * RATE_USD)
                outputs = prediction.get('output') or {}
                # Download sessions NEVER contain the provider Authorization header.
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=300, connect=15), trust_env=False) as download:
                    for name in ('vocals', 'guitar', 'bass', 'drums', 'piano', 'other'):
                        if not isinstance(outputs.get(name), str):
                            raise StudioError('The cloud model did not return all six required sources.', 422)
                        path = stage / (name + '.wav')
                        if path.is_file():
                            continue
                        async with download.get(delivery_url(outputs[name]), allow_redirects=False) as response:
                            if response.status != 200:
                                raise StudioError('Cloud stems are unavailable or expired. No replacement was published.', 502)
                            size = 0
                            with path.with_suffix('.partial').open('wb') as stream:
                                async for block in response.content.iter_chunked(65536):
                                    if (self.status(job['song_id']) or {}).get('cancel_requested'):
                                        raise InterruptedError()
                                    size += len(block)
                                    if size > duration * 44100 * 2 * 8 + 1024 * 1024:
                                        raise StudioError('Cloud stem exceeds its expected size.', 502)
                                    stream.write(block)
                                stream.flush()
                                os.fsync(stream.fileno())
                        path.with_suffix('.partial').replace(path)
            await self.finish(job, stage, destination)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            latest = self.status(job['song_id']) or job
            cancelled = latest.get('cancel_requested')
            status = 'cancelled' if cancelled else 'uncertain' if job['status'] == 'submitting' else 'failed'
            message = ('Split cancelled. Existing audio is unchanged.' if cancelled else
                       'Submission outcome is unknown. Check Replicate before an explicit retry.' if status == 'uncertain' else
                       str(error) if isinstance(error, StudioError) else 'Split interrupted. Saved prediction IDs are retained; check the connection before retrying.')
            self.save(job, status=status, message=message)
        finally:
            self.tasks.pop(job['song_id'], None)
            # Keep unfinished provider downloads for recovery. Raw conversion
            # files are never part of the reference manifest or practice packs.
            if stage and job['status'] == 'ready':
                await asyncio.to_thread(shutil.rmtree, stage)

    async def close(self):
        self.stopping.set()
        # Conversion threads observe stopping before shutdown returns. Provider
        # IDs remain durable; no cancellation of a paid job just for a restart.
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
