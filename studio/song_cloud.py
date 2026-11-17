"""Bounded cloud jobs. The Pi passes credentials through stdin, never files."""
import asyncio
import contextlib
import json
import os
from pathlib import Path
import re
import sys
import uuid

from .storage import StudioError, atomic_json, utcnow
from .song_map import research_input
from .song_research_quality import RESEARCH_TIMEOUT_SECONDS

RUNNER = Path('/opt/xr18-studio/cloud-analysis/runner.py')
RELEASE_RUNNER = Path(__file__).resolve().parent / 'cloud-analysis' / 'runner.py'


def runner_path(mode):
    if mode == 'research' and RELEASE_RUNNER.is_file():
        return RELEASE_RUNNER
    return RUNNER


class CloudAudioJobs:
    def __init__(self, state):
        self.root = Path(state) / 'song-cloud-jobs'
        self.tasks = {}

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
            from .song_research_quality import assessment
            completeness=assessment(result['song'])
            result.setdefault('quality',{})['research']=completeness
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

    async def start(self, key, payload):
        if any(not task.done() for task in self.tasks.values()):
            raise StudioError('A cloud audio test is already running.', 409)
        mode = payload.get('mode', 'preflight')
        if mode not in ('preflight', 'cloud-timing', 'research'):
            raise StudioError('Choose a supported cloud operation.', 400)
        identifier = payload.get('job_id') or str(uuid.uuid4())
        query = research_input(payload) if mode == 'research' else None
        pilot = False
        if query:
            from .song_audio_profiles import reference_for
            claim = self.root / 'budget-sympathy-5usd-20261112.json'
            if claim.exists() and reference_for(**query):
                # Continue the user's existing $5 trial; a new button click must
                # not silently create another $5 allowance for the same test.
                identifier = json.loads(claim.read_text())['job_id']
                payload = {**payload, 'resume':True}
                pilot = True
        folder = self.folder(identifier)
        existing = self.status(identifier) if folder.exists() else None
        if existing is None and payload.get('resume') is True:
            raise StudioError('The previous research job is unavailable.', 404)
        if existing and not pilot and payload.get('resume') is True and (existing.get('mode') != mode or
                mode == 'research' and existing.get('query') != query):
            raise StudioError('Resume requires the original research inputs. Start a new job for a different recording.', 409)
        if existing and (payload.get('resume') is not True or existing['status'] in ('complete','running','ready')):
            return existing  # Idempotent browser retry; resumption must be explicit.
        worker = runner_path(mode)
        if not worker.is_file(): raise StudioError('Cloud analysis worker is not installed.', 503)
        stat = worker.stat()
        if os.name == 'posix' and (stat.st_uid != 0 or stat.st_mode & 0o022):
            raise StudioError('Cloud analysis worker permissions need repair.', 503)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        folder.mkdir(mode=0o700, exist_ok=True)
        report = existing or {'id': identifier, 'mode': mode, 'created_at': utcnow(), 'results': []}
        if pilot:
            report.update(mode='research',query=query,use_saved_research=True,compare_models=True)
            if not report.get('budget'): raise StudioError('Original trial budget is missing; nothing started.',409)
        if mode == 'research' and not existing:
            report['query'] = query
            report['budget'] = {'id': identifier, 'limit_usd': 5, 'compute_reserve_usd': 0,
                                'compute_basis':'Native APIs only; no containers.'}
        report.update(status='running', message='Resuming saved cloud work.' if existing else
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
