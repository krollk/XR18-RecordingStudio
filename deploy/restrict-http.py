#!/usr/bin/env python3
"""Keep Studio HTTP on loopback while requiring HTTPS on every network interface.

Installs a dedicated nftables table and boot service. Existing firewall tables
are not flushed or changed. HTTPS must validate before any rule is installed.
"""
import argparse
import json
import os
from pathlib import Path
import ssl
import subprocess
import tempfile
from urllib.request import urlopen


def run(*args):
    return subprocess.run(args, check=True, text=True, capture_output=True).stdout.strip()


def create(path, content):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    with os.fdopen(descriptor, 'w') as output:
        output.write(content)
        output.flush()
        os.fsync(output.fileno())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--https-address', default='192.168.0.163')
    parser.add_argument('--https-port', type=int, default=8443)
    parser.add_argument('--http-port', type=int, default=8080)
    args = parser.parse_args()
    if os.geteuid() != 0: parser.error('Run as root on the Pi')
    if not (1 <= args.http_port <= 65535 and 1 <= args.https_port <= 65535) or args.http_port == args.https_port:
        parser.error('Use distinct valid HTTP and HTTPS ports')
    import ipaddress
    address = str(ipaddress.IPv4Address(args.https_address))
    context = ssl.create_default_context(cafile='/etc/xr18-studio/pki/ca.crt')
    with urlopen(f'https://{address}:{args.https_port}/api/status', context=context, timeout=8) as response:
        assert response.status == 200 and json.load(response)['engine_online']
    nft = '/usr/sbin/nft'
    assert Path(nft).is_file()
    rules_path = Path('/etc/xr18-studio/http-local.nft')
    service_path = Path('/etc/systemd/system/xr18-http-local.service')
    dependency_path = Path('/etc/systemd/system/xr18-web.service.d/http-local.conf')
    for path in (rules_path, service_path, dependency_path):
        if path.exists() or path.is_symlink(): raise RuntimeError(f'Existing configuration requires inspection: {path}')
    tables = json.loads(run(nft, '-j', 'list', 'tables'))
    assert not any(item.get('table', {}).get('name') == 'xr18_local_http' for item in tables['nftables'])
    rules = f'''# Studio HTTP is permitted only through loopback (including SSH tunnels).
# Reapply only this dedicated table; preserve all other firewall tables.
add table inet xr18_local_http
flush table inet xr18_local_http
table inet xr18_local_http {{
    chain input {{
        type filter hook input priority -10; policy accept;
        iifname != "lo" tcp dport {args.http_port} counter reject with tcp reset
    }}
}}
'''
    service = f'''[Unit]
Description=Restrict XR18 plain HTTP to loopback
After=nftables.service
Before=xr18-web.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart={nft} -f {rules_path}
ExecReload={nft} -f {rules_path}
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
CapabilityBoundingSet=CAP_NET_ADMIN

[Install]
WantedBy=multi-user.target
'''
    # Syntax/kernel validation is read-only and precedes the live mutation.
    with tempfile.NamedTemporaryFile(mode='w', suffix='.nft') as candidate:
        candidate.write(rules)
        candidate.flush()
        run(nft, '--check', '-f', candidate.name)
    before_pid = run('systemctl', 'show', 'xr18-web', '-p', 'MainPID', '--value')
    create(rules_path, rules)
    create(service_path, service)
    dependency_path.parent.mkdir(exist_ok=True)
    create(dependency_path, '[Unit]\nRequires=xr18-http-local.service\nAfter=xr18-http-local.service\n')
    run('systemd-analyze', 'verify', str(service_path))
    run('systemctl', 'daemon-reload')
    run('systemctl', 'enable', '--now', 'xr18-http-local.service')
    assert run('systemctl', 'is-active', 'xr18-http-local.service') == 'active'
    assert run('systemctl', 'is-enabled', 'xr18-http-local.service') == 'enabled'
    with urlopen(f'http://127.0.0.1:{args.http_port}/api/status', timeout=8) as response:
        assert response.status == 200
    with urlopen(f'https://{address}:{args.https_port}/api/status', context=context, timeout=8) as response:
        assert response.status == 200
    after_pid = run('systemctl', 'show', 'xr18-web', '-p', 'MainPID', '--value')
    assert before_pid == after_pid, 'Unexpected web-service restart'
    print(json.dumps({'http_network_access': 'blocked', 'http_loopback': 'available',
                      'https_verified': True, 'boot_service_enabled': True,
                      'web_service_pid_unchanged': True, 'web_service_pid': after_pid}))


if __name__ == '__main__': main()
