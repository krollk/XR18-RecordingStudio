# Highest-member group faders — 24 October 2026

## Group ceiling correction — 31 October 2026

Installed on the Pi as `studio-20261031-group-ceiling`, with `studio-20261031-usb-groups` retained for rollback. The former +12 dB relative-gain cap could stop a group with a highest base of −9.8 dB at +2.2 dB. The common limit now follows effective input headroom (+10 dB Room, +12 dB Mix & Export). Server validation and remembered Restore gains accept the full supported adjustment range, while member bases, balance and individual Off states remain independent.

Verification: 284 Python/native tests and 21 JavaScript tests passed; TypeScript/Vite production build and diff whitespace check passed. Regression coverage includes the +2.2 dB stop, quietest finite bases reaching the ceiling, headroom rejection/clamping, Off/Restore, Room preset/history/readback through a simulated console, take persistence/undo/redo, and native audition/export agreement with +22 dB group gain at 44.1 and 48 kHz. Older releases cannot validate saved group adjustments above +12 dB.

Installed-system checks used silent generated tracks. API-driven Room Drums changes reached +3, +6 and +10 dB with independent physical XR18 readback, unchanged member bases and unchanged controls outside the active group. Off/Restore, refresh and saved-preset recall passed. Mix & Export reached +3, +6 and +12 dB during silent audition on a generated take; saved/reloaded settings, common balance, individual Off and group Off/Restore passed. The original performance mix was not edited. The first checker attempt incorrectly expected explicit false Off flags to survive normalization, then attempted Return Live when already Live. The fixture was corrected, cleaned up and repeated successfully; neither correction changed application code.

Installed service/UI checksums match the tested package, and the ARM audio engine is unchanged. All 126 console level parameters matched the pre-install snapshot exactly after testing. The original Drums Balance / take-0001 selection was restored after the service restart cleared it. Final state: both services active, idle, Live routing, zero reported overruns and no reported error. Only generated silent test sessions were moved to recoverable Trash. Reports, package manifest and scripts are under `artifacts/group-ceiling/`.

Browser drag verification remains incomplete: Computer Use stopped because it could not determine the current browser URL confidently enough to enforce policy. No alternate UI automation was used to bypass that stop. The installed checks above exercised API controls and physical console readback; the frontend calculation is covered by the JavaScript regression tests and the served bundle checksum.

## Behaviour and review

Room Control and Mix & Export now share the highest-member display and absolute-to-relative gain conversion. The server's Room API still receives relative gain. Verified console values supply settled Room positions; drafts supply gesture positions. No recalculation sends a command. Common limits preserve member balance, individually Off inputs stay Off, and mute/solo remain independent.

The optional mix channel `off` flag resolves through the existing shared audio-mix preparation for both audition and export. Missing/false flags preserve legacy audio and preview hashes, including finite −60 dB. Group `restore_gains` is retained in both document types, presets, history and backup data. Legacy group Off defaults to zero added gain on Restore.

Review covered pure derived display state, current-draft references during queued gestures, stale-response guards, unchanged revision/lease handling, accessible labels and keyboard controls. No new runtime dependencies or audio-engine changes were needed. A review correction keeps every shared finite dB position aligned between mix input and group faders, while allowing the group's extra attenuation below −60 dB. All-off groups stack Open inputs and Edit so both labels fit narrow strips.

## Automated and browser checks

- Full Python/native suite: **200 passed**. Coverage includes recording/storage, routing, backup, room controls, conflict/recovery and native audition/render tests at 44.1 and 48 kHz.
- A subsequent focused run with additional Off/Restore history assertions: **10 passed**.
- Final JavaScript suite: **17 passed**, including common movement, headroom, highest-member selection, all-off detection, remembered gains and matching input/group fader positions.
- Final TypeScript/Vite production build passed.
- Browser checks on the isolated demo verified −8 → −5 dB group movement, unchanged input bases, independent Room/take settings, Off/Restore after refresh, all-off disabled controls and Open inputs. Home selected individual Off without changing mute; Arrow Up restored finite −60 dB.
- Real browser checks during silent Soundcheck verified the highest member after an X AIR change and an app group adjustment afterward. Final installed Room view showed Drums at −7 dB with Highest: Kelvin Snare and the original individually-off groups at Off.
- Desktop mouse/numeric/keyboard operation was exercised. Phone/tablet layouts and physical touch gestures remain unverified: additional Chrome UI access timed out at its permission prompt. No permission or security settings were changed to bypass it.

## Pi and XR18 checks

The reversible release was staged with checksum manifests and the previous release retained. The final installed release is `studio-20261024-r12`; r11 supports the same data fields and remains available for rollback. r9, from before this feature, is retained but does not understand individual mix Off flags.

The silent 18-channel, 48 kHz Soundcheck check ran for **234.61 seconds** with **zero reported overruns**. It exercised common gain, repeated Off, Restore, an external controller changing the highest member, all members going Off, opening one input, and conflicting edits followed by recovery and further app control. An actual X AIR Edit fader drag changed Snare from around −19 dB to −9.8 dB; Room Control identified Snare as highest. Setting the app group to −12 dB moved Snare and the other active member equally and left the individually-off member Off. The independent console readback and X AIR display agreed within hardware quantisation.

The first hardware assertion used an overly tight 0.01 dB tolerance; the console returned −5.0147 dB for a −5 dB target. The checker was corrected to allow 0.1 dB, while retaining the existing independent wire-value verification. This was a test correction, not an audio-control change.

The separate silent stereo check passed audition updates, individual Off persistence, looping, pause/resume, rendering, natural playback completion and Return Live. Inputs 1–16 and Room documents remained unchanged. The temporary stereo Aux return was restored exactly. Both checks restored their original console levels and routing, and moved only generated test sessions to recoverable Trash. Final state was idle, Live routing, no reported error and zero reported overruns.

Reports are saved in `artifacts/mixer-release/group-level-check.json` and `group-level-stereo-check.json`, with an installed-screen image alongside them. Scripts are `scripts/check_group_levels.py` and `scripts/check_stereo_groups.py` (the latter accepts an optional report path). Soundcheck testing used r10; the final shared-scale and compact-button corrections only affect browser presentation. Stereo checks used r11. No acoustic listening assessment or two-hour recording qualification was performed.
