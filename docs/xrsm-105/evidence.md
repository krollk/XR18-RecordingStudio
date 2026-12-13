# Evidence and test notes

[XRSM-105 review](../xrsm-105-headless-review.md) · [Operator card](operator.md) · [Hardware trials](qualification.md)

## What was checked

The target was the installed release `studio-20261211-xrsm103-songs-recovery` on 13 December 2026. SSH used the existing trusted host key. No credentials were stored in this report. I did not initiate capture, playback, routing, controller actions, writes to the recording volume, maintenance, repairs, reboot, service restarts or deployment. The live checks used existing status interfaces and system counters. No recording names, audio, member details, raw logs or private configuration were retained in the deliverables.

- **Release integrity.** All 121 entries in the active release manifest matched the corresponding installed files by SHA-256. No extra Python modules were found in that release. This checks consistency with the on-device manifest, not independent provenance or the installed system helpers outside the release tree.
- **Traceability.** Reconstructed 119 of 121 hashes locally from Git content and packaging conventions, allowing the deployed line endings and the generated empty audio-tools initializer. The [integrated source](https://github.com/krollk/XR18-RecordingStudio/tree/739e9fc) matches the Room, service, storage, web, profile, Songs and Showtime modules. The deployed song-version code and current UI assets correspond to the [Pi-specific build](https://github.com/krollk/XR18-RecordingStudio/tree/9c07128). Two retained bundles match [the prior UI](https://github.com/krollk/XR18-RecordingStudio/tree/0cf02f6). The HTML entry point and native ARM executable matched their installed manifest, but I did not reconstruct their exact bytes from these revisions. Local native tests used a Linux build of the source, not the ARM binary.
- **Earlier evidence.** [XRSM-104](https://github.com/krollk/XR18-RecordingStudio/blob/6fee390/docs/xrsm-104-usb-recording-drive.md) recorded a successful power-on and restart with the stick on the black USB 2 port and approximately 30 seconds of 18-channel capture with no reported overrun. That result predates this review. The time at which the mixer was physically switched on in the current boot is unknown. The original blue-port symptom is unexplained. Historical work on [startup](https://kelvinkroll.atlassian.net/browse/XRSM-75), [mount failure](https://kelvinkroll.atlassian.net/browse/XRSM-71), [trusted offline access](https://kelvinkroll.atlassian.net/browse/XRSM-84) and [external backup](https://kelvinkroll.atlassian.net/browse/XRSM-7) retains its own acceptance criteria.

### Observed boot

| Elapsed since Linux started, rounded | Event on this boot |
| --- | --- |
| 8.2 s | Recording volume mounted |
| 10.1 s | Audio engine unit active |
| 13.5–13.8 s | Recovery, web, SSH and gateway units active |
| 19.4 s | NetworkManager wait-online finished and the Samba name service started |
| 110.1–110.6 s | Samba name service timed out, then file sharing became active |
| 167.0 s | NetworkManager recorded Ethernet carrier |
| 172.4–172.6 s | Address lease and successful Ethernet activation |
| 194.3 s | Initial network clock synchronisation |
| 323.6 s | XR18 USB product first appeared in the kernel log |

Ordering uses monotonic timestamps. Wall-clock entries initially appeared to span two calendar dates. Activation does not tell us when an HTTPS client could first open Studio, and this timeline excludes any wait before Linux. No logged cause establishes whether a cable, switch, router, power sequencing or a Pi fault delayed this link. The device had no retained journal for the previously reported failed boot. The Samba timeout explains a delay to the share on this boot and does not explain a total Studio outage.

The review PC has a local hosts mapping to the home-side address. The Pi was on Ethernet on the separate recording LAN. Successful access from this PC cannot establish that an unconfigured phone can resolve the hostname offline. Test the actual QR hostname, local DNS, client trust and certificate renewal before relying on them away from home.

### Capture and recovery constraints

The [native source](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/engine/main.cpp#L226-L314) separates capture and disk writes. At 48 kHz, 128 full blocks of 1,024 frames represent about 2.73 seconds of audio. This is a theoretical capacity, not available stall tolerance. Occupancy, short reads and sync latency matter. A queue-full error, USB timeout or write failure can occur without increasing the ALSA xrun count. Counters reset at transport boundaries. Idle queue and sync values cannot qualify a drive. A 480 Mbit/s USB link is a negotiated signalling rate, not sustained file throughput.

The [storage checks](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/studio/storage.py#L137-L168) guard the mount, identity, write access and reserve. The [backup inventory](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/studio/backups.py#L185-L250) begins with the recording drive even though profile and Room documents live in separate appliance state. It covers complete takes and selected documents and assets. The [restore function](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/studio/backups.py#L320-L351) restores an individual take with associated mix or annotation files. It does not restore the whole library, Room, member profiles, pairing credentials or appliance configuration. A separate full recovery procedure is needed. Verify a separate destination and re-pairing process. Profile availability through Studio and [direct mobile mixing](../personal-mix-profiles.md) are separate dependencies.

The installed [appliance helper](https://github.com/krollk/XR18-RecordingStudio/blob/8fb27ac/deploy/appliance-control.py#L374-L405) matched Git revision `8fb27ac` after line-ending normalisation. The current [repository helper](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/deploy/appliance-control.py#L374-L406) differs in the readiness wait during release activation. The installed version tries 30 times with a one-second request timeout and half-second sleeps. With immediate refusals it gives up after roughly 15 seconds. The newer helper uses a 90-second monotonic deadline. Using separate local fixtures, the installed version passed 36 of 37 appliance tests and **failed the simulated 35-second web startup**, reverting the candidate. The repository version passed the same case. This is an update-path risk, not an explanation for ordinary boot delays. The previous release `studio-20261211-xrsm102-output-eq` matched all 119 manifest hashes on the Pi. No live rollback or data compatibility trial was performed. This review introduces no executable change on the Pi and requires no appliance rollback. Removing the documentation commit would remove only the report and isolated probes.

## Live evidence

**Pi 4 Model B Rev 1.1 · 13 December 2026 · 13:11:14–13:26:14 UTC.** One SSH session sampled for 900.1 seconds on the same boot. The controller was idle and unarmed at all 91 ten-second observations. No client activity was deliberately generated beyond diagnostic reads during this baseline. A read-only manifest check occurred during the window. The separate request series and library inventory followed it. Other users and background processes were not controlled.

| Observation | Measured result |
| --- | --- |
| Host CPU, 90 interval deltas from `/proc/stat` | Mean busy 2.58%, maximum interval 3.96%. Mean idle 97.41%. I/O wait mean 0.003%, maximum 0.15%. Busy excludes idle and I/O wait. |
| Processes | Web averaged 6.75% of one core, engine 0.18%. Resident memory was 56.40–56.65 MiB and 3.74 MiB respectively. |
| Memory and temperature | Minimum available RAM 3,511 MiB. Swap usage zero. Temperature 58.43–61.35 °C. |
| Power | All 16 one-minute firmware checks returned `0x0`. Studio returned Healthy 89 times and Unavailable twice. Those two missing readings establish neither a power fault nor a healthy reading at that instant. |
| Recording drive | NTFS3 mounted read/write, about 208.16 GB free of 250.31 GB, 512 MiB configured reserve. No physical read or write sectors on the recording device during the baseline. The microSD recorded about 5.51 MiB read and 0.05 MiB written. |
| Engine | All 91 responses reported a non-simulated idle engine, USB detected, 48 kHz, console online, recording routing and no outstanding Return Live. No reported transport, engine or storage errors. Frames, xruns, queue high-water and sync maximum stayed zero because no capture was active. |
| Supervision | Web, engine, gateway, Recovery and SMB had the same active process IDs and zero automatic restarts at all 16 checks. Web and engine restart on failure after 3 seconds, gateway and Recovery after 2 seconds. None had a systemd watchdog interval. |
| Bounded logs | In the current boot, 521 kernel and 1,396 combined application, engine, gateway and Recovery journal lines were examined by pattern. No matching xrun, USB reset/disconnect, I/O error, undervoltage, OOM kill, traceback or failed-result text in those selections. The separate Samba name service timeout is documented above. Only one boot was listed, and the persistent crash directory was empty. |
| Library | Three sessions, 16 complete takes, all 48 kHz. No listed incomplete or pending generation attempts. Longest listed take about 470 seconds, longest with 18 channels about 371 seconds. These include historical work. Metadata alone cannot prove audio continuity or identify which medium originally captured a take. |
| Backup and share | Backups enabled, prior job marked complete but destination unavailable in all 91 samples. The independent mount was absent. A complete job flag does not establish a usable current copy. Sharing was active and the installed share configuration permits guest writes. No SMB transaction or backup job was requested. |

### Response measurements

Times in milliseconds, rounded. The baseline measured full loopback status reads. Follow-up reads were sequential, with 400 ms spacing for repeated requests. Pi loopback used Python HTTP reads. The Windows client reused one HTTPS client with certificate validation. The initial HTTPS status took 79.28 ms and is separate from subsequent requests. These are different request paths and connection conditions. Subtraction would not isolate network latency.

| Request | Count | Median | Range |
| --- | ---: | ---: | ---: |
| Pi status during baseline | 91 | 3.60 | 3.33–48.75 |
| Pi status follow-up | 10 | 3.37 | 3.31–3.62 |
| Pi session list | 5 | 6.53 | 3.75–7.89 |
| Pi take lists, one per session | 3 | 5.81 | 5.63–31.05 |
| Pi Recovery status | 5 | 112.73 | 112.02–180.88 |
| PC to Studio HTTPS status | 10 | 18.49 | 14.40–30.26 |
| PC to Recovery HTTPS status | 5 | 118.18 | 117.43–123.97 |

Baseline status p95 was 6.59 ms using nearest rank. The follow-up full status body was 27,430 bytes in the final sample. The appliance listed 213 releases. One receive-only `/ws?compact_status=1` connection received 61 idle status messages. Time to first message was 60.85 ms. Across 60 gaps the median was 202.61 ms, p95 207.90 ms, range 106.00–283.58 ms. This is the regular status stream, not fader response, Room metering, audio latency or a browser rendering measurement.

The PC requested Studio and Recovery using both documented names with the TLS connection directed to the known Pi address. All four page reads returned 200 with no-store. The ten served UI files matched the manifest. Both entry pages for Studio matched the installed HTML. Its main JS and CSS names and whitespace-stripped digest match the Pi build in Git. The local certificate advertised expiry on 9 November 2027 and the practice hostname certificate on 25 February 2027. The renewal timer was listed, DNS and Avahi were active. Renewal, real offline DNS and phone trust remain untested.

### Live discrepancy to fix

Recovery repeatedly returned **drive unverified** while Studio reported no storage error. The mounted UUID agreed with the recording entry in the filesystem table. The live unit reported `What=/dev/sda1`, the same source as the active mount. The helper requires literal equality to `/dev/disk/by-uuid/<configured UUID>` before it inspects the mount. That comparison fails for this spelling. The active type was NTFS3 and the observed option keys contained none of the helper's prohibited flags. The configured device timeout was 10 seconds. I did not read private configuration values or perform a write test.

The observed mismatch is sufficient to account for this diagnostic. It does not establish storage corruption. Both check and retry were unavailable, as would also be appropriate with services running. Preserve the strict checks for wrong volumes, ambiguous or absent devices, unsupported filesystems, unsafe options and active writers. Verify the intended mount configuration separately from a running kernel device name. The deployed Recovery API and JavaScript matched the reviewed sources after normalising line endings.

## Isolated fault tests

**37 characterisation cases reproduced their expected observations.** Several intentionally assert hazardous behaviour in this build. Their passing result means the problem reproduced. It does not certify the build. The tests use temporary storage, local HTTP/WebSocket and UDP fixtures, a fake mixer, fake engine and injected faults. Fake capture writes synthetic audio at Stop. No physical XR18, Pi or production material was used.

| Cases | Observed outcome | Evidence |
| --- | --- | --- |
| 13 Room and soundcheck | All seven destinations reproduced the unrelated input increase. Removing the master adjustment preserved the external cut. A changed identity at the same address received one pending edit before detection. Detected blackout, dropped readback and an external change during release did not cause blind replay in their respective controls. Failed playback left USB selected. A failed Return Live retained recovery state for a later successful retry. | [Room probes](probes/test_review_room.py) · [target calculation and verification](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/studio/room.py#L156-L244) · [poll order](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/studio/room.py#L308-L348) · [routing recovery](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/studio/service.py#L472-L507) |
| 9 capture and restart | Abrupt browser loss and mixer UDP blackout retained the active generation. Room readiness fell while general console status stayed online. Reserve exhaustion and pre-replacement write failure protected the prior take. Persistent failure left an attempt labelled recording. A post-replacement sync error and restart removed old audio. Graceful close committed. Successful orphan handling allowed a separate recovered copy. A failed initial Stop allowed idle and recording states to coexist. | [Capture probes](probes/test_review_capture.py) · [startup](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/studio/service.py#L187-L217) · [Stop](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/studio/service.py#L1287-L1314) · [rename and sync](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/studio/storage.py#L26-L54) · [commit and recovery](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/studio/storage.py#L355-L408) |
| 10 profiles and Songs | Concurrent edits conflicted safely. Losing the member response or failing the mirror could leave a committed mix. A malformed profile broke management listing but another member could still save. During a stalled preview a second member waited while Showtime responded. Single journal faults and a lost acknowledgement were distinguishable via save recovery. Two mirror failures hid the current song. Removing the test drive directory produced the same reads as an empty library, blocked writes and returned the original content after reattachment. | [Member and Songs probes](probes/test_review_members.py) · [profile lock](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/studio/personal_mix.py#L173-L284) · [mirror comparison](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/studio/edits.py#L64-L81) · [write order](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/studio/edits.py#L130-L151) |
| 2 ownership and patching | A fake engine accepted Start but lost its reply. The controller reported idle, labelled the attempt incomplete and still reported a recording engine after three polls. Arm replaced a custom input assignment and a USB send before Start. Disarm did not restore them. | [Ownership probes](probes/test_review_ownership.py) · [arm and start](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/studio/service.py#L1030-L1103) · [routing profile](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/studio/routing.py#L62-L76) |
| 1 Recovery predicate | With other fields held constant the helper accepted the UUID alias spelling and rejected the kernel device spelling. The live checks above establish the identity relationship. The test alone checks only string handling. | [Mount probe](probes/test_review_mount.py) · [mount check](https://github.com/krollk/XR18-RecordingStudio/blob/8fb27ac/deploy/appliance-control.py#L183-L198) |
| 2 dispatch timing | The recording monitor called a synchronous drive check on the same event loop that dispatches Room writes. A ready, simulated sender ran after 0.17 ms in the control and 250.30 ms with an imposed 250 ms delay in the combined run. One observation per condition. This demonstrates coupling, not typical hardware latency. | [Delay probe](probes/test_review_latency.py) · [recording monitor](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/studio/service.py#L1431-L1479) · [Room sender](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/studio/room_transport.py#L86-L105) |

**Other checks.** Linux on the review computer built the native engine from source and passed 318 selected pytest cases with the repository’s deployment helper, including simulated native audio, routing, Recovery, backups, commit durability, archive access and failed release activation. Node 20.19.5 passed 30 frontend cases covering live command loss, meter freshness, touch, groups and input gain queues. These were selected suites, not all project tests. No physical phone, XR Personal Mix installation, power cycle, real mixer packets, sustained flash benchmark, production restore or independent musical timing assessment was involved.

### Repeating the software checks

Use a disposable Linux checkout with the [project test dependencies](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/.github/workflows/test.yml), Python 3.12 and loopback available. The review used Git blobs from `739e9fc` for the tests, native source and matching backend, `9c07128` for the deployed `studio/song_versions.py` and current UI build, plus the packaged worker files. Two extra main-branch storage modules absent on the Pi were omitted. The [packager](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/deploy/manage-releases.py#L22-L64) shows how worker paths map to source. No installer is required. Keep the six probe files from this report beside the checkout and copy them into that disposable checkout's `tests/` to use its fixtures.

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=RelWithDebInfo
cmake --build build -j2
python3 -B -m pytest -q -s -p no:cacheprovider tests/test_review_*.py
# Bash expands the list of selected existing test modules.
python3 -B -m pytest -q -p no:cacheprovider tests/test_{service,native,appliance,recovery,console,personal_mix,room_control,soundcheck,routing,auto_routing,document_durability,storage,http,library,workflow_release,performance_reads,song_versions,usb_audio,room_exports,showtime}.py
```

For the browser control logic, use the `9c07128` Pi frontend checkout with its locked dependencies installed. Run from the repository root.

```sh
node --test tests/live-commands.test.mjs tests/room-meters.test.mjs tests/fader-touch.test.mjs tests/group-levels.test.mjs tests/group-order.test.mjs tests/input-gain-queue.test.mjs
```

For the separate installed-helper comparison, repeat `tests/test_appliance.py` with `deploy/appliance-control.py` from `8fb27ac` in the disposable checkout. Expect the delayed readiness case to fail as documented above. For future fixes, invert the assertions that currently pin undesirable outcomes. Keep the positive controls and add the corresponding [physical trials](qualification.md).
