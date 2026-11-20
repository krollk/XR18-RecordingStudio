"""Pi orchestration only: bounded Responses probes and hosted audio decoding.

Credentials arrive through stdin and are never written to disk or sent to a tool.
This initial gate deliberately does not label any musical timings verified.
"""
import asyncio
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import time
import uuid
from datetime import datetime, timezone

import aiohttp

sys.path.insert(0, '/opt/xr18-studio/current')
from studio.song_research_quality import RESEARCH_TIMEOUT_SECONDS

MODELS = ('gpt-6.1-sol', 'gpt-6-astra')
REFERENCE = Path('/var/lib/xr18-studio/song-local-jobs/96c74017-4aa2-4c80-bcd4-168a830a2143/reference.webm')
REFERENCE_SHA = '4749555b1f7d052f70402b19eb72ed12af30f706c940893043542b4d69aec0ea'
ORIGIN = 'https://api.openai.com/v1'


def write(path, value):
    tmp = path.with_name('.' + path.name + '.' + uuid.uuid4().hex)
    with tmp.open('x', encoding='utf8') as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.flush(); os.fsync(stream.fileno())
    tmp.replace(path)


class CloudFailure(Exception):
    pass


def audio_probe(result, expected_sha):
    """Accept measured successful shell output, never the model's final prose."""
    if not result or result.get('status') != 'completed': return None
    for item in result.get('output', []):
        if item.get('type') != 'shell_call_output': continue
        for output in item.get('output', []):
            if output.get('outcome') != {'type': 'exit', 'exit_code': 0}: continue
            for line in output.get('stdout', '').splitlines():
                try: measured = json.loads(line)
                except ValueError: continue
                if not isinstance(measured, dict): continue
                rms = measured.get('rms')
                if (measured.get('sha256') == expected_sha and measured.get('frames') == 640000
                        and measured.get('rate') == 16000 and measured.get('channels') == 1
                        and type(rms) in (int, float) and math.isfinite(rms) and 0 < rms <= 32768):
                    return measured
    return None


class Runner:
    def __init__(self, key, folder):
        self.key, self.folder = key, folder
        self.job = json.loads((folder / 'job.json').read_text(encoding='utf8'))
        self.serial = max((int(path.stem.split('-')[-1]) for path in folder.glob('api-*.json')), default=0)
        self.started=time.monotonic()
        self.deadline=self.started+RESEARCH_TIMEOUT_SECONDS if self.job.get('mode')=='research' else None

    def save(self, message=None):
        if message:
            self.job['message'] = message
            events=self.job.setdefault('activity',[])
            if not events or events[-1]['message']!=message:
                events.append({'time':datetime.now(timezone.utc).isoformat(),
                    'elapsed_seconds':round(time.monotonic()-self.started,1),'message':self.safe(message)})
                self.job['activity']=events[-200:]
        write(self.folder / 'job.json', self.job)

    def remaining(self):
        return max(0,self.deadline-time.monotonic()) if self.deadline else 180

    def safe(self, value):
        raw = json.dumps(value, ensure_ascii=False)
        if self.key:
            raw = raw.replace(self.key, '[REDACTED]')
        return json.loads(re.sub(r'(?:sk-|r8_)[A-Za-z0-9_-]{12,}', '[REDACTED]', raw))

    async def request(self, method, path, payload=None, file=None, fields=None):
        # Fixed OpenAI origin and narrowly scoped endpoints. No redirects/proxies.
        if not re.fullmatch(r'/(audio/transcriptions|chat/completions|responses(?:/resp_[A-Za-z0-9]+(?:/cancel)?)?|containers(?:/cntr_[A-Za-z0-9]+(?:/files(?:/cfile_[A-Za-z0-9]+(?:/content)?)?)?)?|agents/agent_6af4f84cc1148191ae8ab01792871d23)(?:\?limit=100(?:&after=cfile_[A-Za-z0-9]+)?)?', path):
            raise CloudFailure('Unsupported cloud endpoint')
        self.serial += 1
        name = f'api-{self.serial:03d}'
        started = time.monotonic()
        record = {'method': method, 'path': path, 'request': payload}
        if path == '/chat/completions':
            # Keep prompts and usage for audit, not a second base64 audio copy.
            record['request'] = json.loads(json.dumps(payload))
            for message in record['request'].get('messages', []):
                for part in message.get('content', []) if isinstance(message.get('content'), list) else []:
                    if part.get('type') == 'input_audio':
                        part['input_audio']['data'] = '[audio bytes omitted]'
        if fields: record['fields'] = fields
        if file: record['file'] = {'name': file.name, 'bytes': file.stat().st_size}
        write(self.folder / (name + '.json'), record)
        try:
            if self.remaining()<2:raise CloudFailure('The research deadline was reached.')
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=min(100,self.remaining()), connect=15), trust_env=False) as session:
                form = None
                if file:
                    form = aiohttp.FormData()
                    form.add_field('file', file.read_bytes(), filename=file.name, content_type='application/octet-stream')
                    for field, value in fields or []: form.add_field(field, str(value))
                headers = {'Authorization': 'Bearer ' + self.key}
                if path.startswith('/agents/'):
                    headers.update({'OpenAI-Beta':'agents=v1', 'OpenAI-Project':'proj_6AaJeYo9tlpWAaFs5YvnsMal'})
                async with session.request(method, ORIGIN + path,
                        headers=headers,
                        json=payload if form is None else None, data=form,
                        allow_redirects=False) as response:
                    raw = bytearray()
                    async for chunk in response.content.iter_chunked(16384):
                        raw.extend(chunk)
                        if len(raw) > 4 * 1024 * 1024: raise CloudFailure('Oversized cloud response')
                    try: result = json.loads(raw)
                    except ValueError: result = {'unreadable_body': raw.decode('utf8', errors='replace')[:1000]}
                    record.update(http_status=response.status, request_id=response.headers.get('x-request-id'),
                                  seconds=round(time.monotonic() - started, 3), response=self.safe(result))
                    write(self.folder / (name + '.json'), record)
                    if response.status >= 300:
                        error = result.get('error', {})
                        raise CloudFailure(f"HTTP {response.status}: {self.safe(error)}")
                    return result
        except (TimeoutError, aiohttp.ClientError):
            record.update(error='Connection failed or timed out; no automatic POST retry.', seconds=round(time.monotonic()-started, 3))
            write(self.folder / (name + '.json'), record)
            raise CloudFailure(record['error']) from None

    async def response(self, model, stage, prompt, tools=None, deadline=240, max_output_tokens=None, max_tool_calls=4):
        if model not in MODELS or not re.fullmatch(r'[a-z0-9-]{1,80}',stage): raise CloudFailure('Invalid analysis stage.')
        payload = {'model': model, 'input': prompt, 'background': True, 'store': True,
                   'reasoning': {'effort': 'low'}, 'max_output_tokens': max_output_tokens or (2500 if tools else 512)}
        budget=self.job.get('budget')
        if budget:
            if tools and (model!='gpt-6.1-sol' or max_tool_calls!=1):
                raise CloudFailure('Budgeted hosted execution permits one Sol tool call per response.')
            payload.update(service_tier='default',prompt_cache_options={'mode':'explicit'})
        if tools: payload.update(tools=tools, tool_choice='required', max_tool_calls=max_tool_calls)
        fingerprint = hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()
        row = next((r for r in self.job['results'] if r['model']==model and r['stage']==stage),None)
        if row and row.get('request_sha256') != fingerprint:
            raise CloudFailure('Stage inputs changed; use a distinct correction stage so its cost and evidence remain separate.')
        if row is None:
            if budget:
                # Reserve worst-case long-context input for the one possible
                # post-tool inference, not an optimistic expected token count.
                # Explicit cache mode without breakpoints prevents cache-write fees.
                rate_in,rate_out=(4,15) if model=='gpt-6.1-sol' else (20,75)
                input_bound=len(prompt.encode('utf8'))+4096+(922000 if tools else 0)
                reservation=(input_bound*rate_in+payload['max_output_tokens']*rate_out)/1_000_000
                committed=sum(r.get('cost_guard_usd',0) for r in self.job['results'] if r.get('budget_id')==budget['id'])
                if self.job.get('enforce_spend_cap', True) and committed+budget['compute_reserve_usd']+reservation>budget['limit_usd']:
                    raise CloudFailure('The remaining $5 budget cannot safely cover another request. Nothing submitted.')
            row = {'model': model, 'stage': stage, 'status': 'running', 'request_sha256':fingerprint,
                   'started_unix':time.time()}
            if budget: row.update(budget_id=budget['id'],cost_guard_usd=reservation,reserved_usd=reservation)
            self.job['results'].append(row)
        self.save(f'{model}: {stage}.')
        try:
            if row.get('submission_started') and not row.get('response_id'):
                # Recover the narrow crash window between saving the HTTP result
                # and recording its ID in the job. An uncertain POST is never replayed.
                for path in sorted(self.folder.glob('api-*.json'), reverse=True):
                    prior = json.loads(path.read_text())
                    if prior.get('method')=='POST' and prior.get('path')=='/responses' and prior.get('request')==payload:
                        if prior.get('response',{}).get('id'): row['response_id']=prior['response']['id']
                        break
                if not row.get('response_id'): raise CloudFailure('Submission outcome is unknown. Nothing was resubmitted.')
            if row.get('response_id'):
                result = await self.request('GET','/responses/'+row['response_id'])
            else:
                row['submission_started']=True; self.save()
                result = await self.request('POST', '/responses', payload)
            identifier = result.get('id')
            if not identifier: raise CloudFailure('Response ID missing; nothing was retried.')
            row.update(response_id=identifier, status=result.get('status'))
            self.save()
            until = time.monotonic() + deadline
            while result.get('status') in ('queued', 'in_progress'):
                if time.monotonic() >= until:
                    await self.request('POST', '/responses/' + identifier + '/cancel', {})
                    raise CloudFailure('Bounded cloud test timed out and cancellation was requested.')
                await asyncio.sleep(3)
                result = await self.request('GET', '/responses/' + identifier)
                if row.get('status') != result.get('status'):
                    row['status'] = result.get('status', 'unknown')
                    self.save()
            row.update(status=result.get('status', 'unknown'), usage=result.get('usage'), error=self.safe(result.get('error')))
            if budget and result.get('usage'):
                usage=result['usage']; inp=usage.get('input_tokens'); out=usage.get('output_tokens')
                if type(inp)==int and type(out)==int and inp>=0 and out>=0:
                    ri,ro=(4,15) if model=='gpt-6.1-sol' else (20,75)
                    row['cost_guard_usd']=(inp*ri+out*ro)/1_000_000
                    ri,ro=(2,10) if model=='gpt-6.1-sol' else (10,50)
                    row['usage_priced_usd']=(inp*ri+out*ro)/1_000_000
                    row['cost_basis']='API token usage at published standard rates; reconcile dashboard for billed cost'
            write(self.folder / f'{model}-{stage}.json', self.safe(result))
            return result
        except CloudFailure as error:
            row.update(status='failed', error=str(error))
            return None
        finally:
            row['seconds'] = round(time.time() - row['started_unix'], 2)
            self.save()

    async def run(self):
        passed = []
        for model in MODELS:
            result = await self.response(model, 'inference', 'Return exactly CLOUD_READY. This is a minimal API connectivity test.')
            text = ' '.join(c.get('text', '') for item in (result or {}).get('output', [])
                            if item.get('type') == 'message' for c in item.get('content', []))
            if result and result.get('status') == 'completed' and text.strip() == 'CLOUD_READY': passed.append(model)
        if not passed:
            self.job['status'] = 'failed'
            self.save('Both Responses API inference tests failed. Saved diagnostics identify the exact requests; no audio analysis was started.')
            return
        self.save('Preparing the cached official album excerpt for automatic upload.')
        if hashlib.sha256(REFERENCE.read_bytes()).hexdigest() != REFERENCE_SHA:
            raise CloudFailure('Reference audio fingerprint differs from the selected official album recording.')
        clip = self.folder / 'sympathy-album-30-to-70s.wav'
        process = await asyncio.create_subprocess_exec('ffmpeg', '-nostdin', '-v', 'error', '-y',
            '-ss', '30', '-i', str(REFERENCE), '-t', '40', '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', str(clip),
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        await asyncio.wait_for(process.wait(), 60)
        if process.returncode: raise CloudFailure('Could not prepare the short reference excerpt.')
        clip_sha = hashlib.sha256(clip.read_bytes()).hexdigest()
        self.job['audio'] = {'source_sha256': REFERENCE_SHA, 'clip_sha256': clip_sha, 'offset_seconds': 30, 'duration_seconds': 40}
        self.save('Creating a cloud workspace and uploading the excerpt.')
        container = await self.request('POST', '/containers', {'name': 'xr18-sympathy-short-cloud-test',
            'memory_limit': '4g', 'expires_after': {'anchor': 'last_active_at', 'minutes': 20}})
        self.job['container_id'] = container['id']; self.save()
        uploaded = await self.request('POST', f"/containers/{container['id']}/files", file=clip)
        self.job['audio']['container_path'] = uploaded['path']; self.save()
        probe = self.folder / 'probe_audio.py'
        probe.write_text('''import wave, hashlib, json, sys, importlib.util, shutil
from pathlib import Path
p=Path(sys.argv[1])
with wave.open(str(p)) as w:
    data=w.readframes(w.getnframes())
    import array
    a=array.array('h',data)
    result={'sha256':hashlib.sha256(p.read_bytes()).hexdigest(), 'frames':w.getnframes(), 'rate':w.getframerate(), 'channels':w.getnchannels(), 'rms':(sum(x*x for x in a)/len(a))**.5}
result['packages']={n:bool(importlib.util.find_spec(n)) for n in ['numpy','scipy','librosa','torch','torchaudio','demucs','stable_whisper','faster_whisper']}
result['ffmpeg']=shutil.which('ffmpeg')
print(json.dumps(result))
''', encoding='utf8')
        script = await self.request('POST', f"/containers/{container['id']}/files", file=probe)
        for model in passed:
            prompt = ('Use the hosted shell to run this exact uploaded audio probe once: python ' +
                      json.dumps(script['path']) + ' ' + json.dumps(uploaded['path']) +
                      '. Report its measured JSON. Do not install anything, access the network, or infer music timings. '
                      'This tests actual cloud audio decoding, not lyric or chord accuracy.')
            result = await self.response(model, 'cloud-audio', prompt,
                [{'type': 'shell', 'environment': {'type': 'container_reference', 'container_id': container['id']}}], deadline=360)
            measured = audio_probe(result, clip_sha)
            self.job['results'][-1].update(audio_probe_passed=measured is not None, audio_measurement=measured)
            self.save()
        self.job['status'] = 'complete' if len(passed) == len(MODELS) and all(
            row.get('audio_probe_passed') for row in self.job['results'] if row['stage'] == 'cloud-audio') else 'needs_attention'
        self.save('Cloud connection comparison finished. Inspect measured audio-tool results before timing analysis; no song timings have been changed.')


async def main():
    folder = Path(sys.argv[1]).resolve()
    assert folder.parent == Path('/var/lib/xr18-studio/song-cloud-jobs')
    key = json.loads(sys.stdin.readline())['key']
    runner = Runner(key, folder)
    try:
        workflow = Path(__file__).with_name('workflow.py')
        plan = Path(__file__).with_name('workflow.json')
        if runner.job.get('mode') in ('cloud-timing', 'research') and workflow.exists() and plan.exists():
            for path in (workflow,plan):
                stat=path.stat()
                if stat.st_uid != 0 or stat.st_mode & 0o022: raise CloudFailure('Unsafe cloud workflow permissions.')
            import importlib.util
            spec = importlib.util.spec_from_file_location('xr18_cloud_workflow', workflow)
            module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
            await module.run(runner)
        else:
            await runner.run()
    except Exception as error:
        runner.job['status'] = 'failed'
        runner.save('Cloud test stopped: ' + str(runner.safe(str(error)))[:1200])


if __name__ == '__main__': asyncio.run(main())
