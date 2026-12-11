# Install Studio on Raspberry Pi

The quick start installs the same Studio build as the
[original Pi release](https://github.com/krollk/XR18-RecordingStudio/releases/tag/studio-20261201-xrsm97-member-menu).
That release also contains the verified ARM64 recovery archive.

## Start setup

Boot a fresh Raspberry Pi OS Lite (64-bit) system, connect the XR18 and recording
drive by USB, and sign in to the Pi over SSH. Paste this block into the Pi's
terminal.

```sh
sudo apt-get update && sudo apt-get install -y git alsa-utils &&
git clone --single-branch --branch studio-20261202-quick-start \
  https://github.com/krollk/XR18-RecordingStudio.git "$HOME/xr18-studio-setup" &&
sudo python3 "$HOME/xr18-studio-setup/deploy/quick-start.py"
```

When GitHub prompts, enter your GitHub username and use a personal access token
with read access to the private repository as the password. Setup then lists
eligible ext4 and NTFS volumes by device, size and label. Enter the number for
your recording drive. If the Pi has several LAN addresses or XR18 devices,
choose the one you want to use. Studio uses the Pi's hostname with `.local` added.
Reserve the selected address on your router so the certificate stays valid.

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
`/var/lib/xr18-studio-install/install.log`. After correcting the problem, run
the launcher again. It uses the saved settings and checkpoints.

```sh
sudo python3 "$HOME/xr18-studio-setup/deploy/quick-start.py"
```

For unattended provisioning with known values, use
`sudo python3 deploy/install-appliance.py --help` from the source checkout.

The managed updater keeps the initial package as `before-appliance` and restores
it if activation fails. Select a rollback release while idle under
**Setup → System & recovery → Updates & rollback**. Recovery setup restores
direct HTTPS if its gateway cannot start.
[Recovery rollback](xrsm-72-recovery-page.md#pi-installation)

For the original Pi, the previous release is `studio-20261128-xrsm94-save-exit`.
The GitHub recovery archive carries the application files and original engine.
Machine configuration, certificates, credentials and recording data are
restored separately.
