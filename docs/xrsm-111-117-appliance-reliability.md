# Recording Studio P1 reliability changes

**13 December 2026. Off-device candidate only.** The Pi still runs the XRSM-106 to XRSM-110 release. No P1 files were staged or installed on it. No recording, playback, mixer adjustment, backup, service change or restart took place on the rig.

The [original review](xrsm-105-headless-review.md) lists these as findings 6 through 12. The [tracked UI bundle](https://github.com/krollk/XR18-RecordingStudio/commit/05b04bde30d2b45eb6df9b23fa7126826dbab883) is the repository build. A separate offline preview preserved the installed layout.

## What changed and how it was checked

### [XRSM-111](https://kelvinkroll.atlassian.net/browse/XRSM-111) — Keep Room Control responsive when the recording drive stalls

Recording drive checks now share one bounded read slot with a two-second deadline. Required checks still gate Arm, Start and publication. Writes keep ownership through cancellation. Room history has a separate worker and a failed or late save requires a fresh read. A 250 ms injected stall delayed the simulated Room sender by 250.4 ms before the change and 0.1 ms in the repeat. The target was under 100 ms. Physical fader latency still needs measurement.

[Implementation ada2bd4](https://github.com/krollk/XR18-RecordingStudio/commit/ada2bd41e82e30d3704edc6c43aa01f0ab0c15ac)

### [XRSM-112](https://kelvinkroll.atlassian.net/browse/XRSM-112) — Show real network and mixer readiness and recover offline without replay

System status, Setup and independent Recovery separate carrier, LAN address, page protocol, controller and verified desk read age. A silent controller expires after three seconds of missing status. Old gestures are discarded. Room requires a fresh mixer identity and current levels. Tested address changes, replacement desks, stale replies, long drags, a 125-second outage and the final guarded Room edit during a routing transition. Physical power-order checks remain for rehearsal.

[Implementation 67afa31](https://github.com/krollk/XR18-RecordingStudio/commit/67afa31c423f4724b439ce43f17b8af56528f8f3) and [Follow-up 094844d](https://github.com/krollk/XR18-RecordingStudio/commit/094844d361e467c9d41b0202b50cb62e0ac70b61) and [Follow-up b31684b](https://github.com/krollk/XR18-RecordingStudio/commit/b31684bb6297576e0f2a4b47966541738fec6413)

### [XRSM-113](https://kelvinkroll.atlassian.net/browse/XRSM-113) — Show recording headroom and verify recoverable backups of takes, profiles and songs

Recording time uses actual inputs, sample rate, three bytes per sample and the reserve once. A 75% queue peak, a disk sync at least half the nominal queue duration or an overrun warns during capture. Warnings are advisory. Backup verification now restores disposable copies and checks file hashes, take metadata and audio, Song history, references, Room and member settings. Pairing credentials stay out. Synthetic restore passed. The actual rig and independent destination still need qualification.

[Implementation 92a7722](https://github.com/krollk/XR18-RecordingStudio/commit/92a7722f647629f596c726a4a4d15b0210e67f92) and [Follow-up 237d5e5](https://github.com/krollk/XR18-RecordingStudio/commit/237d5e596f54f916be8f5f482cf3072861663c7e)

### [XRSM-114](https://kelvinkroll.atlassian.net/browse/XRSM-114) — Prevent older song versions resurfacing after failed compatibility saves

Songs preserves the observed compatibility file hash through repeated failures and reopens the journal to verify content, revision and history. The browser keeps an uncertain draft and asks for the normalized saved value without replaying Save. Missing storage reports unavailable. Tests include first-save journal-only backup, stale and lost replies, and detaching during a read.

[Implementation 8470abd](https://github.com/krollk/XR18-RecordingStudio/commit/8470abd8b0937e46d4f4a90bcc7e224e99b688fb) and [Follow-up 9d8abf7](https://github.com/krollk/XR18-RecordingStudio/commit/9d8abf76ca804547f02e30fc9d7dd91f55b4ffa0)

### [XRSM-115](https://kelvinkroll.atlassian.net/browse/XRSM-115) — Recover stranded attempts after the recording drive cannot save failure markers

If the drive cannot publish a take or record why it failed, a system-card marker retains the generation ID. A guarded rescan checks free space, current engine state and a joined writer. Misplaced receipts and pending commit decisions cannot silently select a take. Pending material is protected against deletion. A simulated uneven two-track attempt recovered 9,597 aligned frames to a new take, with the originals unchanged and the truncated tail reported.

[Implementation a5a4d8e](https://github.com/krollk/XR18-RecordingStudio/commit/a5a4d8eb6237a87567d8034beeacc8963835f666) and [Follow-up a3f6b29](https://github.com/krollk/XR18-RecordingStudio/commit/a3f6b29e4b2c88859c070ccb45a261be015e4009)

### [XRSM-116](https://kelvinkroll.atlassian.net/browse/XRSM-116) — Verify Recovery drive identity across equivalent systemd device aliases

Recovery compares the configured UUID, persistent mount source, unit options, unique device, filesystem root and actual mounted block identity. It blocks unsafe Retry, Check and Eject. The installed helper reported unverified. The candidate read-only functions recognized the real NTFS3 alias and left both Recovery actions disabled. Wrong, duplicate, forced, missing and read-only cases were simulated.

[Implementation 2b16f82](https://github.com/krollk/XR18-RecordingStudio/commit/2b16f82d717b6a3ac1fdd5a1e3d78f3b99121ae5)

### [XRSM-117](https://kelvinkroll.atlassian.net/browse/XRSM-117) — Require controller, engine and recording drive readiness before accepting an update

Activation checks the controller, direct engine socket, active and unfrozen services, drive and pending returns. Simulated 35-second starts passed. Failed startup restores the old release record and pointer when safe. Active or uncertain capture defers rollback with a visible recovery path. Native Stop clears the recording indicator after the worker joins, preserving recorded frame counts. Tested delayed and failed starts, rollback faults and helper restart in isolation.

[Implementation 4beb479](https://github.com/krollk/XR18-RecordingStudio/commit/4beb4797f35f87ba8e6ab6de62e0d2118cd887eb)

## Phone recovery card for the candidate

Save the [offline checklist and trusted addresses](xrsm-105/operator.md) on both control devices. The candidate changes the following steps once installed.

- **Control is unavailable.** Keep the Pi powered, the USB cable attached and the drive connected. Join the mixer LAN even when it has no internet. Check the saved Recovery page and the router client list. A verified address helps identify the Pi. Use a trusted HTTPS hostname and port. If Studio is unreachable, use the prepared independent controller for the correct XR18. Read the live levels and input sources before touching any control. Reconnecting does not replay a drag.
- **Recording under pressure.** Pause downloads and nonessential work. Do not unplug storage or restart Studio. At a safe break use Stop, wait for confirmation and inspect the take. If ownership is uncertain, use Retry Stop. A display of free minutes cannot predict USB or power faults.
- **An attempt needs attention.** Preserve both generations. Make space using unrelated backed-up material. With the drive verified, stop and disarm, then open Library → Trash & recovery → Rescan interrupted takes. Rescan repairs the status of interrupted attempts and never promotes them to saved takes. Choose recovery to a new take and check usable duration and any tail warning. An interrupted publication still needs an explicit verified version choice. Keep the originals through independent verification.
- **Songs cannot confirm Save.** Keep the editor open. Reconnect the expected drive, retry the library read and check the stored revision. Resolve conflicts before retrying. An unavailable library does not mean the song was removed.
- **Backup rehearsal.** In Setup → Storage & backups choose a separate mounted destination with room for the snapshot and a temporary restore. Back up, browse, select Test restore and check coverage and timestamp. Rescue settings only excludes takes and Songs. Test restore never replaces the live library. A full appliance rebuild still needs controlled restoration of documents, device re-pairing and a verified new take copy. Preserve source media.
- **Rollback pending.** Check for an active writer first. Confirm Stop and Return Live and verify the actual input patch and drive. Once safe, use Setup → System & recovery → Updates & rollback → Roll back → Restore previous release. If controller access is lost, use the independent mixer and preserve the rig for maintenance. Never remove the pending record to bypass a failed check.

## Validation record

- The final Linux suite passed 1,397 tests. The default environment skipped the librosa audio-window comparison. The same test passed in the separate audio environment on that snapshot. The synthetic audio comparison checks measurement parity only.
- Rebuilt the native C++ engine on Linux. All 99 targeted capture, Stop and recovery checks passed. A manual Stop, automatic tail and late-joined capture all preserved the recorded frame count.
- Both UI variants passed TypeScript and Vite production builds. Vite still warns about the size of the main bundle. All 101 Node tests passed. The Chromium suites covered the 390-pixel phone view, silent sockets, recording-pressure and rollback warnings, rescan, Recovery without Studio, seven-screen layout, missing Songs assets and desktop and mobile Songs workflows. No physical phone was used.
- The initial broad run exposed three regressions. The Room poller could discard a queued edit during the guarded return from click playback. The appliance's initial empty network observation caused a redundant full status. The timing repair fixture lacked the new drive check. All three were corrected and retested.
- The isolated Pi-layout overlay and separate host archive passed digest verification. A Linux fixture using the overlay, omitting the two undeployed Song storage modules, passed 217 targeted checks. All changed files in the full test snapshot matched source commit 05b04bd after line-ending normalization.

Read-only SSH checks verified both installed manifests and the active pointer, with no update pending. All 13 affected controller modules matched the expected pre-change source after normalizing line endings. The installed helper matched the older 8fb27ac baseline. Controller and engine were idle, the mixer was reported online, routing was reported in recording mode and no independent backup destination was available. The candidate's read-only readiness checks passed against the running services and mounted volume. This observation is neither a physical routing proof nor a deployment clearance.

## Maintenance handoff

The starting controller source is dbd09fe with the installed song version module from 9c07128. The candidate uses the tested current module, including the equivalent timing history limit of 32. Preserve the installed layout by applying the frontend source changes relative to 70fb018 to the Pi UI baseline 9c07128 and building it separately. Do not replace the mixed installation with a whole checkout.

| Local output | SHA-256 |
| --- | --- |
| Pi-layout UI, affected controller modules and engine source overlay, xrsm-111-117-source.tar | f4b927239ffef9d55954b1254052d1f97a5c821ca2bca00ff9e264e2ef44af5f |
| Independent host package, xrsm-117-host.tar | b3ad46d697276ddef14ba059997415db1788412bff5caf7d610357189f30f26a |

The archives are local build outputs and contain no credentials, configuration or recordings. The source overlay requires an ARM build and a fresh complete release manifest. The Linux simulation executable must never be installed on the Pi. Reproduce the standalone host archive from the checked-out commit with `python scripts/package_appliance_maintenance.py <new-archive-path>`. Verify its external digest and internal SHA256SUMS in an isolated directory. The host archive contains the appliance helper, Recovery API and three static Recovery files. It makes no installation changes.

1. During a separately authorized maintenance window, recheck active and previous release manifests, pending jobs, free space, backup availability, live patch, Stop, Return Live and idle direct engine status. Keep the current known-good release selectable. Save the current helper, Recovery API and static files separately with their ownership, modes and checksums. A Studio release rollback does not restore host files.
2. Build the ARM engine from the candidate source and qualify it on an isolated rig first. Check the matching UI, all overlay hashes and the complete staged release. Rehearse delayed startup, permanent failure and rollback on disposable material. Stop on unverified ownership or routing.
3. Update the separate host files under their existing service paths only during maintenance. Verify the helper socket, independent Recovery and LAN identity before Studio activation. Restore all saved host files if those checks fail. Confirm the Studio update only after the readiness checks pass and verify the previous release is still selectable. The 90-second readiness window applies to polling, separate from service commands, individual probe timeouts and any rollback.
4. Recheck phone access, drive identity, native status, independent XR18 readback and live sources before enabling controls. If any check fails, retain the known-good release and all recovery evidence.

## Acceptance still on the rig

Use the [hardware qualification plan](xrsm-105/qualification.md). Test offline cold starts in different power orders, address changes and control recovery. Run all 18 channels at 48 kHz and 24-bit twice with the actual USB hub, drive, cable, port and supply. Each run lasts at least two hours or the longest expected uninterrupted set plus 30 minutes, whichever is longer. Include Room and XR Personal Mix traffic, verify independent signal continuity and check every file. Test a real independent backup and isolated restore before deleting any source. No physical rehearsal, ARM run, live rollback, or independent musical accuracy verification is claimed.
