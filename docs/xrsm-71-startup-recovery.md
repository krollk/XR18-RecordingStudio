# Recording-drive startup recovery

The web controller uses `/run/xr18-studio` for its lock beside the audio engine socket. The installer registers a systemd tmpfiles rule so the directory exists at boot before either service starts. The engine preserves the directory when it stops. The engine and Samba still require the recording-drive mount. With the drive offline, the controller can serve the interface and report the outage if `xr18-studio` cannot write to the bare mountpoint.

## November 2026 incident

On 21 November the Pi booted, but `ntfs3` refused to mount the dirty recording volume. The engine and Samba failed to start because the mount failed. The web controller was independently enabled and repeatedly failed with `226/NAMESPACE` because its shared runtime directory did not exist. A no-write NTFS probe also reported that `$MFTMirr` and `$MFT` disagreed at record 3. The cause of that filesystem inconsistency is unknown.

The Pi received `/etc/tmpfiles.d/xr18-studio.conf` and an `xr18-engine.service.d/runtime-directory.conf` drop-in containing `RuntimeDirectoryPreserve=yes`. Its existing web unit was already independent of the engine and drive mount. After creating the directory and restarting the web service, Windows Chrome opened the Recording screen and showed **Drive unavailable** and **Engine offline**. Normal HTTPS returned 200 for the page and status endpoint. The Library API returned 409 with `Recording drive is not mounted`. The engine and share were inactive, and the bare mountpoint was empty and unwritable by the service account. The Pi continued serving application release `studio-20261121-xrsm-69-stem-packing`.

On the Pi, `systemd-analyze verify` accepted both rendered installer units, and tmpfiles accepted the directory rule. Isolated systemd tests accepted a missing path, an unwritable bare mountpoint and a mounted test filesystem. They rejected a writable bare directory. All 59 focused Linux tests passed for storage, HTTP, the recorder service, appliance controls and sharing. The live check exercised a web-service start with the drive offline. A subsequent full Pi boot and recording with the repaired drive are still pending. [XRSM-71](https://kelvinkroll.atlassian.net/browse/XRSM-71)

If either appliance override must be reverted, move the two incident files outside their systemd configuration directories and run `sudo systemctl daemon-reload`. Only restart services once the valid recording volume is mounted and the recorder is idle with live routing restored. Removing the tmpfiles rule can bring back the boot outage on an appliance that still uses the original web unit.

## Return the recording drive to service

1. Shut down the Pi before disconnecting the recording drive. Connect the drive directly to Windows, identify its drive letter, and copy readable recordings first if there is no current backup.
2. Run `chkdsk X: /f` from an elevated Windows Terminal, replacing `X:` with that drive’s letter. Review the output and safely eject the drive. If Windows reports repairs it could not complete or physical I/O errors, leave the drive offline. [Microsoft CHKDSK documentation](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/chkdsk)
3. Reconnect the drive to the Pi and boot. Check the mounted UUID and read-write state, the engine and share status, then the Studio Library. Verify recording readiness with an expendable test take before relying on it for a session.

For a read-only check from the Pi shell:

```sh
journalctl -b -u mnt-xr18.mount -u xr18-engine -u xr18-web --no-pager
journalctl -b -k --grep='ntfs3|I/O error' --no-pager
findmnt --mountpoint /mnt/xr18 -o TARGET,UUID,FSTYPE,OPTIONS
systemctl is-active xr18-web xr18-engine smbd
```
