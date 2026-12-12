# XRSM-104: replacement NTFS recording stick

## Scope and observed failure

On 12 December 2026 the owner replaced the recording HDD with a SanDisk USB stick by copying its files. The owner reports that the Pi only starts when the stick is unplugged and plugged in afterwards.

SSH inspection found a Raspberry Pi 4 Model B Rev 1.1 running its operating system from microSD. The stick was detected but unmounted. `/etc/fstab`, Studio's `drive_uuid`, and `/usr/local/libexec/xr18-share-check` still referred to the absent HDD. The boot journal recorded mount dependency failures and the audio engine and Samba were inactive. Studio and the HTTPS gateway were running. This establishes the recording-volume mismatch; it does not establish the cause of the reported failure to boot with USB attached. The earlier intermittent boot investigation remains [XRSM-75](https://kelvinkroll.atlassian.net/browse/XRSM-75).

## Configuration applied

A root-only backup of `/etc/fstab`, `/etc/xr18-studio.toml`, and `/usr/local/libexec/xr18-share-check` was saved on the Pi under `/var/backups/xr18-usb-20261212T211222Z`. The three active files now refer to the replacement volume's verified NTFS serial/UUID. The recording mount remains `/mnt/xr18`, and its existing NTFS3 options, group access, `nofail`, and device timeout were retained. The separate `/mnt/sandisk` backup destination was not repurposed as a backup onto the recording stick itself.

No drive was formatted and no existing recording files were edited. The Pi application release remains `studio-20261211-xrsm103-songs-recovery`; this was a storage configuration change, not an application release or bootloader update. The configuration backups remain private on the Pi and are not committed.

## Filesystem checks

The stick mounted read-only and contained the expected recordings and hidden metadata directories. `ntfsfix --no-action` passed its limited checks. A subsequent normal NTFS3 writable mount was refused with `volume is dirty and "force" flag is not set!`. The mount was not forced. The web controller was restarted and remained available while the recording engine and Samba stayed inactive.

The owner then connected the stick directly to Windows. Its full NTFS serial matched the Pi volume. Windows identified it as `G:` and the original HDD as `F:` for this connection. These letters must be identified again on future connections.

A recursive comparison found 2,375 recording files on each volume, with no missing files or size mismatches and 31,969,595,274 bytes on each. SHA-256 hashes matched for `.songs.json`, `.shows.json`, `..songs.history.json`, and `..shows.history.json`. This compares all recording filenames and sizes and those four metadata files; the audio file contents were not all hashed.

Windows reported the volume was not dirty before CHKDSK. Administrator `chkdsk G: /f` then exited 0 and reported no filesystem problems or repairs. The subsequent dirty query also reported clean. The reason for the earlier Linux dirty-volume rejection is not established. This is not a full flash-capacity, surface, or sustained-write test. [Microsoft CHKDSK reference](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/chkdsk) · [Kernel NTFS3 options](https://docs.kernel.org/filesystems/ntfs3.html)

## Validation and remaining work

After the owner reconnected the stick to the Pi, a normal NTFS3 read-write mount succeeded with the replacement UUID and existing permissions. The recording engine, web controller and Samba all became active. Studio reported idle, engine online, no storage error, and 208,234,160,128 free bytes. The private configuration backup was present. The Studio account wrote, flushed, read back and renamed a unique 1 MiB disposable file in about 0.051 seconds, then removed it. This is a functional file-operation check, not a sustained throughput benchmark.

The actual `GET /api/sessions` route returned 200 and listed both copied recording sessions. A local Samba guest directory listing passed and showed `recordings`. A controlled restart was requested after checking idle transport, inactive returns and exports, and mounted storage. Both SSH and HTTPS subsequently timed out with the stick attached. The operating-system boot stage has not yet been observed, so this is recorded as failed remote reachability, not proof of a specific firmware or kernel fault. The storage identity correction and Windows check did not resolve the reported startup symptom. Pending checks:

- Startup with the stick already attached, and SSH reachability.
- Recording and playback acceptance on the actual stick. No musical-accuracy or long-session claim has been made.

The separate backup volume was unavailable during inspection. Copy verification against the original HDD is not evidence of a working automatic backup destination.

## Rollback

When the recorder is idle, stop `xr18-web`, `xr18-engine` and `smbd`, and unmount `/mnt/xr18` if mounted. Restore `0-fstab`, `1-xr18-studio.toml`, and `2-xr18-share-check` from the private backup to their original paths, preserving their permissions. Run `systemctl daemon-reload`. Shut down before replacing the USB stick with the original HDD, then boot and verify the mounted identity and service state. Restoring configuration alone cannot repair an absent or damaged drive. The backup's three file copies were verified present; a live rollback was not performed.

[XRSM-104](https://kelvinkroll.atlassian.net/browse/XRSM-104) · [Earlier startup recovery](xrsm-71-startup-recovery.md)
