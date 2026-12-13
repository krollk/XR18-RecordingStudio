# Recording Studio reliability review

**13 December 2026 · [XRSM-105](https://kelvinkroll.atlassian.net/browse/XRSM-105) · Installed release `studio-20261211-xrsm103-songs-recovery`**

**Verdict — I would not yet rely on this Pi as the only live mixing surface and recorder.** Its idle health was good, and the simulated recorder kept the same take through browser and mixer-control outages. The deciding risk is what happens during live edits or a partial failure. In a repeatable simulation, moving one input raised a different input that another controller had pulled fully down. A separate overwrite fault removed the prior recording on restart.

[Phone checklist and recovery card](xrsm-105/operator.md) · [Measurements and reproducible tests](xrsm-105/evidence.md) · [Hardware qualification plan](xrsm-105/qualification.md)

## What I would do for the next show

- **Assign one writer per mix.** Avoid overlapping Studio and XR Personal Mix adjustments on the same output. Have a tested independent mixer controller ready. If the network itself fails, both controllers may be unreachable.
- **Use a new take and an independent recorder for irreplaceable work.** Check the routing before arming. Automatic Arm can replace a custom live patch even before Start. Stop alone does not guarantee live inputs after soundcheck. Check actual selectors and sends on the desk.
- **Prove offline access and backup before leaving.** Keep both Studio and Recovery bookmarked on the phones. Rehearse without WAN or mobile data. The external backup was unavailable throughout this review. Treat a drive disagreement as unresolved until checked.
- **Defer transfers and editing until the set is saved.** Avoid software updates on show day. Reopen the completed take and verify a separate copy before removing source material.

## Evidence behind the verdict

| Capability | Confidence on this rig |
| --- | --- |
| Running appliance | **Observed at idle.** All 91 status requests succeeded over 15 minutes. Mean system CPU busy was about 2.6%, no swap was used and the five monitored services did not restart. All 121 active and 119 previous-release files matched their own manifests. |
| Access and recovery | **Partly demonstrated.** Both HTTPS entry paths worked from this PC. Linux saw Ethernet carrier at about 167 seconds and the USB mixer at about 324 seconds. Their physical connection times are unknown. Recovery rejected the mounted drive’s device-path spelling. The earlier unreachable boots remain unexplained. |
| Mixing while recording | **Unqualified.** Simulations retained the recording session during a browser or mixer link loss. They also exposed unintended fader writes, stale connection state and a shared event loop that can stall live control during storage delays. The ready-to-use tablet experience and sustained USB audio still require a rehearsal. |
| Recording, soundcheck and downloads | **Conditional.** Normal commit, generation pinning, conflict handling and verified routing recovery have test coverage. Late sync failure, uncertain capture ownership and rejected playback expose the highest-impact gaps. |
| Members and Songs | **Conditional.** Normal concurrent edits and lost replies have protections. Poor isolation between members, stale save results and a missing drive appearing as an empty library need attention. The Android client was outside the live test. |

This was a read-only appliance review. No application code, API, settings, mixer routing or release changed. No physical recording, playback, reboot, stress test or deployment took place. The 37 targeted cases are evidence of observed software behaviour, including deliberate reproductions of faults.

## What to change, in order

P0 means a path to loss of live control, unintended audio changes or loss of recordings. P1 materially improves reliability, P2 reduces contention or diagnostic ambiguity, and P3 improves maintenance. Priorities reflect consequences, with frequency still unknown. Effort is my rough engineering estimate including regression coverage, excluding physical rehearsal and procurement. One day means one engineer-day. Estimates overlap.

### P0 · Address before relying on Studio as the sole control or recording path

**1. Keep an external level change intact.** *Reproduced on Main LR and Aux 1–6 · about 3–5 days.*

In the simulator, a second controller pulled input 2 from −10 dB fully down. Studio acknowledged a master move and read back the new input level, but kept the old base. Moving input 1 then raised input 2 to −10 dB. This was a fader level change, not a change to the mute switch. Without the master move the external cut survived. Until corrected, use one writer per output and avoid switching control apps mid-gesture.

Reconcile actual levels with retained bases on master readback. Limit writes to the specific changed control, intended linked pair or group membership. If group intent cannot be determined, invalidate the view and require a fresh read. **Accept when** a packet trace shows zero unrelated writes in all seven cases, including linked channels, groups, remote cuts and concurrent master changes.

**2. Reject gestures when the desk identity is uncertain.** *Reproduced with a changed mixer name at the same address · about 3–5 days.*

A simulated replacement peer accepted a pending −20 dB gesture and Studio confirmed it under the original identity. The later identity check caught the change. An uninterrupted gesture can defer that check. Verify identity at gesture start and after link changes, bound the age of the last successful check independently of write traffic, and discard pending commands and ownership on uncertainty. Do not blindly resend. **Accept when** identity mismatches before release or reconnect block further writes and a fresh snapshot is required. Test address reuse, continuous drags, missing replies and ambiguous discovery. A device name alone cannot distinguish identical names.

**3. Keep both generations after an uncertain overwrite.** *Reproduced with an injected directory sync failure · about 4–7 days.*

After the new `take.json` had replaced the old one, a simulated I/O error syncing its directory returned HTTP 503. Studio showed the new generation as both complete and incomplete. Restart recovery removed the previous WAVs. An earlier out-of-space failure preserved them. **Use new takes for now.**

Record the previous and new generation IDs durably before replacement. Treat post-replacement errors as an uncertain commit. Reopen and verify the manifest and audio, retain both generations through recovery and allow explicit selection before cleanup. **Accept when** every failure boundary before and after replacement preserves the prior audio through two restarts, exposes a single truthful state and never silently discards a candidate.

**4. Give capture one authoritative owner.** *Reproduced on a simulated controller restart · about 5–10 days for the immediate guard, longer for independent capture ownership.*

Browser loss preserved the take. Restarting the web controller is different. Startup explicitly stops the engine. When that first stop failed, three later polls showed the engine recording while Studio reported idle, no active take and a startup error. Recovery had already labelled the attempt incomplete. A separate test lost the reply after the engine accepted Start. The same contradictory state persisted. The disagreement was observable via the status API. The phone may show only a generic error or service availability. Restarting this controller can interrupt a take.

Enter a visible reconciliation state until engine mode, attempt ID and writer ownership agree. Block destructive actions, new transport, drive recovery and routine restarts while unresolved. Only mark an attempt orphaned after verifying its writer has stopped. Longer term, move the capture transaction into a supervised recorder that survives web restarts. **Accept when** a lost Start or Stop acknowledgement or reconnect never presents idle over a recording engine, no active file is cleaned, and a web restart either reattaches to the same capture or explicitly reports the interruption and preserves it.

**5. Make the route back to live inputs unmistakable.** *Reproduced with a rejected playback start · about 3–6 days.*

With a saved take pointing to a missing track, the simulated engine refused playback after routing changed. Studio was idle with inputs 1–16 and the stereo Aux pair still on USB. Return Live was available and the saved original survived a failed restore. A later verified retry restored custom input selectors without clobbering a changed USB send. Ordinary Stop intentionally leaves multitrack soundcheck routing in place.

Preflight all sources before switching. On failed entry restore the verified previous selectors only if the original desk and expected routing still match. Otherwise keep a persistent warning on every screen and in Recovery, with the independent mixer procedure. **Accept when** missing files cause zero routing writes and interruption at each later boundary either restores verified inputs or shows an explicit unresolved state across restarts. Normal soundcheck Stop must remain distinct from Return Live.

**Also protect Arm.** With automatic routing enabled, Arm selected the standard recording patch before Start and changed a custom input and USB send in the simulator. Disarm left those changes in place. Preview the actual differences and require explicit confirmation before changing a custom patch. Test that cancelling sends no changes, and that an approved patch is verified on the intended desk.

### P1 · Protect the show and its data

| Finding and evidence | Recommendation | Acceptance and estimated effort |
| --- | --- | --- |
| **6. Storage latency can freeze control.** The recording monitor calls the filesystem synchronously on the same event loop as Room Control. An injected 250 ms delay delayed a ready sender by about 250 ms. | Move blocking checks and document writes to bounded workers. Keep fresh mandatory arm/start/commit checks and the native writer reserve. Use explicit deadlines and stop issuing background jobs when workers are occupied. | Repeat the injected delay during recording. The independent Room sender still runs within the proposed 100 ms target, and actual disk failure still stops or protects the take. About 4–7 days. |
| **7. Network readiness is hidden.** This boot had a long wait for Ethernet. General console status also stayed online during a simulated Room outage. | Show link, address, HTTPS, controller, mixer identity and last successful read age independently. Reconnect with bounded backoff and fresh reads. Advertise the verified local address and keep a fallback card. Make Recovery independent of console and drive readiness. | Pass the offline startup matrix, visibly expire stale controls and recover without reboot or replay. About 4–8 days. |
| **8. Storage and backup confidence is limited.** The replacement stick and mixer share a hub. Short recording evidence cannot qualify sustained sync latency. No independent destination was available during inspection. | Qualify the exact media, cable, port and power supply. Display remaining duration by armed channel count, reserve and sync/queue warnings. Verify a separate backup, including profile and song data, and restore in isolation. | Complete both sustained runs and a verified restore. No source deletion before independent verification. About 2–5 days plus rehearsals. |
| **9. Song saves can surface an older version.** Two successive failures writing the compatibility copy returned HTTP 200 twice. The second response and a reopened service showed the original song as an external edit. The journal still held the second edit. | Preserve the actual last mirror hash across failures or block further changes until reconciled. Verify the returned revision and saved payload before clearing drafts. Show unavailable storage distinctly from an empty library. | Inject repeated mirror failures, journal errors, missing mount and lost replies. A reported success must reopen the intended edit. No silent rollback or empty-library substitution. About 3–5 days. |
| **10. Lost failure markers impede recovery.** When both manifest and failure-marker writes ran out of space, an idle attempt still appeared to be recording and recovery returned 409 until restart. | Keep a small independent failure record and allow a guarded rescan after space returns and writer ownership is settled. | Recover an aligned copy to a new take without reboot, preserving original data and reporting unrecoverable tails. About 2–4 days. |
| **11. Recovery contradicts Studio.** The live drive was reported unverified because the unit supplied its kernel path where Recovery expected a UUID alias. | Verify the configured unit and intended UUID, then compare actual mounted device identities with fail-closed checks. Show separate states for an unsafe configuration, wrong disk and unreadable status. | The real mounted case and an equivalent alias both pass. Wrong, missing, read-only, forced and ambiguous mounts still block actions. About 1–2 days. |
| **12. Release activation can roll back too soon.** The installed helper failed the simulated 35-second startup. The repository version passed. | Qualify the newer readiness deadline and ship the helper as a separately verified update during maintenance. Keep rollback until the controller, engine and expected drive all pass. | Pass delayed and permanently failed startup tests on an isolated appliance, then rehearse rollback without touching live takes. About 1–2 days. |

### P2 and P3 · Reduce interference and simplify maintenance

| Priority and evidence | Recommendation and acceptance | Estimated effort |
| --- | --- | --- |
| **P2 · Member access.** A slow preview delayed an unrelated profile read. A single malformed profile broke the manager list. A lost reply could conceal a committed mix. | Isolate reads and failures by member, hold the shared desk lock only for conflicting console operations, recheck pairing and revision before applying. A healthy member must still load and save, a corrupt item must be named privately, and retry must not duplicate or reapply a mix. | 3–5 days |
| **P2 · Competing work.** Archive streaming pins its source, but remains available during capture. SMB access is independent of transport. The installed [recording share](https://github.com/krollk/XR18-RecordingStudio/blob/739e9fc/deploy/share-drive.py#L68-L90) permits guest writes, bypassing Studio’s file protections. Practice pack reads, song processing and archive transfers on the stick remain unqualified. Member profile documents reside separately on system storage. | Add a recording mode that defers heavy work or limits its bandwidth, protects in-use folders and keeps control and Stop responsive. Defer downloads only where measurements justify it. Pass the competition trials with matched audio and a valid downloaded archive. | 4–8 days |
| **P2 · Share startup.** The Samba name service timed out before file sharing started. No evidence showed it blocking Studio. | Check interface readiness and actual discovery needs. Decouple optional discovery from direct share availability without dropping the recording mount guard. Verify direct access and advertised-name behaviour with early and late links. | 1–2 days |
| **P3 · Supportability.** The available journal covers one boot and the active build combines several revisions. | Retain bounded boot and incident summaries with monotonic times, a sanitised downloadable diagnostic report and a build record for backend, assets, engine and helper versions. Verify a failed update restores the previous compatible release and retained state. | 3–5 days |

## Recommended appliance design

1. **Keep the audio transaction independent of the browser.** Preserve the native capture and writer separation. Give the recorder durable ownership of the session, generation, sample count and finalisation state. Allow the web controller to reconnect without issuing a transport command. Keep recovery read-only until ownership is proved.
2. **Give Room Control a small, predictable workload.** Bind each gesture to a current desk identity, connection generation and output. Coalesce rapid edits only within that scope. Prioritise control and Stop over history, archives and background work. Reconcile uncertain outcomes from actual mixer state before accepting another gesture.
3. **Make degraded operation explicit.** A phone should separately show whether the app is reachable, the desk is responding, inputs are live, capture is progressing, storage is healthy and saved work is protected. Keep functioning capabilities available while blocking the affected action. Preserve the first failure reason. Never use a single green light for all six.
4. **Recover according to the failed component.** Reconnect network readers automatically. Restart a failed UI only when it cannot terminate or misclassify capture. Treat unresolved routing and storage commits as operator decisions. Keep the existing independent Recovery page, add recent incident context, and provide an offline fallback for a lost network.

The first engineering release should cover the five P0 cases with regression tests. Rehearse it on a spare setup, then qualify the exact show rig. No buffer reduction, filesystem migration, hardware purchase or bootloader change is justified by the idle sample alone.

[Review evidence](xrsm-105/evidence.md) · [Operator card](xrsm-105/operator.md) · [Hardware trials](xrsm-105/qualification.md)
