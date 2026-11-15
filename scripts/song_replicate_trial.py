"""Bounded hosted-model trial. Pi performs HTTP, cropping and validation only.

The existing $5 job ledger is authoritative. An uncertain POST is never replayed.
No credentials or response logs containing credentials are written or printed.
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

import aiohttp

JOB = Path('/var/lib/xr18-studio/song-cloud-jobs/e4f174a5-32d1-41ad-b376-a8e353b4db1e/job.json')
FOLDER = JOB.parent / 'replicate'
ORIGIN = 'https://api.replicate.com/v1'
MODELS = {
    'vocals': 'cjwbw/demucs',
    'transcribe': 'victor-upmeet/whisperx',
    'crosscheck': 'cureau/force-align-wordstamps',
    'chords': 'triadmusic/chord-detection-cnn-lstm',
    'qwen': 'twangodev/qwenasr',
    'scribe': 'elevenlabs/scribe-v2',
}
RATES = {'gpu-t4': .000225, 'cpu': .000100, 'cpu-small': .000025, 'gpu-a100-large': .0014}
HARDWARE = {'vocals': 'gpu-t4', 'transcribe': 'gpu-a100-large', 'crosscheck': 'cpu', 'chords': 'gpu-t4', 'qwen': 'gpu-t4', 'scribe': 'audio-minutes'}
CAP = 2.0


def save(path, value):
    tmp = path.with_suffix('.pending')
    with tmp.open('w', encoding='utf8') as file:
        json.dump(value, file, indent=2, ensure_ascii=False, allow_nan=False)
        file.flush(); os.fsync(file.fileno())
    tmp.replace(path)


def reservation(job, amount):
    if not math.isfinite(amount) or amount <= 0:
        raise ValueError('Invalid reservation')
    budget = job['budget']
    if budget['id'] != 'sympathy-5usd-20261112' or budget['limit_usd'] != 5:
        raise ValueError('The existing budget must be retained')
    rows = job['results']
    shared = sum(r.get('cost_guard_usd', 0) for r in rows)
    provider = sum(r.get('cost_guard_usd', 0) for r in rows if r.get('provider') == 'replicate')
    if shared + budget['compute_reserve_usd'] + amount > budget['limit_usd']:
        raise ValueError('Existing $5 budget would be exceeded; nothing submitted')
    if provider + amount > CAP:
        raise ValueError('Replicate trial allocation would be exceeded; nothing submitted')


def persist_row(row):
    # A single locked controller may poll several cloud jobs concurrently.
    # Reload before each result write so one completion cannot erase another.
    current=json.loads(JOB.read_text())
    index=next(i for i,r in enumerate(current['results']) if r['stage']==row['stage'])
    if current['results'][index]['request_sha256']!=row['request_sha256']:
        raise ValueError('Ledger identity changed')
    current['results'][index]=row
    save(JOB,current)


async def request(session, method, path, *, payload=None, form=None, deadline=None):
    if not re.fullmatch(r'/(account|files|models/[a-z0-9_-]+/[a-z0-9_-]+(?:/predictions)?|predictions(?:/[a-z0-9]+(?:/cancel)?)?)', path):
        raise ValueError('Unsupported Replicate endpoint')
    headers = {'Cancel-After': str(deadline)+'s'} if deadline else {}
    async with session.request(method, ORIGIN+path, headers=headers, json=payload,
                               data=form, allow_redirects=False) as response:
        raw = bytearray()
        async for chunk in response.content.iter_chunked(16384):
            raw.extend(chunk)
            if len(raw) > 8 * 1024 * 1024: raise ValueError('Oversized API response')
        if response.status >= 300:
            # Never echo arbitrary response bodies or request headers.
            raise ValueError('Replicate HTTP '+str(response.status))
        return json.loads(raw)


async def preflight(session):
    account = await request(session, 'GET', '/account')
    results = {'account': account.get('username'), 'models': {}}
    for name, model in MODELS.items():
        cached = FOLDER/(name+'-model.json')
        metadata = json.loads(cached.read_text()) if cached.exists() else await request(session, 'GET', '/models/'+model)
        version = metadata.get('latest_version') or {}
        results['models'][name] = {'model': model, 'version': version.get('id'),
            'hardware': HARDWARE[name],
            'schema': version.get('openapi_schema'), 'visibility': metadata.get('visibility')}
        save(FOLDER/(name+'-model.json'), metadata)
    save(FOLDER/'preflight.json', results)
    print(json.dumps({'account': results['account'], 'models': {k: {'version': v['version'],
        'input': v['schema']['components']['schemas']['Input'],
        'output': v['schema']['components']['schemas']['Output']} for k,v in results['models'].items()}}, indent=2))


async def upload(session, path):
    if not path.is_file() or path.stat().st_size > 25*1024*1024:
        raise ValueError('Missing or oversized audio input')
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    cached = FOLDER/('file-'+digest+'.json')
    if cached.exists():
        result = json.loads(cached.read_text())
    else:
        form = aiohttp.FormData()
        form.add_field('content', path.read_bytes(), filename=path.name,
                       content_type='application/octet-stream')
        result = await request(session, 'POST', '/files', form=form)
        save(cached, result)
    print(json.dumps({'file_id': result['id'], 'bytes': path.stat().st_size,
                      'sha256': digest, 'urls': result['urls']}))
    return result


async def predict(session, spec):
    stage, model = spec['stage'], spec['model']
    if model not in MODELS or not re.fullmatch(r'[a-z0-9-]{1,80}', stage):
        raise ValueError('Unknown stage/model')
    if spec['hardware'] != HARDWARE[model]: raise ValueError('Hardware differs from published model page')
    deadline = spec['deadline_seconds']
    if type(deadline) is not int or not 5 <= deadline <= 900:
        raise ValueError('Invalid processing deadline')
    meta = json.loads((FOLDER/(model+'-model.json')).read_text())
    if meta.get('visibility') != 'public': raise ValueError('Only public inference is allowed')
    version = meta['latest_version']['id']
    payload = {'version': version, 'input': spec['input']}
    fixed_cost = None
    if model == 'scribe':
        duration = spec.get('audio_seconds')
        if type(duration) not in (int, float) or not math.isfinite(duration) or not 0 < duration <= 600:
            raise ValueError('Verified audio duration required for minute billing')
        # Published model price, checked 2026-11-12: $0.003667 per started minute.
        fixed_cost = math.ceil(duration/60) * .003667
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    job = json.loads(JOB.read_text())
    row = next((r for r in job['results'] if r['stage'] == stage), None)
    output = FOLDER/(stage+'.json')
    if row:
        if row['request_sha256'] != fingerprint: raise ValueError('Stage inputs changed')
        if row.get('status') in ('succeeded', 'failed', 'canceled', 'aborted'):
            print(json.dumps({'cached': True, 'stage': stage, 'status': row['status'],
                              'cost_guard_usd': row['cost_guard_usd']})); return
        if not row.get('prediction_id'):
            raise ValueError('Uncertain previous submission; no retry permitted')
        result = await request(session, 'GET', '/predictions/'+row['prediction_id'])
    else:
        if job.get('status') == 'running' and job.get('execution') != 'replicate-cloud-trial':
            raise ValueError('Another workflow is active')
        rate = RATES.get(spec['hardware'])
        # Queue time is included in Cancel-After. Extra 20% + $0.01 is retained
        # for cancellation/accounting lag until observed processing usage arrives.
        reserved = (fixed_cost if fixed_cost is not None else rate * deadline) * 1.2 + .01
        reservation(job, reserved)
        row = {'provider': 'replicate', 'model': MODELS[model], 'version': version,
            'stage': stage, 'status': 'submitting', 'request_sha256': fingerprint,
            'budget_id': job['budget']['id'], 'reserved_usd': reserved,
            'cost_guard_usd': reserved, 'rate_per_second': rate,
            'deadline_seconds': deadline, 'created_unix': time.time()}
        if fixed_cost is not None:
            row.update(audio_seconds=duration, price_per_started_minute_usd=.003667,
                       expected_usage_usd=fixed_cost, pricing_url='https://replicate.com/elevenlabs/scribe-v2#pricing')
        job['results'].append(row)
        job.update(status='running', execution='replicate-cloud-trial',
                   message='Cloud music trial: '+stage)
        save(JOB, job)
        endpoint = '/models/'+MODELS[model]+'/predictions' if model == 'scribe' else '/predictions'
        sent = {'input': spec['input']} if model == 'scribe' else payload
        result = await request(session, 'POST', endpoint, payload=sent, deadline=deadline)
        # Save server response before updating the shared ledger.
        save(output, result)
        row['prediction_id'] = result['id']; persist_row(row)
    print(json.dumps({'stage': stage, 'prediction_id': row['prediction_id'],
                      'status': result['status']}), flush=True)
    while result['status'] in ('starting', 'processing'):
        save(output, result)
        if time.time() > row['created_unix'] + row['deadline_seconds'] + 60:
            await request(session, 'POST', '/predictions/'+row['prediction_id']+'/cancel')
            raise ValueError('Deadline exceeded; cancellation requested; reservation retained')
        await asyncio.sleep(5)
        result = await request(session, 'GET', '/predictions/'+row['prediction_id'])
    save(output, result)
    row['status'] = result['status']
    elapsed = (result.get('metrics') or {}).get('predict_time')
    if fixed_cost is not None and result['status'] == 'succeeded':
        units=(result.get('metrics') or {}).get('generic_output_count')
        if type(units) in (int,float) and math.isfinite(units) and units>=0:
            fixed_cost=units*.003667
            row['returned_billable_minutes']=units
        row.update(usage_priced_usd=fixed_cost, cost_guard_usd=fixed_cost*1.2+.001,
                   cost_basis='Verified input duration rounded up to whole minutes at published price; invoice reconciliation pending')
    elif fixed_cost is None and type(elapsed) in (int, float) and math.isfinite(elapsed) and elapsed >= 0:
        cost = elapsed * row['rate_per_second']
        row.update(predict_time_seconds=elapsed, usage_priced_usd=cost,
                   cost_guard_usd=max(cost*1.2+.001, .001),
                   cost_basis='Returned processing seconds at published hardware rate; billing reconciliation pending')
    persist_row(row)
    print(json.dumps({'stage': stage, 'status': row['status'],
        'predict_time_seconds': elapsed, 'usage_priced_usd': row.get('usage_priced_usd'),
        'output_type': type(result.get('output')).__name__, 'artifact': str(output)}), flush=True)


async def main():
    import fcntl
    from replicate_connection import read_token
    os.umask(0o077)
    FOLDER.mkdir(exist_ok=True)
    with (FOLDER/'controller.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        token = read_token()
        async with aiohttp.ClientSession(headers={'Authorization': 'Bearer '+token},
                timeout=aiohttp.ClientTimeout(total=90, connect=15), trust_env=False) as session:
            command = sys.argv[1]
            if command == 'preflight': await preflight(session)
            elif command == 'upload': await upload(session, Path(sys.argv[2]))
            elif command == 'predict': await predict(session, json.loads(Path(sys.argv[2]).read_text()))
            else: raise ValueError('Unknown operation')


if __name__ == '__main__':
    try: asyncio.run(main())
    except Exception as error:
        # Our ValueErrors contain static status messages, never credentials.
        print(str(error) if type(error) is ValueError else type(error).__name__, file=sys.stderr)
        raise SystemExit(1)
