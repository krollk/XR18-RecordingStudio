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
from .songs import song_file_io
from .storage import StudioError, atomic_json, utcnow, sync_dir

PENDING = {'queued', 'preparing', 'submitting', 'running', 'downloading', 'converting'}
DEADLINE = 900
RATE_USD = .000225  # T4 public rate, verified 18 November 2026.
MIB = 1024**2


def download_limit(duration):
    return math.ceil(duration * audio.INPUT_RATE * 16) + MIB


def conversion_reserve(duration):
    # Eight 44.1 kHz float streams cover the decoded input and provider tracks
    # plus combined Other. Allow for final WAVs, the peak scan and temporary PCM.
    return math.ceil(duration * (8 * audio.INPUT_RATE * 8 + audio.RATE * (7 * 8 + 24))) + 8 * MIB


def split_reserve(duration, stage, output_format):
    input_bytes = math.ceil(duration * audio.INPUT_RATE * 8) + MIB
    # A long source may be encoded as FLAC before Studio can check its upload size.
    flac = math.ceil(duration * audio.INPUT_RATE * 6.1) + MIB if input_bytes > audio.UPLOAD_LIMIT_BYTES else 0
    download = download_limit(duration)
    paths = [stage / (name + '.' + output_format) for name in audio.CLOUD_SOURCES]
    remaining = sum(download for path in paths if not path.is_file())
    return input_bytes + flac + remaining + conversion_reserve(duration)


def local_outputs(stage, output_format):
    return (stage is not None and (stage / 'input.wav').is_file()
            and all((stage / (name + '.' + output_format)).is_file() for name in audio.CLOUD_SOURCES))


class DownloadInterrupted(StudioError):
    pass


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
        self._transfer_slot = asyncio.Lock()
        self._cancel_slot = asyncio.Lock()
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

    async def start(self, song_id, retry=False, *, resume_id=None, output_format=None):
        async with self.lock:
            self.songs.require_processing()
            if output_format is not None:
                audio.separation_settings(output_format)
            song = await asyncio.to_thread(self.songs.saved_song, song_id)
            self.songs.require_processing()
            folder, source = self.store.asset(song)
            reference = folder / 'reference.webm'
            if not reference.is_file() or await asyncio.to_thread(audio.digest, reference) != source['audio_sha256']:
                raise StudioError('Retain the exact reference recording before splitting.', 422)
            self.songs.require_processing()
            current = self.status(song_id)
            if resume_id is not None and (not current or current['id'] != resume_id
                    or current['audio_sha256'] != source['audio_sha256']):
                raise StudioError('This split no longer matches the saved reference. Check its current status.', 409)
            if resume_id is not None and output_format not in (None, current.get('output_format', 'wav')):
                raise StudioError('A resumed split must keep its original cloud output format.', 409)
            if current and current['audio_sha256'] == source['audio_sha256']:
                if current['status'] == 'ready':
                    probe = {**song, '_reference_stems': {k: current[k] for k in ('audio_sha256', 'generation')}}
                    try:
                        retained = await asyncio.to_thread(audio.load, self.store, probe, verify=True)
                    except StudioError:
                        retained = None
                    self.songs.require_processing()
                    if retained:
                        return await self.publish(current, retained[1])
                    if not retry:
                        return current
                if current['status'] in PENDING:
                    return current
                if not retry and resume_id is None:
                    return current
                if retry and resume_id is None and current.get('resume_available'):
                    raise StudioError('Resume the existing cloud split to continue its downloads.', 409)
            if any(not task.done() for task in self.tasks.values()):
                raise StudioError('Another reference split is already running.', 409)
            if resume_id is not None:
                if (current['status'] != 'failed' or not current.get('resume_available')
                        or not current.get('prediction_id') or current.get('cancel_requested')):
                    raise StudioError('This split is no longer available to resume.', 409)
                self.save(current, status='queued', message='Resuming the existing cloud split.',
                          progress=None, resume_available=False)
                self.launch(current)
                return current
            from .provider_credentials import runtime_token
            runtime_token('replicate')  # Preflight before publishing any job.
            output_format = output_format or 'wav'
            job = {'id': uuid4().hex, 'song_id': song_id, 'audio_sha256': source['audio_sha256'],
                   'generation': audio.generation_key(source['audio_sha256'], output_format),
                   'output_format': output_format, 'status': 'queued',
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
            task = self.tasks.get(song_id)
            if task and job['status'] == 'downloading':
                task.cancel()  # Cloud separation has already finished.
            elif (job.get('prediction_id') and not job.get('cloud_completed')
                    and job['status'] not in {'downloading', 'converting'}):
                async with self.client() as session:
                    await self.request(session, 'POST', '/predictions/' + job['prediction_id'] + '/cancel')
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

    def check_cancelled(self, job):
        if self.stopping.is_set() or (self.status(job['song_id']) or {}).get('cancel_requested'):
            raise InterruptedError('Stem split interrupted.')

    def checkpoint(self, job):
        while True:
            self.check_cancelled(job)
            if self.studio.state == 'idle' and not self.studio.capture_protected:
                return
            time.sleep(.2)

    async def idle(self, job):
        while True:
            # Cancellation is durable. Check its file off the event loop even
            # when paused, then recheck capture in case Arm arrived mid-read.
            async with self._cancel_slot:
                await song_file_io(self.check_cancelled, job)
            if self.studio.state == 'idle' and not self.studio.capture_protected:
                return
            await asyncio.sleep(.25)

    async def _transfer(self, job, operation, *args):
        # A slow transfer must never occupy the recorder's writer slot.
        while True:
            if self.studio.capture_protected:
                await self.idle(job)
            async with self._transfer_slot:
                if not self.studio.capture_protected:
                    return await song_file_io(operation, *args)

    async def publish(self, job, manifest):
        # Wait outside the song lock. Neither phase needs the transport lock.
        while True:
            await self.idle(job)
            async with self._transfer_slot, self.songs.io_lock:
                if self.studio.capture_protected or self.studio.state != 'idle':
                    continue
                result = await song_file_io(self._publish, job, manifest)
            if result is not None:
                return result

    def _publish(self, job, manifest):
        if self.studio.capture_protected or self.studio.state != 'idle':
            return None
        self.check_cancelled(job)
        # Attach only to the current song, preserving concurrent timing edits.
        current = self.songs.document.read()
        song = next((s for s in current['value']['songs'] if s['id'] == job['song_id']), None)
        if song is None or self.store.asset(song)[1]['audio_sha256'] != job['audio_sha256']:
            return self.save(job, status='stale', message='The saved song now uses another reference. The completed stems were retained without changing it.')
        binding = {k: job[k] for k in ('audio_sha256', 'generation')}
        if song.get('_reference_stems') != binding:
            song['_reference_stems'] = binding
            index = self.songs.versions.begin(current)
            self.songs.versions.stage(index, song, 'stems', at=utcnow(), reason='Add reference stems')
            self.check_cancelled(job)
            if self.studio.capture_protected or self.studio.state != 'idle':
                return None
            self.songs.versions.commit(current, index=index, label='Add reference stems')
        return self.save(job, status='ready', message='Five aligned stem groups are ready.',
                         frames=manifest['frames'], sample_rate=manifest['sample_rate'])

    async def finish(self, job, stage, destination):
        self.save(job, status='converting', message='Reading the retained stem files.', progress=None)
        await self.idle(job)
        song = await asyncio.to_thread(self.songs.saved_song, job['song_id'])
        await self.idle(job)
        _, source = self.store.asset(song)
        if source['audio_sha256'] != job['audio_sha256']:
            raise StudioError('The saved reference changed before stem conversion.', 409)
        await asyncio.to_thread(self.store.storage.check, self.store.storage.config.reserve_bytes
                                + conversion_reserve(source['decoded_duration_seconds']))
        await self.idle(job)
        loop = asyncio.get_running_loop()

        def update(message, progress):
            if job['status'] == 'converting':
                self.save(job, message=message, progress=progress)

        def report(message, progress=None):
            loop.call_soon_threadsafe(update, message, progress)

        output, manifest = await asyncio.to_thread(audio.assemble, stage, job['audio_sha256'],
                                                   lambda: self.checkpoint(job), report, job.get('output_format', 'wav'))
        self.save(job, message='Saving the finished stems to the song.', progress=None)
        await self.idle(job)
        destination = destination.parent / manifest['generation']
        self.save(job, generation=manifest['generation'])
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            # Identical, verified content may be reused, but a damaged historic
            # generation is never overwritten under its old version identity.
            probe = await asyncio.to_thread(self.songs.saved_song, job['song_id'])
            await self.idle(job)
            probe['_reference_stems'] = {k: job[k] for k in ('audio_sha256', 'generation')}
            existing = await asyncio.to_thread(audio.load, self.store, probe, verify=True)
            await self.publish(job, existing[1])
            return
        await self._transfer(job, output.rename, destination)
        await self._transfer(job, sync_dir, destination.parent)
        await self.publish(job, manifest)

    async def download_outputs(self, job, stage, duration, outputs):
        await self.idle(job)
        names = audio.CLOUD_SOURCES
        suffix = '.' + job.get('output_format', 'wav')
        remaining = [name for name in names if not (stage / (name + suffix)).is_file()]
        completed = len(names) - len(remaining)
        size_limit = download_limit(duration)
        if any(not isinstance(outputs.get(name), str) for name in remaining):
            raise StudioError('The cloud model did not return all six required sources.', 422)
        # Output downloads never carry the provider's Authorization header.
        timeout = aiohttp.ClientTimeout(total=300, connect=15, sock_read=30)
        try:
            async with aiohttp.ClientSession(timeout=timeout, trust_env=False) as download:
                for name in remaining:
                    await self.idle(job)
                    path = stage / (name + suffix)
                    partial = path.with_suffix('.partial')
                    progress = {'completed': completed, 'total': len(names), 'unit': 'files',
                                'source': name, 'bytes': 0}
                    self.save(job, progress=progress)
                    async with download.get(delivery_url(outputs[name]), allow_redirects=False) as response:
                        if response.status == 429 or response.status >= 500:
                            raise DownloadInterrupted('Cloud audio delivery is temporarily unavailable. Resume to try the download again.', 502)
                        if response.status != 200:
                            raise StudioError('Cloud stems are unavailable or expired. No replacement was published.', 502)
                        size = 0
                        next_update = time.monotonic() + 1
                        await self.idle(job)
                        with partial.open('wb') as stream:
                            async for block in response.content.iter_chunked(65536):
                                size += len(block)
                                if size > size_limit:
                                    raise StudioError('Cloud stem exceeds its expected size.', 502)
                                await self._transfer(job, stream.write, block)
                                now = time.monotonic()
                                if now >= next_update:
                                    await self.idle(job)
                                    self.save(job, progress={**progress, 'bytes': size})
                                    next_update = now + 1
                            await self.idle(job)
                            if not size:
                                raise DownloadInterrupted('Cloud audio delivery returned an empty file. Resume to try again.', 502)
                            await self._transfer(job, stream.flush)
                            await self._transfer(job, os.fsync, stream.fileno())
                    await self.idle(job)
                    await self._transfer(job, partial.replace, path)
                    completed += 1
                    self.save(job, progress={'completed': completed, 'total': len(names), 'unit': 'files'})
        except TimeoutError as error:
            raise DownloadInterrupted('The stem download timed out. Resume to continue the existing cloud split.', 504) from error
        except aiohttp.ClientError as error:
            raise DownloadInterrupted('The stem download connection was interrupted. Resume to continue the existing cloud split.', 502) from error

    async def run(self, job):
        stage = None
        output_format = job.get('output_format', 'wav')
        try:
            await self.idle(job)
            settings = audio.separation_settings(output_format)
            song = await asyncio.to_thread(self.songs.saved_song, job['song_id'])
            await self.idle(job)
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
            await self.idle(job)
            if existing:
                await self.publish(job, existing[1])
                return
            if local_outputs(stage, output_format):
                # Completed local downloads survive the provider's retention
                # deadline; recovery must not query expired output URLs first.
                await self.finish(job, stage, destination)
                return
            duration = source['decoded_duration_seconds']
            self.store.storage.check(self.store.storage.config.reserve_bytes + split_reserve(duration, stage, output_format))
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
                    await self.idle(job)
                    self.save(job, status='submitting', message='Submitting one cloud separation request.')
                    # Persist submitting BEFORE the POST. A lost reply must not
                    # cause a second paid prediction on restart or network retry.
                    prediction = await self.request(session, 'POST', '/predictions',
                        headers={'Cancel-After': str(DEADLINE) + 's'},
                        json={'version': audio.VERSION, 'input': {**settings, 'audio': uploaded['urls']['get']}})
                    self.save(job, status='running', prediction_id=prediction['id'], message='Separating reference audio in the cloud.')
                while True:
                    async with self._cancel_slot:
                        current = await song_file_io(self.status, job['song_id'])
                    if (current or {}).get('cancel_requested'):
                        await self.request(session, 'POST', '/predictions/' + job['prediction_id'] + '/cancel')
                        raise InterruptedError()
                    prediction = await self.request(session, 'GET', '/predictions/' + job['prediction_id'])
                    if prediction['status'] in ('succeeded', 'failed', 'canceled'):
                        break
                    await asyncio.sleep(2)
                if prediction['status'] != 'succeeded':
                    raise StudioError('Cloud separation ' + prediction['status'] + '. Use Retry for a new paid attempt.', 502)
                compute_seconds = (prediction.get('metrics') or {}).get('predict_time')
                self.save(job, status='downloading', message='Cloud split finished. Saving stems to the recording drive.',
                          cloud_completed=True, compute_seconds=compute_seconds,
                          estimated_cost_usd=(compute_seconds or 0) * RATE_USD)
                await self.download_outputs(job, stage, duration, prediction.get('output') or {})
            await self.finish(job, stage, destination)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            latest = self.status(job['song_id']) or job
            cancelled = latest.get('cancel_requested')
            status = 'cancelled' if cancelled else 'uncertain' if job['status'] == 'submitting' else 'failed'
            local_retry = local_outputs(stage, output_format) and (
                isinstance(error, OSError) or isinstance(error, StudioError) and error.status in {409, 503})
            message = ('Split cancelled. Existing audio is unchanged.' if cancelled else
                       'Submission outcome is unknown. Check Replicate before an explicit retry.' if status == 'uncertain' else
                       str(error) if isinstance(error, StudioError) else
                       'Local conversion was interrupted.' if local_retry else
                       'Split interrupted. Saved prediction IDs are retained; check the connection before retrying.')
            if local_retry and status == 'failed':
                message += ' Resume to use the retained downloads.'
            self.save(job, status=status, message=message,
                      resume_available=not cancelled and bool(job.get('prediction_id')) and (
                          isinstance(error, DownloadInterrupted) or local_retry))
        finally:
            self.tasks.pop(job['song_id'], None)
            # Keep unfinished provider downloads for recovery. Raw conversion
            # files are never part of the reference manifest or practice packs.
            if stage and job['status'] in {'ready', 'stale'}:
                await asyncio.to_thread(shutil.rmtree, stage)

    async def close(self):
        self.stopping.set()
        # Conversion threads observe stopping before shutdown returns. Provider
        # IDs remain durable; no cancellation of a paid job just for a restart.
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
