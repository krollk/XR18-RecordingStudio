#!/usr/bin/env bash
set -euo pipefail
if [[ $EUID -ne 0 || $# -lt 2 || $# -gt 3 ]]; then
  echo "Usage: sudo bash deploy/install.sh DRIVE_UUID /mnt/xr18 [hw:CARD=XR18,DEV=0]" >&2
  exit 1
fi
drive_uuid=$1
drive_path=$2
audio_device=${3:-hw:CARD=XR18,DEV=0}
[[ $drive_uuid =~ ^[A-Za-z0-9-]+$ && $drive_path =~ ^/mnt/[A-Za-z0-9_-]+$ && $audio_device =~ ^hw:[A-Za-z0-9_=,-]+$ ]] || { echo "Invalid UUID, mount path, or ALSA device" >&2; exit 1; }
mountpoint -q "$drive_path" || { echo "Mount the recording filesystem at $drive_path first; see README.md." >&2; exit 1; }
actual_uuid=$(findmnt -n -o UUID --target "$drive_path")
[[ $actual_uuid == "$drive_uuid" ]] || { echo "The mounted drive UUID does not match." >&2; exit 1; }
drive_type=$(findmnt -n -o FSTYPE --target "$drive_path")
[[ $drive_type == ext4 || $drive_type == ntfs3 ]] || { echo "Use an ext4 filesystem or the kernel ntfs3 driver; FUSE mounts are not supported." >&2; exit 1; }
[[ $(stat -c %d "$drive_path") != $(stat -c %d /) ]] || { echo "Refusing to use the root filesystem." >&2; exit 1; }
export DEBIAN_FRONTEND=noninteractive
apt-get -o Acquire::Retries=3 -o DPkg::Lock::Timeout=60 update
apt-get -o Acquire::Retries=3 -o DPkg::Lock::Timeout=60 install -y --no-install-recommends g++ cmake make pkg-config libasound2-dev libsndfile1-dev nlohmann-json3-dev python3-venv ffmpeg alsa-utils rsync
id xr18-studio &>/dev/null || useradd --system --user-group --no-create-home --shell /usr/sbin/nologin xr18-studio
usermod -a -G audio xr18-studio
source_path=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
install -d /opt/xr18-studio
if [[ $source_path != /opt/xr18-studio ]]; then
  for entry in CMakeLists.txt pyproject.toml studio engine deploy README.md; do
    rsync -a --exclude=__pycache__ "$source_path/$entry" /opt/xr18-studio/
  done
fi
cmake -S /opt/xr18-studio -B /opt/xr18-studio/build -DCMAKE_BUILD_TYPE=Release
cmake --build /opt/xr18-studio/build -j2
python3 -m venv /opt/xr18-studio/.venv
/opt/xr18-studio/.venv/bin/pip install /opt/xr18-studio
# Change only the recording root's ownership, never existing takes or drive contents.
if [[ ! -e $drive_path/recordings ]]; then
  install -d -o xr18-studio -g xr18-studio -m 0750 "$drive_path/recordings"
fi
runuser -u xr18-studio -- test -w "$drive_path/recordings" || { echo "xr18-studio needs write permission on $drive_path/recordings" >&2; exit 1; }
# ext4 has persistent ownership; NTFS uses the uid/gid/umask mount options.
if [[ $drive_type == ext4 ]]; then
  chgrp xr18-studio "$drive_path"
  chmod g+rwx "$drive_path"
fi
runuser -u xr18-studio -- test -w "$drive_path" || { echo "The service needs write access to the mount root (for NTFS configure gid and umask)." >&2; exit 1; }
python3 - "$drive_uuid" "$drive_path" "$audio_device" <<'PY'
import json
from pathlib import Path
import sys
import tomllib
uuid, mount, device = sys.argv[1:]
config = Path('/etc/xr18-studio.toml')
mixer_ip = ""
if config.exists():
    mixer_ip = tomllib.loads(config.read_text()).get('studio', {}).get('mixer_ip', '')
    config.with_suffix('.toml.previous').write_bytes(config.read_bytes())
config.write_text(f'''[studio]
host = "0.0.0.0"
port = 8080
drive = {json.dumps(mount)}
require_mount = true
drive_uuid = {json.dumps(uuid)}
socket = "/run/xr18-studio/engine.sock"
engine = "/opt/xr18-studio/build/xr18-engine"
device = {json.dumps(device)}
sample_rate = 48000
reserve_bytes = 536870912
minimum_minutes = 10
mixer_ip = {json.dumps(mixer_ip)}
''')
for name in ('xr18-engine', 'xr18-web'):
    text = Path(f'/opt/xr18-studio/deploy/{name}.service').read_text()
    Path(f'/etc/systemd/system/{name}.service').write_text(text.replace('@DRIVE@', mount).replace('@DEVICE@', device))
PY
install -m 0644 /opt/xr18-studio/deploy/xr18-studio.tmpfiles.conf /etc/tmpfiles.d/xr18-studio.conf
systemd-tmpfiles --create /etc/tmpfiles.d/xr18-studio.conf
systemctl daemon-reload
systemctl enable xr18-engine.service xr18-web.service
systemctl restart xr18-engine.service
systemctl start xr18-web.service
echo "XR18 Studio installed. Open http://$(hostname).local:8080 on the local network."
echo "Verify routing and run the hardware acceptance test before relying on recordings."

