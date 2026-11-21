# Studio Recovery page

Open [Studio Recovery](https://xr18-soundengineer.local:8443/recovery/) to check the Pi, the main Studio app, the recording volume, the audio engine and the Windows file share. The normal Studio URL sends browsers to Recovery when the main web controller cannot serve the page. **XR18 Studio** at the top of Recovery tries the normal app again.

**Retry Drive** checks the configured mount unit and the expected USB volume. It runs the existing systemd mount with its normal options. It verifies the mounted device, filesystem, read-write mode and service-account write permission before starting Studio and the audio engine. It starts Samba only if the share was enabled. An active engine, an active file share, active Studio transport, or a mismatched or unsafe mount configuration blocks the operation. If NTFS refuses a dirty volume again, follow the [Windows recovery procedure](xrsm-71-startup-recovery.md#return-the-recording-drive-to-service).

## Pi installation

These commands apply to an existing appliance with trusted Studio HTTPS, the XR18 appliance socket and the runtime-directory fix installed. Use the live Studio hostname, certificate and port if they differ from the defaults. On a Pi without an existing nginx installation, mask its distribution service before installing the package so it does not serve its default site.

```sh
sudo systemctl mask nginx.service
sudo apt-get install --no-install-recommends nginx
sudo python3 deploy/install-recovery.py
```

The installer checks the currently served Studio HTTPS and the idle state, then configures the separate `xr18-gateway` and `xr18-recovery` services. The gateway uses the existing Studio certificate and passes normal HTTP and WebSocket traffic to the web controller over a permission-restricted Unix socket. The controller still serves the loopback HTTP port for SSH tunnels and local maintenance. The gateway sets the client address from the actual peer, and the controller accepts it only on the private socket. The Recovery page and API live outside the application release tree and can start without the active release or recording drive.

The installer restores the original direct HTTPS listener if activation fails. To roll back on an idle Pi, use the same installer and TLS arguments:

```sh
sudo python3 deploy/install-recovery.py --rollback
```

## Live verification

The gateway was installed on 21 November 2026 while `studio-20261121-xrsm-69-stem-packing` was active. Chrome opened Recovery from the regular Studio URL with `xr18-web` deliberately stopped. The checks showed the web app, engine and share offline. **Retry Drive** attempted the normal mount, received the NTFS refusal, and reported that the drive needed a Windows check. The drive stayed unmounted. The live web controller was started again. Rollback restored the original HTTPS listener before the gateway was reinstalled.

The final configuration returned an HTTPS redirect from `/` to `/recovery/` with the main app stopped. The Recovery API stayed reachable and Studio returned HTTP 200 after restart. Showtime, Personal Mix capabilities and a live WebSocket frame passed through the gateway. The local-only key setup test passed on loopback and refused to treat a LAN request with forged loopback headers as local. A cross-origin drive retry was rejected. All 950 Linux tests passed. The successful mount path is covered by simulated tests. A hardware success check requires the repaired recording volume. [XRSM-72](https://kelvinkroll.atlassian.net/browse/XRSM-72)
