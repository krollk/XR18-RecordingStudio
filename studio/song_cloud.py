"""Bounded cloud jobs. The Pi passes credentials through stdin, never files."""
import asyncio
import contextlib
import json
import os
from pathlib import Path
import re
import tempfile
import sys
import uuid

from .storage import StudioError, atomic_json, utcnow
from .song_map import MAX_SONG_LABEL_LENGTH, research_input
from .song_research_quality import RESEARCH_TIMEOUT_SECONDS
from .song_reference_upload import ReferenceUploads
from .songs import wait_for_capture

RUNNER = Path('/opt/xr18-studio/cloud-analysis/runner.py')
RELEASE_RUNNER = Path(__file__).resolve().parent / 'cloud-analysis' / 'runner.py'


def runner_path(mode):
    if mode == 'research' and RELEASE_RUNNER.is_file():
        return RELEASE_RUNNER
    return RUNNER


def previous_evidence(report, query):
    """Pass bounded research findings to discovery, excluding raw provider traffic."""
    from .song_research_audit import redact
    old_query = report.get('query') or {}
    evidence = {'job_id': report['id'], 'status': report['status']}
    private_source = old_query.get('upload_id') and not old_query.get('allow_cloud_audio')
    sends_to_cloud = not query.get('upload_id') or query.get('allow_cloud_audio')
    if private_source and sends_to_cloud and old_query['upload_id'] != query.get('upload_id'):
        return evidence
    song = report.get('song') or {}
    quality = report.get('quality') or {}
    evidence.update(
        review_reason=report.get('review_reason'),
        recording={k: old_query[k] for k in ('title', 'artist', 'recording', 'audio_reference_url') if k in old_query},
        findings={k: song.get(k) for k in ('bpm', 'key', 'meter', 'duration_seconds')},
        sections=[{'name': s.get('name'), 'bars': s.get('bars')} for s in
                  (song.get('arrangement') or {}).get('sections', [])[:64]],
        sources=[s.get('url', '')[:512] for s in song.get('sources', [])[:12]],
        issues=[s[:400] for s in quality.get('issues', [])[:12]],
        missing=(quality.get('research') or {}).get('missing', []),
        activity=[e.get('message', '')[:300] for e in report.get('activity', [])[-6:]],
        outcome=report.get('message', '')[:600],
    )
    return redact(evidence)


class CloudAudioJobs:
    def __init__(self, state, songs=None):
        self.songs = songs
        self.root = Path(state) / 'song-cloud-jobs'
        self.uploads = ReferenceUploads(Path(state) / 'song-reference-uploads', songs=songs)
        self.tasks = {}
        self.start_lock = asyncio.Lock()

    def review_chord_map(self, chart):
        """Freeze the editor's recording-specific beat map, including saved alignment."""
        if self.songs is None:
            return None
        sections = (chart.get('arrangement') or {}).get('sections', [])
        if not sections or any((s.get('meter') or chart.get('meter')) != '4/4' or not s.get('bars') for s in sections):
            return None
        try:
            saved = self.songs.saved_song(chart['id'])
            mapping = self.songs.timing_repair.context({**saved, **chart})
        except StudioError:
            # A new draft, changed arrangement or stale reference can still be researched.
            return None
        return {'audio_sha256':mapping['audio_sha256'], 'anchors':mapping['anchors'],
                'gaps':mapping.get('review', {}).get('unmapped_ranges', []),
                'sections':[[s['id'],s.get('bars')] for s in sections]}

    def folder(self, identifier):
        if not isinstance(identifier, str) or not re.fullmatch(r'[0-9a-f-]{36}', identifier):
            raise StudioError('Invalid cloud job ID.', 400)
        try: uuid.UUID(identifier)
        except ValueError: raise StudioError('Invalid cloud job ID.', 400) from None
        return self.root / identifier

    def status(self, identifier):
        path = self.folder(identifier) / 'job.json'
        if not path.exists(): raise StudioError('Cloud analysis job not found.', 404)
        result = json.loads(path.read_text(encoding='utf8'))
        if result.get('song'):
            from .song_research_quality import assessment, detection_summary
            completeness=assessment(result['song'])
            result.setdefault('quality',{})['research']=completeness
            if result.get('mode')=='research' and result['status']!='running':
                result['quality'].setdefault('routines',detection_summary(result['song'],result['quality']))
            if completeness['missing'] and result['status']=='ready':
                result.update(status='incomplete',message='Research incomplete: '+', '.join(completeness['missing'])+'. Available information is preserved.')
                result['quality']['issues']=list(dict.fromkeys(completeness['issues']+result['quality'].get('issues',[])))
        if result['status'] == 'running' and identifier not in self.tasks:
            result.update(status='interrupted', message='Cloud controller stopped. Saved response IDs remain available; do not duplicate the job.')
        return result

    def audit(self,identifier):
        from .song_research_audit import export_job
        self.status(identifier)
        try:return export_job(self.folder(identifier))
        except ValueError as error:raise StudioError(str(error),413) from None

    def latest(self, song_id):
        if not isinstance(song_id, str) or not 0 < len(song_id) <= MAX_SONG_LABEL_LENGTH:
            raise StudioError('Choose a song to look up its research.', 400)
        latest = None
        for path in self.root.glob('*/job.json'):
            try:
                with path.open(encoding='utf8') as stream:
                    report = json.load(stream)
                    modified = os.fstat(stream.fileno()).st_mtime_ns
            except (FileNotFoundError, PermissionError, UnicodeDecodeError, json.JSONDecodeError):
                # An inaccessible or incomplete archive cannot supply review evidence.
                continue
            if not isinstance(report, dict) or report.get('mode') != 'research':
                continue
            # Older workers recorded the ID only on the resulting song draft.
            owner = report.get('song_id') or (report.get('song') or {}).get('id')
            if owner == song_id:
                order = (report.get('started_at') or report.get('created_at') or '', modified, path.parent.name)
                if latest is None or order > latest:
                    latest = order
        return self.status(latest[2]) if latest else None

    def reuse_upload(self, previous, folder, upload_id):
        source = self.folder(previous['id']) / 'reference'
        if not (source/'reference.webm').is_file() or not (source/'reference-manifest.json').is_file():
            raise StudioError('The previous audio file is unavailable. Choose the file again.', 404)
        manifest = json.loads((source/'reference-manifest.json').read_text(encoding='utf8'))
        if manifest.get('upload_id') != upload_id:
            raise StudioError('The saved reference does not match this upload. Choose the file again.', 409)
        # Publish the manifest and its immutable audio together.
        with tempfile.TemporaryDirectory(dir=folder) as scratch:
            reference = Path(scratch) / 'reference'
            reference.mkdir()
            os.link(source/'reference.webm', reference/'reference.webm')
            atomic_json(reference/'reference-manifest.json', manifest)
            reference.rename(folder/'reference')

    async def start(self, key, payload):
        async with self.start_lock:
            if self.songs is not None:
                self.songs.require_processing()
            return await self._start(key, payload)

    async def _start(self, key, payload):
        mode = payload.get('mode', 'preflight')
        if mode not in ('preflight', 'cloud-timing', 'research'):
            raise StudioError('Choose a supported cloud operation.', 400)
        identifier = payload.get('job_id') or str(uuid.uuid4())
        query = research_input(payload) if mode == 'research' else None
        folder = self.folder(identifier)
        existing = self.status(identifier) if (folder/'job.json').is_file() else None
        song_id = payload.get('song_id')
        resume = payload.get('resume') is True
        if resume and not existing:
            raise StudioError('The previous research job is unavailable.', 404)
        if existing:
            owner = existing.get('song_id') or (existing.get('song') or {}).get('id')
            if existing.get('mode') != mode or existing.get('query') != query or (song_id is not None and song_id != owner):
                raise StudioError('This job belongs to different research inputs.', 409)
            if not resume or existing['status'] in ('complete', 'running', 'ready'):
                return existing
        if any(not task.done() for task in self.tasks.values()):
            raise StudioError('A song research job is already running.', 409)
        previous = None
        review = None
        if query and song_id is not None and not existing:
            from .songs import check_record
            reason = payload.get('review_reason')
            if not isinstance(reason, str) or not 0 < len(reason.strip()) <= 2000:
                raise StudioError('Explain what to review in up to 2000 characters.', 400)
            chart = check_record(payload.get('current_song')).copy()
            if chart['id'] != song_id:
                raise StudioError('The current chart must belong to the song under review.', 400)
            review = {'reason': reason.strip(), 'current_song': chart}
            if 'reference_timing' in chart:
                review['reference_timing'] = chart.pop('reference_timing')
            previous = await asyncio.to_thread(self.latest, song_id)
            if (previous and previous['id']) != payload.get('previous_job_id'):
                raise StudioError('This song’s research has changed. Reopen Research song to use its latest log.', 409)
        elif payload.get('previous_job_id') and not existing:
            raise StudioError('Choose the song that owns the previous research log.', 400)
        if self.songs is not None:
            self.songs.require_processing()
        worker = runner_path(mode)
        if not worker.is_file(): raise StudioError('Cloud analysis worker is not installed.', 503)
        stat = worker.stat()
        if os.name == 'posix' and (stat.st_uid != 0 or stat.st_mode & 0o022):
            raise StudioError('Cloud analysis worker permissions need repair.', 503)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        folder.mkdir(mode=0o700, exist_ok=True)
        if query and query.get('upload_id'):
            if previous and (previous.get('query') or {}).get('upload_id') == query['upload_id'] and not (folder/'reference').exists():
                self.reuse_upload(previous, folder, query['upload_id'])
            else:
                self.uploads.claim(query['upload_id'], folder)
        report = existing or {'id': identifier, 'mode': mode, 'created_at': utcnow(), 'results': []}
        if mode == 'research':
            report.setdefault('song_id', song_id or (report.get('song') or {}).get('id') or uuid.uuid4().hex)
            if previous:
                report['previous_job_id'] = previous['id']
                report['previous_research'] = previous_evidence(previous, query)
            if review:
                atomic_json(folder/'review-input.json', review)
                chord_map = await asyncio.to_thread(self.review_chord_map, review['current_song'])
                if chord_map:
                    atomic_json(folder/'review-chord-map.json', chord_map)
                report['review_reason'] = review['reason']
            report['query'] = query
            # This policy comes from the controller, including for explicitly resumed jobs.
            report['enforce_spend_cap'] = False
            # Keep the ledger format readable by previous workers during rollback.
            report.setdefault('budget', {'id': identifier, 'limit_usd': 5, 'compute_reserve_usd': 0})
            report.pop('shared_budget', None)
        report.update(status='running', message='Resuming saved cloud work.' if existing else
                      'Starting from this song’s last research log.' if previous else
                      'Starting song research.' if mode == 'research' else 'Starting cloud timing analysis.')
        if mode=='research':
            report.setdefault('activity',[]).append({'time':utcnow(),'elapsed_seconds':0,'message':report['message']})
            report['started_at']=utcnow()
            report['timeout_seconds']=RESEARCH_TIMEOUT_SECONDS
        atomic_json(folder / 'job.json', report)
        self.tasks[identifier] = asyncio.create_task(self._run(key, identifier))
        return self.status(identifier)

    async def _run(self, key, identifier):
        folder = self.folder(identifier)
        proc = None
        try:
            if self.songs is not None:
                await wait_for_capture(self.songs.studio)
            mode = json.loads((folder/'job.json').read_text())['mode']
            proc = await asyncio.create_subprocess_exec(sys.executable, '-B', str(runner_path(mode)), str(folder),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            proc.stdin.write(json.dumps({'key': key}).encode() + b'\n')
            await proc.stdin.drain()
            proc.stdin.close()
            key = None
            timeout = RESEARCH_TIMEOUT_SECONDS + 30 if mode == 'research' else 7200
            await asyncio.wait_for(proc.wait(), timeout=timeout)
            report = json.loads((folder / 'job.json').read_text(encoding='utf8'))
            if report['status'] == 'running':
                report.update(status='failed', message='Cloud worker stopped. Inspect saved diagnostics before retrying.')
                atomic_json(folder / 'job.json', report)
        except (Exception, asyncio.CancelledError):
            if proc and proc.returncode is None:
                with contextlib.suppress(ProcessLookupError): proc.terminate()
                with contextlib.suppress(asyncio.TimeoutError): await asyncio.wait_for(proc.wait(), 5)
                if proc.returncode is None:
                    with contextlib.suppress(ProcessLookupError): proc.kill()
            report = json.loads((folder / 'job.json').read_text(encoding='utf8'))
            report.update(status='interrupted', message='Cloud controller interrupted. Saved response IDs can be checked before any retry.')
            atomic_json(folder / 'job.json', report)
        finally:
            key = None
            self.tasks.pop(identifier, None)

    async def close(self):
        tasks = list(self.tasks.values())
        for task in tasks: task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
