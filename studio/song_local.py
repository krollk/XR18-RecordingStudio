"""Durable local audio verification jobs, with no API credentials."""
import asyncio
import contextlib
import hashlib
import json
import os
from pathlib import Path
import signal
import shutil
import time

import aiohttp

from .song_agent import identifier, TERMINAL
from .song_audio_profiles import reference_for
from .song_audio_result import build_result
from .song_map import research_input, to_song, validate_shape
from .storage import StudioError, atomic_json

WORKER_PYTHON = Path('/opt/xr18-studio/song-audio-venv/bin/python')
SOURCE = Path(__file__).resolve().parent.parent


class LocalAudioJobs:
    def __init__(self, root):
        self.root = Path(root)/'song-local-jobs'
        self.tasks = {}
        self.processes = {}
        self.lock = asyncio.Lock()

    def folder(self, job_id):
        return self.root/identifier(job_id)

    def load(self, job_id):
        try: return json.loads((self.folder(job_id)/'job.json').read_text())
        except (OSError, ValueError): raise StudioError('Local analysis job not found.', 404) from None

    def save(self, job):
        self.folder(job['id']).mkdir(parents=True, exist_ok=True, mode=0o700)
        job['updated_at'] = time.time()
        atomic_json(self.folder(job['id'])/'job.json', job)

    def records(self):
        for path in sorted(self.root.glob('*/job.json')):
            try:
                job=json.loads(path.read_text())
                if isinstance(job,dict) and job.get('id')==path.parent.name and isinstance(job.get('status'),str):
                    yield path,job
            except (OSError,ValueError):
                # A damaged analysis checkpoint must not prevent Studio starting.
                continue

    def status(self, job_id):
        job = self.load(job_id)
        if job['status'] == 'running':
            try:
                progress = json.loads((self.folder(job_id)/'worker-progress.json').read_text())
                stage = progress['stage']
                if stage!='failed':
                    job['message'] = stage
                    if progress.get('passage'): job['message'] += f" ({progress['view']}, passage {progress['passage']}/{progress['passages']})"
                    if progress.get('chunk'): job['message'] += f" (chunk {progress['chunk']}/{progress['chunks']}; {progress['completed_chunks']} saved)"
            except (OSError, ValueError, KeyError): pass
        if job['status']=='ready':
            job['song'] = json.loads((self.folder(job_id)/'draft.json').read_text())
        return job

    def available(self, payload):
        query = research_input(payload)
        reference = reference_for(**query)
        candidates = []
        if reference:
            for path,job in self.records():
                try:
                    resolved = json.loads((path.parent/'reference.json').read_text())
                    if job['status']!='cancelled' and resolved.get('url')==reference['url']:
                        candidates.append((float(job.get('updated_at',0)),job['id']))
                except (OSError,ValueError,TypeError): continue
        return {'available':bool(WORKER_PYTHON.is_file() and reference),
                'latest_job_id':max(candidates)[1] if candidates else None,
                'scope':'Previously resolved official digital Beggars Banquet recording; existing sourced lyrics and chart required.'}

    async def idle(self):
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5), trust_env=False) as client:
                async with client.get('http://127.0.0.1:8080/api/status') as response:
                    state = await response.json()
            return (state['state']=='idle' and state['engine']['mode']=='idle'
                    and state['render']['state'] in ('idle','complete','error')
                    and state.get('room_export',{}).get('state') not in ('queued','running','capturing','rendering'))
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError): return False

    async def start(self, payload):
        query = research_input(payload)
        reference = reference_for(**query)
        if not reference or not WORKER_PYTHON.is_file():
            raise StudioError('No resolved local album-reference profile is installed for this recording.', 422)
        baseline = payload.get('source_map')
        validate_shape(baseline, allow_legacy_lyrics=False)
        baseline_id = payload.get('baseline_job_id')
        if baseline_id:
            original = json.loads((self.folder(baseline_id)/'song.json').read_text())['source_map']
            content = lambda value: ([r['text'] for s in value['sections'] for r in s['lyrics']],
                                     [c['chord'] for s in value['sections'] for c in s['chords']])
            if content(baseline) != content(original):
                raise StudioError('Lyrics or chart changed since this analysis. Research the changed source before rechecking.',422)
            baseline = original
        if any(not line.get('text') for section in baseline['sections'] for line in section['lyrics']):
            raise StudioError('Local verification needs the existing sourced lyric text.', 422)
        if (baseline['song']['title'].casefold()!=query['title'].casefold()
                or baseline['song']['artist'].casefold()!=query['artist'].casefold()):
            raise StudioError('Selected song and reference identities differ.', 422)
        async with self.lock:
            job_id = identifier(payload.get('job_id'))
            if (self.folder(job_id)/'job.json').exists(): return self.status(job_id)
            if self.tasks or any(prior['status'] not in TERMINAL for _,prior in self.records()):
                raise StudioError('A local audio job is already pending. Resume it before starting another.', 409)
            self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
            if shutil.disk_usage(self.root).free < 2*1024**3:
                raise StudioError('Local analysis needs at least 2 GB of free Pi storage.',507)
            input_key=hashlib.sha256(json.dumps({'source':baseline,'reference':reference},sort_keys=True).encode()).hexdigest()
            cached=next((path.parent for path,prior in reversed(list(self.records()))
                         if prior.get('input_key')==input_key and prior['status'] in TERMINAL),None)
            if cached:
                # prepare() still rechecks the public metadata and audio hash.
                # A changed reference invalidates the copied measurement stages.
                await asyncio.to_thread(shutil.copytree,cached,self.folder(job_id),
                    ignore=shutil.ignore_patterns('job.json','draft.json','worker.log','worker-progress.json'),dirs_exist_ok=True)
            job = {'id':job_id, 'engine':'pi', 'status':'queued', 'created_at':time.time(),
                   'input_key':input_key, 'cache_source_job':cached.name if cached else None,
                   'message':'Waiting for the recorder to be idle. Analysis uses no API credit.'}
            self.save(job)
            atomic_json(self.folder(job_id)/'song.json', to_song(baseline, allow_legacy_lyrics=False))
            atomic_json(self.folder(job_id)/'reference.json', reference)
            self.tasks[job_id] = asyncio.create_task(self.run(job_id))
            return job

    async def recover(self):
        # Only one pending job can be created. A restart resumes its cached stages.
        for path,job in self.records():
            if job['status'] not in TERMINAL:
                self.tasks[job['id']] = asyncio.create_task(self.run(job['id']))
                break

    async def run(self, job_id):
        job, folder, process = self.load(job_id), self.folder(job_id), None
        try:
            while not await self.idle():
                job.update(status='queued', message='Waiting for recording and rendering to finish.')
                self.save(job)
                await asyncio.sleep(10)
            job.update(status='running', message='Starting Pi audio measurements.')
            self.save(job)
            with (folder/'worker.log').open('ab') as log:
                process = await asyncio.create_subprocess_exec('nice','-n','15', str(WORKER_PYTHON),
                    '-m','studio.audio_tools.song_audio_worker','all',str(folder), cwd=SOURCE,
                    stdout=log,stderr=log,start_new_session=True,
                    env={**os.environ,'OMP_NUM_THREADS':'3','OPENBLAS_NUM_THREADS':'3','MKL_NUM_THREADS':'3',
                         'NUMBA_NUM_THREADS':'1','HF_HOME':str(self.root.parent/'audio-models'),
                         'XDG_CACHE_HOME':str(self.root.parent/'audio-cache'),
                         'NUMBA_CACHE_DIR':str(self.root.parent/'audio-cache/numba'),
                         'HF_HUB_DISABLE_TELEMETRY':'1','TOKENIZERS_PARALLELISM':'false'})
                self.processes[job_id] = process
                waiting = asyncio.create_task(process.wait())
                paused = False
                while process.returncode is None:
                    try:
                        available = next(int(line.split()[1]) for line in Path('/proc/meminfo').read_text().splitlines()
                                         if line.startswith('MemAvailable:'))
                    except (OSError,ValueError,StopIteration): available = None
                    if available is not None and available < 256*1024:
                        raise StudioError('Audio analysis stopped to preserve system memory. Completed chunks are cached; resume after other work finishes.',503)
                    idle = await self.idle()
                    if not idle and not paused:
                        with contextlib.suppress(ProcessLookupError): os.killpg(process.pid, signal.SIGSTOP)
                        paused = True
                        job.update(status='paused_for_recording', message='Audio analysis paused while the recorder is busy.')
                        self.save(job)
                    elif idle and paused:
                        with contextlib.suppress(ProcessLookupError): os.killpg(process.pid, signal.SIGCONT)
                        paused = False
                        job.update(status='running', message='Resuming audio analysis.')
                        self.save(job)
                    try: await asyncio.wait_for(asyncio.shield(waiting), timeout=5)
                    except asyncio.TimeoutError: pass
            if process.returncode != 0:
                raise StudioError('The Pi audio worker stopped. Its cached stages are preserved; inspect worker.log before retrying.', 503)
            read = lambda name: json.loads((folder/name).read_text())
            source, quality, song, assessment = build_result(read('song.json'),read('analysis-song.json'),
                read('music-report.json'),read('lyric-report.json'),read('reference-manifest.json'))
            song['audio_baseline_job_id']=job_id
            for name,value in [('song-map.json',source),('quality-report.json',quality),('draft.json',song)]:
                atomic_json(folder/name,value)
            job.update(status='ready', assessment=assessment,
                message=f"Pi analysis complete: {assessment['corroborated_lyrics']}/{assessment['text_rows']} lyric onsets and "
                        f"{assessment['corroborated_chords']}/{assessment['chord_events']} chord changes passed agreement checks. Review remaining cues.")
            self.save(job)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            job.update(status='needs_attention', message=str(error)[:400])
            self.save(job)
        finally:
            if process and process.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGCONT)
                    os.killpg(process.pid, signal.SIGTERM)
                try: await asyncio.wait_for(process.wait(),10)
                except asyncio.TimeoutError:
                    with contextlib.suppress(ProcessLookupError): os.killpg(process.pid,signal.SIGKILL)
                    await process.wait()
            self.processes.pop(job_id,None)
            self.tasks.pop(job_id,None)

    async def resume(self, job_id):
        job = self.load(job_id)
        if job_id in self.tasks: return self.status(job_id)
        if self.tasks: raise StudioError('Another local analysis is active.',409)
        if job['status']=='ready': return job
        job.update(status='queued', message='Resuming cached Pi analysis.')
        self.save(job)
        self.tasks[job_id]=asyncio.create_task(self.run(job_id))
        return job

    async def cancel(self, job_id):
        job = self.load(job_id)
        task=self.tasks.get(job_id)
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError): await task
        job.update(status='cancelled',message='Analysis cancelled; cached measurements retained.')
        self.save(job)
        return job

    async def close(self):
        tasks=list(self.tasks.values())
        for task in tasks: task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
