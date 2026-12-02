# Install Studio `studio-20261201-xrsm97-member-menu`

This release brings together the XRSM-94 Studio baseline and the XRSM-97 Member
profiles navigation deployed to the Pi on 1 December 2026. The checkout includes
the production browser assets and the sources for the active research workers.
The installer builds the native engine for the machine it runs on. The GitHub
release also carries a checksummed copy of the original Pi application bundle,
including the original ARM64 engine, for recovery and file comparison.

## Install the recorder

Start on 64-bit Raspberry Pi OS Lite with the XR18 connected by USB. Follow the
[drive and ALSA setup](../README.md#pi-installation) to mount the recording drive
at `/mnt/xr18`, make it writable by the service, and identify the exact ALSA
hardware device. The installer checks the existing filesystem and mount UUID.

For a replacement Pi or boot card, back up the existing configuration, Studio
state and recording drive first. Drive contents, user data, certificates, and
provider credentials stay in their respective backups and are restored
separately. Run the base installer on the fresh system.

```sh
sudo apt-get update
sudo apt-get install -y git curl alsa-utils
git clone --branch studio-20261201-xrsm97-member-menu --single-branch \
  https://github.com/krollk/XR18-RecordingStudio.git
cd XR18-RecordingStudio

recording_uuid=$(findmnt -n -o UUID --mountpoint /mnt/xr18)
arecord -l
sudo bash deploy/install.sh "$recording_uuid" /mnt/xr18 hw:CARD=XR18,DEV=0
sudo systemctl is-active xr18-engine.service xr18-web.service
curl --fail --silent --show-error http://127.0.0.1:8080/api/status
```

Replace `hw:CARD=XR18,DEV=0` with the exact device on your Pi. Confirm the status
reports `engine_online: true` and no storage error. The initial install serves
HTTP on port 8080. Keep setup on your trusted local network and complete HTTPS
before configuring credentials. Set the mixer address and apply the normal
[recording checks](../README.md#hardware-acceptance-test) with an expendable take
before using the installation at a rehearsal.

## Enable managed releases and Recovery

Run these steps with the recorder idle. They provision the managed release,
including the matching research worker where configured, using the engine
already compiled by the installer.

```sh
install -D /opt/xr18-studio/build/xr18-engine build/xr18-engine
sudo python3 deploy/manage-releases.py install
sudo python3 deploy/manage-releases.py stage --source "$PWD" \
  --id studio-20261201-xrsm97-member-menu --label "Studio XRSM-97 Member profiles" \
  --research-worker
sudo python3 deploy/manage-releases.py activate studio-20261201-xrsm97-member-menu
```

Set up the certificate and native HTTPS using
[Song lookup and local HTTPS](openai-and-https.md#https-on-the-pi). Use the new
Pi's hostname and LAN addresses. Once HTTPS works, use the configured Pi IPv4
address in the loopback-only HTTP setup. Then install Recovery using the same
hostname as the certificate.

```sh
sudo apt-get install -y --no-install-recommends nftables
sudo python3 deploy/restrict-http.py --https-address YOUR-PI-IPV4
sudo systemctl mask nginx.service
sudo apt-get install -y --no-install-recommends nginx
sudo python3 deploy/install-recovery.py --hostname YOUR-PI-HOSTNAME
```

Trust the new Pi's CA on your browser device, load Studio over HTTPS on port
8443, and open `/recovery/`. Configure [the local audio verification
environment](pi-audio-verification.md) if you use that worker. Samba sharing,
practice-network DNS and optional speech models are configured separately.

## Rollback

Managed setup saves the initial installed package as `before-appliance`. Select
it under **Setup → System & recovery → Updates & rollback** while idle to roll
back and keep the recordings drive in place. On the original Pi, the previous
release recorded for this rollout is `studio-20261128-xrsm94-save-exit`.
Recovery's gateway can be rolled back independently with the
[Recovery installer](xrsm-72-recovery-page.md#pi-installation).
