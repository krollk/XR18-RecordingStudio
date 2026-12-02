# Install Studio `studio-20261201-xrsm97-member-menu`

This release combines the Studio source and research workers from the running
Pi. Its recovery archive contains the original ARM64 engine and the complete
application bundle, checked against the active Pi's release manifest.

## Run the installer

Use a fresh 64-bit Raspberry Pi OS Lite system on your trusted recording LAN.
Connect the XR18 and the existing recording drive. Note the filesystem UUID,
the Pi's assigned LAN IPv4 address, and the XR18 ALSA device name. Reserve the
Pi's address on your router so the address and certificate stay valid.

```sh
sudo apt-get update
sudo apt-get install -y git alsa-utils
lsblk -o NAME,FSTYPE,UUID,MOUNTPOINTS
arecord -l
git clone --branch studio-20261201-xrsm97-member-menu --single-branch \
  https://github.com/krollk/XR18-RecordingStudio.git
cd XR18-RecordingStudio
sudo python3 deploy/install-appliance.py \
  --drive-uuid YOUR-DRIVE-UUID \
  --address YOUR-PI-LAN-IPV4 \
  --hostname xr18-soundengineer.local \
  --device hw:CARD=XR18,DEV=0
```

Substitute your actual values. Use `--mixer-ip YOUR-XR18-LAN-IPV4` to configure a
known mixer address. When omitted, the installer uses an empty mixer address
and leaves the mixer setup to Studio.

The installer verifies and mounts the ext4 or NTFS recording filesystem.
It adds a boot mount entry if needed and preserves compatible entries and
existing recordings. It installs the build and runtime packages, builds the
engine, installs and checks the Python package, activates the managed release,
and sets up HTTPS, Recovery, and LAN hostname advertisement. It checks the
enabled services, drive access, Studio status, the WebSocket, Recovery API, and served UI files.

Install the public CA certificate on each browser device. The installer prints
the address and CA export command. Open Studio over HTTPS on port 8443 and
check the XR18 before the first recording. For a replacement boot card, back up
the original settings, state, song library and recordings. Restore those
separately. [Certificate setup](openai-and-https.md#https-on-the-pi) ·
[Hardware acceptance test](../README.md#hardware-acceptance-test)

The standard install includes the research worker code. Local audio analysis
models, hosted provider credentials, speech voices, Windows file sharing and
practice-network DNS depend on your setup. Configure those separately if you
use them. [Local audio setup](pi-audio-verification.md) ·
[Windows file sharing](../README.md#windows-guest-file-share)

## Resume or roll back

If a step fails, the installer reports the stage and keeps its log at
`/var/lib/xr18-studio-install/install.log`. Correct the reported problem and
rerun the same command from the same release. Completed stages are recorded in
`/var/lib/xr18-studio-install/progress.json`. A completed install can be checked
again with the same command.

The managed updater keeps the initial package as `before-appliance` and restores
it if activation fails. Select a rollback release while idle under
**Setup → System & recovery → Updates & rollback**. Recovery setup restores
direct HTTPS if its gateway cannot start.
[Recovery rollback](xrsm-72-recovery-page.md#pi-installation)

For the original Pi, the previous release is `studio-20261128-xrsm94-save-exit`.
The GitHub recovery archive carries the application files and original engine.
Machine configuration, certificates, credentials and recording data are
restored separately.
