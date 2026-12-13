# Recording Studio · Combined reliability release

13 December 2026 · [XRSM-122](https://kelvinkroll.atlassian.net/browse/XRSM-122) · [Deployment fix](https://github.com/krollk/XR18-RecordingStudio/commit/5c6f663de346b81a2dc2e48013b2021e1cbb495c)

The appliance accepted `studio-20261213-xrsm111-122-reliability`. It combines [P1](xrsm-111-117-appliance-reliability.md), [P2](xrsm-118-120-p2.md) and [P3](xrsm-121-supportability.md). This entry supersedes the earlier off-device deployment status. Reload open Studio tabs once to load the new assets.

## Installed configuration

- Studio and its native engine run from the new application directory. Recovery, the appliance helper and Windows sharing run separately. The shared gateway and XR Personal Mix pages were preserved.
- The Windows share now allows guest reads only, on the previously permitted networks. Use direct SMB on port 445. Legacy NetBIOS discovery is disabled. The old failed nmbd state remained visible after it was disabled. No client write or deletion was attempted.
- **System status → Boot history and diagnostics** opens Recovery. If Studio will not open, use `/recovery/#diagnostics` on the Pi HTTPS address. The [operator guide](xrsm-121-supportability.md) explains the report. Only the current boot had been observed at handoff.
- **The configured independent backup destination was unavailable.** The application fallback and host rollback files reside on the same Pi and cannot replace a separate copy of the recordings.

## Release evidence

The build started with the verified P0 tree. All 23 replaced Python modules matched their expected baselines after line ending normalisation, including the installed version of the song history module. One additional Python module, the tested Pi-layout UI and the new ARM executable were included. The existing worker and older hashed assets were retained. The source archive uses [85ee11f](https://github.com/krollk/XR18-RecordingStudio/commit/85ee11f06afed59b02b66dec9c644138725af8af) with the separately verified XRSM-122 correction. The first candidate was withdrawn before activation. The revised candidate differs inside the application manifest only in its build record.

| Item | SHA-256 |
| --- | --- |
| Initial overlay, native sources and host inputs | `5cfa632778ddfcdc05b219604201fe379cf7b8cf3a974c28cdd70608c11cf8bf` |
| Corrected appliance helper | `4fc0f8fac3b12d43ca94deca1b8bb2467d41a9b293aa96cd063f35edd820b78e` |
| Rebuilt host archive including that helper | `9230d82cc6b3b83a63b13220c13834b93e50373a4269f7bf1814dbc7907d3d04` |
| Installed ARM engine | `5efc282038057747631f01bd4153fcbc03f4e553d8d05ce648607784b384a519` |
| Installed release manifest, 129 entries | `44b6a671e732485e64bf4900dc99be5d989ddb82b46b8d864a0be09f28ccccfb` |
| Installed build record | `da5988d7770c4ef6d734e896d8d142a225d9076751e6023d5ebaf8bff960a439` |
| P0 release manifest, 124 entries | `74f09dd79934475dbef3a4d84bc98ab526c53b3a07c9d3bbb0a77fc8ed290ab7` |
| Private host rollback inventory | `d627bd29915b3a78f6768818d6407e4785a9646e60c233b01aa3bd953c3bdd2f` |

## Checks and correction during installation

Before activation, the controller and direct native socket both reported idle. A retained song preview had no running transport or song clock. There was no active capture, unresolved Return Live, pending routing journal, active export or SMB session. The volume UUID matched and Studio had write access. Two independent query-only XR18 reads agreed on the desk and all 86 standard recording parameters, including 17 live selectors. The same checks passed again after the switch.

The first host check stopped the update. Recovery falsely reported a read-only drive. The prior Recovery files were restored and P0 remained active. A second diagnostic attempt reproduced the discrepancy and restored those files again. The actual appliance service lacked effective permission to change user ID. Its `runuser` process failed before testing the drive. A temporary service reproduced the failure. The corrected helper asks systemd to run only a bounded write-permission test as the Studio account. A launcher failure is unverified. The probe correctly distinguished the mounted drive from a restricted directory. The service's privileges were unchanged.

The corrected readiness checks passed under the same service restrictions. Studio accepted a single guarded application update. The helper reported acceptance approximately 6.5 seconds after submission. This includes the acknowledgement delay and polling. A first post-switch check still saw an unsettled job status. Subsequent controller and helper checks showed completion, a clear pending journal and the correct rollback pointer.

## Test results

- **Automated checks.** Nine cases reproduced the faulty behaviour before correction. All 268 targeted cases passed after correction. The full Linux suite passed 1,603 tests in 295.09 seconds. One audio-window test skipped in the default environment and passed separately with the optional audio dependencies. This does not check musical accuracy.
- **Native engine.** Compiled on the Pi in a low-priority service without network or audio-device access. A separate simulated process used a private socket and memory-backed scratch files with the live engine socket and recording mount inaccessible. Manual Stop released writer ownership. Each of 18 simulated tracks contained 25,600 frames. No simulated overruns were reported.
- **Active files.** The live engine executable and controller working directory resolved to the new release. All seven on-disk fingerprint groups matched via the Studio service account and via the Recovery report. Both application manifests verified. HTTPS requests with certificate validation returned the expected Studio entry point, static assets and Recovery files.
- **Phone and network.** A 390-pixel-wide Chromium viewport on the LAN used the Pi's pinned TLS public key. It opened Setup, System status and Recovery, verified a diagnostic download, and received 16 healthy idle status snapshots. The harness blocked three non-GET requests and sent no WebSocket messages. XR Personal Mix capabilities returned XR18 and six destinations. This check did not exercise pairing or recalls.
- **Idle timing.** Five sequential browser requests per endpoint took 17–39 ms for Studio status and 223–330 ms for Recovery status. A separate 30.9-second check of 13 HTTPS Studio samples on the Pi observed a maximum reported console read age of 959 ms and four distinct Recovery observations. USB was detected and power reported healthy. These measurements do not establish live mixing latency.
- **Supervision.** Web, engine, appliance, Recovery, gateway, share controller and smbd were active with zero automatic restarts. The sampled post-activation journals contained no Python tracebacks, user-switch errors or logged HTTP 500, 502, 503 or 504 responses. The earlier nmbd failure was outside this group.
- **Sharing.** The tested guest connected without listing recordings. The effective share was read-only with empty write and admin overrides and symlink traversal disabled. The server process saw a read-only mount, while the host retained the intended read-write UUID. No network allowlist was widened.

## Recovery and remaining tests

1. The verified application fallback is `studio-20261213-xrsm106-110-gig-guards`. Before attempting rollback, confirm Stop and live routing, resolve pending writes, check backup status and use **Restore previous release** in Setup. Verify the selected release, controller, native engine, drive and live inputs afterwards. Do not rely on the rollback receipt alone.
2. Application rollback does not restore host files. The root-only inventory is `/var/lib/xr18-appliance/host-before-studio-20261213-xrsm111-121-reliability/rollback.json`. Its adjacent `files/` tree contains the originals. The inventory records 17 host paths, five previously absent, and service states. This path retains the first candidate's name. The corrected helper was installed after that snapshot.
3. For a separate host failure, verify the saved hashes, preserve the new history and restore only affected files with their recorded ownership and modes during controlled maintenance. Reload systemd and check the helper sockets, Recovery and Studio. Keep the read-only share policy if rolling back Studio. If reverting the original writable Samba configuration becomes necessary, isolate guest access and keep sharing disabled. Do not replace the shared gateway or overwrite release pointers by hand.
4. Retest with disposable media and a separate destination. Outstanding work includes a full-duration 18-channel USB run under competing Room Control and Personal Mix activity, independent backup and restore, offline cold starts, delayed LAN and Windows client behaviour, and an application rollback rehearsal on staging hardware. No live recording, playback, mixer writes, reboot, forced application failure or real user-data restore was performed.
