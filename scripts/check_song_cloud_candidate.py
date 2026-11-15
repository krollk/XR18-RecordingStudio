"""Read-only Pi preflight. No credentials, inference, uploads or model downloads."""
import hashlib
import json
from pathlib import Path
import urllib.error
import urllib.request

JOB = Path('/var/lib/xr18-studio/song-cloud-jobs/e4f174a5-32d1-41ad-b376-a8e353b4db1e/job.json')
AUDIO = Path('/var/lib/xr18-studio/song-local-jobs/96c74017-4aa2-4c80-bcd4-168a830a2143/reference.webm')
EXPECTED_SHA = '4749555b1f7d052f70402b19eb72ed12af30f706c940893043542b4d69aec0ea'


def main():
    job = json.loads(JOB.read_text(encoding='utf-8'))
    budget = job['budget']
    guard = sum(row.get('cost_guard_usd', 0) for row in job['results'])
    reserve = budget['compute_reserve_usd']
    request = urllib.request.Request('https://api.replicate.com/v1/account',
                                     headers={'User-Agent': 'XR18-RecordingStudio/cloud-preflight'})
    # An unauthenticated request establishes connectivity, not usable model access.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=15) as response:
            http_status = response.status
    except urllib.error.HTTPError as error:
        http_status = error.code
    except (OSError, urllib.error.URLError):
        http_status = None
    result = {
        'budget_id': budget['id'], 'job_status': job['status'],
        'budget_limit_usd': budget['limit_usd'],
        'prior_usage_guard_usd': round(guard, 9),
        'retained_setup_reserve_usd': reserve,
        'available_under_guard_usd': round(budget['limit_usd'] - guard - reserve, 9),
        'audio_sha256_matches': hashlib.sha256(AUDIO.read_bytes()).hexdigest() == EXPECTED_SHA,
        'audio_bytes': AUDIO.stat().st_size,
        'replicate_unauthenticated_http_status': http_status,
        'replicate_access_verified': False,
        'paid_requests': 0, 'uploads': 0, 'local_models_run': 0,
    }
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
