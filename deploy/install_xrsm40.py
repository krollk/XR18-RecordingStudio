"""Install the pinned research release using the operator's normal Windows OpenSSH alias."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4


BASE = 'studio-20261125-xrsm-80-gap-repair'
TARGET = 'studio-20261126-xrsm-40-research-optimisation'
PACKAGE = 'xrsm40-research-optimisation.pyz'
DIGEST = '60b49efece9ca000016461d7d0334c28379d13ef59b4ce89bcfab43ba2e4d2ac'
CURRENT = Path('/opt/xr18-studio/current')
CONFIG = Path('/etc/xr18-studio.toml')
DIRECTORY = Path(__file__).resolve().parent


def check_package(path):
    if hashlib.sha256(path.read_bytes()).hexdigest() != DIGEST:
        raise ValueError('Package checksum differs from the release record.')


def studio_request(url, data=None):
    request = Request(url, data=json.dumps(data).encode() if data else None,
                      headers={'Content-Type':'application/json', 'X-Studio-Client':'1'})
    with urlopen(request, timeout=30 if data else 4) as reply:
        return json.load(reply)


def healthy(snapshot):
    appliance = snapshot.get('appliance') or {}
    return (appliance.get('available') and appliance.get('current') == TARGET
            and appliance.get('previous') == BASE and appliance.get('job', {}).get('state') != 'running'
            and snapshot.get('state') == 'idle' and snapshot.get('engine_online') is True
            and CURRENT.resolve().name == TARGET)


def install():
    import tomllib
    check_package(DIRECTORY/PACKAGE)
    with CONFIG.open('rb') as config:
        port = tomllib.load(config)['studio'].get('port', 8080)
    api = f'http://127.0.0.1:{port}/api/'
    state = studio_request(api+'status')
    if healthy(state):
        print('Already active and healthy:', TARGET)
        return
    if CURRENT.resolve().name != BASE:
        raise ValueError('Unexpected active release. Inspect Studio Setup before proceeding.')
    if state.get('state') != 'idle' or state.get('engine_online') is not True:
        raise ValueError('The recorder must be idle with the engine online.')

    subprocess.run(['sudo', 'python3', str(DIRECTORY/PACKAGE)], check=True)
    if CURRENT.resolve().name != BASE:
        raise ValueError('The active release changed during staging. Check Studio Setup.')
    print('Requesting guarded installation through Studio.', flush=True)
    try:
        studio_request(api+'appliance', {'action':'update', 'release':TARGET, 'confirmed':True})
    except HTTPError as error:
        raise ValueError(f'Studio declined the update ({error.code}): '
                         + error.read(1024).decode(errors='replace')) from error
    except (OSError, URLError):
        print('Update acknowledgement unavailable. Checking the outcome without resubmitting.')
    deadline = time.monotonic()+150
    while time.monotonic() < deadline:
        time.sleep(2)
        try:
            state = studio_request(api+'status')
        except (OSError, URLError):
            continue
        job = (state.get('appliance') or {}).get('job') or {}
        if job.get('state') == 'failed':
            raise ValueError('Studio reported: '+str(job.get('message')))
        if healthy(state):
            print('Verified active release:', TARGET)
            print('Recorder idle. Engine online. Previous release:', BASE)
            return
    raise ValueError('Installation outcome unconfirmed. Check the active release in Studio Setup.')


def send():
    check_package(DIRECTORY/PACKAGE)
    remote = '.xrsm40-'+uuid4().hex
    host = 'xr18'
    ssh = ['ssh', '-o', 'StrictHostKeyChecking=yes', '-o', 'ConnectTimeout=8']
    subprocess.run([*ssh, host, 'umask 077 && mkdir '+remote], check=True)
    subprocess.run(['scp','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=8',
                    PACKAGE, Path(__file__).name, host+':'+remote+'/'], cwd=DIRECTORY, check=True)
    subprocess.run([*ssh,'-t', host, 'python3 '+remote+'/install_xrsm40.py --on-pi'], check=True)
    # These are the two files just uploaded to this invocation's private directory.
    subprocess.run([*ssh,host,'rm -f '+remote+'/'+PACKAGE+' '+remote+'/install_xrsm40.py && rmdir '+remote],
                   check=False)


if __name__ == '__main__':
    try:
        if sys.argv[1:] == ['--on-pi']:
            install()
        elif not sys.argv[1:]:
            send()
        else:
            raise ValueError('Unexpected arguments.')
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
