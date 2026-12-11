#!/usr/bin/env python3
"""Install a DNS-only resolver for Studio on the reserved practice LAN address."""
import argparse
from ipaddress import IPv4Address
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("hostname")
parser.add_argument("pi", type=IPv4Address)
parser.add_argument("upstream", type=IPv4Address)
args = parser.parse_args()
if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.duckdns\.org", args.hostname):
    parser.error("Supply the full Studio Duck DNS hostname.")
if args.pi == args.upstream or not args.pi.is_private:
    parser.error("Supply the Pi's reserved LAN IP and a separate upstream resolver.")

unit = "xr18-practice-dns.service"
config = Path("/etc/xr18-studio/practice-dns.conf")
content = f"""# Studio practice LAN, with DHCP provided by the router.
listen-address={args.pi}
bind-dynamic
pid-file=
no-hosts
no-resolv
server={args.upstream}
local=/{args.hostname}/
host-record={args.hostname},{args.pi}
server=/_acme-challenge.{args.hostname}/{args.upstream}
"""
service = Path("/etc/systemd/system") / unit
source = Path(__file__).with_name(unit)
if (config.exists() and config.read_text() != content) or (service.exists() and service.read_bytes() != source.read_bytes()):
    parser.exit(1, "Existing practice DNS settings differ. Inspect them before updating.\n")
with tempfile.NamedTemporaryFile(mode="w", dir=config.parent) as candidate:
    candidate.write(content)
    candidate.flush()
    subprocess.run(["/usr/sbin/dnsmasq", "--test", "--conf-file=" + candidate.name], check=True)
config.write_text(content)
config.chmod(0o644)
shutil.copyfile(source, service)
service.chmod(0o644)
subprocess.run(["systemctl", "daemon-reload"], check=True)
subprocess.run(["systemctl", "enable", "--now", unit], check=True)
