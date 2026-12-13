# Choosing a backup drive in Recording Studio

[XRSM-123](https://kelvinkroll.atlassian.net/browse/XRSM-123) covers the picker. [XRSM-113](https://kelvinkroll.atlassian.net/browse/XRSM-113) covers backup and recording qualification.

## From a phone or tablet

1. Open **Setup → Storage & backups → Verified backups** while Studio is idle. **Ready** means the chosen drive is enabled and available. **Browse saved backups** shows what has actually been copied.
2. Tap **Choose drive** or **Change drive**. A saved drive carries a **Saved** label. Check the filesystem, capacity and free space. The path is there to distinguish similarly named mounts. You don't need to type it.
3. Select the independent drive or NAS, check **Enable backups**, then tap **Save changes**. **Cancel** discards the selection. To disable a missing destination, clear **Enable backups** and save.
4. Use **Check storage** to check the saved drive again. If it is missing, connect the configured disk and tap **Refresh drives** in the picker. A replacement disk needs a fresh selection and save. Do not unplug a mounted disk during use.
5. When there is time after a session, use **Back up now**. Wait for verification, browse the snapshot and run **Test restore** with enough temporary free space. **Rescue settings only** omits recordings and Songs. Recovered devices need to pair again.

**Plan backups for a break when you do not need Room Control or recording.** Studio pauses Room Control polling and blocks recording during a backup. The mixer status can go stale even if the physical routing has not changed. Keep the drive connected. Wait for completion, then check that the mixer is online and the inputs are live before resuming. If the job has to stop, use **Cancel operation** and wait for idle. A cancelled copy is not a verified snapshot.

Choosing a destination does not start a copy or schedule backups. A previous drive's completed job cannot establish that a new drive contains a verified copy. Unbound legacy successes are hidden. Existing snapshots remain browsable on their original media.

## Drive discovery and protection

The idle-only `POST /api/backup-destinations` lists already mounted filesystems under `/mnt` and `/media`. It neither formats nor mounts a newly attached device. The server reuses the backup writer's checks for the recording disk, Pi system disk, writable mount and filesystem identity. Unusable choices show a reason. A NAS must already be mounted and writable from Studio's service namespace. Listing a NAS cannot establish physical independence of its remote storage.

A shared worker scans outside the transport lock. Callers time out after five seconds. A blocked OS mount probe may outlive that deadline. Other scans reuse the outstanding worker. The picker sends an opaque drive token and settings revision to the existing save endpoint. The service checks both before changing settings. Old clients can still use the original endpoint. Public status omits the mount source. The service keeps the actual volume identity in its local settings.

## Appliance setup on 13 December 2026

After the owner reformatted the old 2 TB drive, a read-only exFAT check passed. A dedicated `mnt-xr18backup.mount` and `99-xr18-backup.rules` bind the disk by filesystem UUID at `/mnt/xr18backup`. The mount is optional and uses the Studio service account, private file and directory masks, no device nodes, no set-ID and no execution. A web service drop-in allows writes to this mount. The recording drive at `/mnt/xr18` and the system card are separate. No fstab changes were made.

The mount and device rule passed configuration checks. In Studio's mount namespace, the service account wrote and read back a temporary 64 KiB sample with a matching SHA-256, replaced a JSON file atomically, synced the directory and removed its temporary files. Studio saved the enabled destination and reported 2,000,344,317,952 bytes free and zero snapshots at setup. This check used no recording or member data.

The former settings and configuration inventory are retained privately on the appliance under `/var/lib/xr18-appliance/backup-destination-before-xrsm113-exfat/`. Software rollback leaves the new drive selection intact. To retire this mount separately, first disable backups while idle and confirm no backup or restore is running. An administrator can then stop the optional mount, remove only its rule, unit and `xr18-web.service.d/backup-volume.conf`, reload the device rules and systemd, and recheck service permissions at the next safe restart. The old destination was unavailable. Do not re-enable it without checking the disk.

## Verification and remaining work

Both the repository frontend and the appliance layout built and type-checked. All 101 Node tests and ten browser scripts passed on the repository build. Seven browser scripts passed on the appliance layout. The picker ran at 390 and 1280 pixels wide with simulated missing, protected, replaced and eligible disks and a NAS. It preserved a cancelled choice, invalidated stale selections, kept the action buttons clear of warnings and issued no backup command. The appliance fixture passed 95 targeted Linux tests including the six new picker regressions.

The full isolated Linux suite passed 1,609 tests. One test was skipped for missing librosa and passed separately with the audio verification environment. The staging archive contains the two backend changes and the frontend built on the Pi's existing layout base (`9c07128`, applying the frontend changes since `70fb018`). It includes release verification inputs. The appliance package retains the existing ARM engine, host helpers, research worker and earlier hashed assets. Source and asset bytes were checked against the test fixtures.

The operator reserved a full backup, isolated restore and sustained recording exercise for rehearsal. Cold boot with the disk present or absent, a later reconnect, a real NAS and power-loss behaviour have not been tested. A writable, empty disk does not protect any recordings yet.

## Installed release on 13 December 2026

After the operator returned the desk to live inputs, Studio accepted `studio-20261213-xrsm123-backup-picker`. This resolves the earlier deployment hold below. The picker comes from [ec07c87](https://github.com/krollk/XR18-RecordingStudio/commit/ec07c8744d1a2eb11e2b485941d4d7690233307c). The existing ARM engine and host services were retained. Activation restarted Studio and the engine. No mixer settings were changed by the deployment.

- Before activation, Studio and the engine were idle with no armed take, pending routing recovery, active jobs or Windows share clients. The recording and backup volumes matched their saved identities. Two XR18 reads agreed on all 86 recording profile values, including all 17 live selectors. Both existing release manifests verified.
- After activation, the new release verified against its 132-file manifest. The release manifest SHA-256 is `0d4d3cc344a3493ea411a806ba01795eb9a62f875db633938b7fcc4751f0c3c5`. All seven build components matched. Both running processes resolved to the new release. The seven checked services were active with zero automatic restarts. Studio and Recovery reported idle capture and live routing. Repeated XR18 reads still matched. Windows guest access remained read-only.
- The Studio and Recovery assets served over HTTPS matched the tested files. Chromium sessions at 390 and 1280 pixels wide opened the installed picker, refreshed, cancelled and browsed the empty history. Both showed the saved 2 TB exFAT destination, the disabled recording drive and no previous-drive success. The browser checks allowed only reads, including the three backup inspection requests. Neither sent WebSocket commands or saved settings.
- The service account repeated the temporary 64 KiB write, sync and readback check after restart. The exFAT disk was enabled and available with zero saved backups at installation. A separate full backup started after the installed picker checks. The deployment did not start or cancel it. The progress counter advanced and Studio reported stale mixer status during the backup. Check the snapshot result separately. Full backup and restore qualification remains part of XRSM-113.

For software rollback, the previous release `studio-20261213-xrsm111-122-reliability` was selectable and its 129-file manifest verified. Use the appliance rollback control only while idle with the mixer safely live. After rollback, check the active release, drive access and live inputs. No rollback was triggered.

## Earlier deployment hold on 13 December 2026

Tested and pushed. Deployment held before transfer. Virtual soundcheck was in use. After playback stopped, Studio still reported playback routing with Return Live available and Recovery still required a return. The current XRSM-111 to 122 and previous XRSM-106 to 110 manifests verified. The 2 TB disk remains enabled and available in the existing release. No candidate was staged on the Pi and no mixer change or restart was made. After the operator uses Return Live, repeat the idle, routing and rollback checks before activation and verify the installed picker.
