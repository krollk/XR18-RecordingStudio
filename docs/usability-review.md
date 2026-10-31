# Usability review — 25 October 2026

Status: installed on the Pi as `studio-20261025-r2`, including the follow-up responsive fixes. The first installation attempt was blocked by connectivity; the later retry succeeded. See `responsive-review.md` for phone/tablet verification and the final installation checks. No recordings or live console levels were changed; saved Live routing was restored before activation.

## Screen changes

| Screen | Usability changes | Controls retained |
| --- | --- | --- |
| Record | Destination and next step first; Arm/Start/Stop actions match transport state; explicit overwrite target; compact health summary. | Arm new/overwrite, Disarm, names, channel selection, meters, peak reset, full diagnostics. USB/power warnings remain visible. |
| Soundcheck | One Play/Pause/Resume control; Whole take alongside sections; smaller section area; direct Room controls link; custom loop options collapsed initially. | Sections and range editor, keyboard shortcuts, waveform tools, fades, channel matching, live-input selection, routing review and Return Live. Controls cannot manipulate a different active playback mode. |
| Room Control | Consistent labelled view selectors, concise destination explanation, compact playback and editing toolbar. Keyboard-focusable strip bank. | Independent groups and inputs, saved mix previews, destination master, readback/recovery, all six monitor destinations, undo/redo and copy-Main preview. |
| Library | Session filter, clear take search, useful loading/no-match states, Record here and Mix shortcuts, individual tracks under one disclosure. | Rename, confirmed Trash deletion/recovery, archive/track downloads, notes/history, catalog search, playlists and recovery. |
| Shows | Completion progress and Hide checked items, explicit empty/completed states, clearer Add item action. | Statuses, notes, section import, Open section, reorder, duplicate/edit/delete and history. Filtering preserves original ordering. |
| Mix & Export | One editing toolbar, playback mode labelled even while idle, export disclosure inside playback, current/outdated badge, accessible horizontal bank. | Audition, rendered stereo, generation, WAV/MP3, browser audio, input/group/master settings, revisions and history. Failed saves retain a visible recovery action. |
| Setup | Console & audio / Storage & backups / System & recovery sections. URL preserves selected section; backup warning links directly to storage. | All connection, sharing, backup/verify/restore, diagnostics, release/rollback, power/eject and rejected-edit tools. Switching sections keeps unsaved forms mounted. |

Across screens: smaller persistent transport with actionable controls; selected versus active take shown correctly; screen navigation returns to the top and moves keyboard focus to content; named page titles, skip link, labelled narrow-screen navigation. Fader scales, smoothing and audio processing are unchanged.

## Verification

- Production TypeScript and Vite build passed.
- Existing Python/native regression suite: **200 passed** in 50.80 seconds. Includes recording/storage, routing, room/group behavior, audition/render and backup coverage.
- Existing Node interface-logic suite: **17 passed**. Preferences, group calculations/alignment, live command handling, meters and section/time helpers.
- Browser review of all seven screens at desktop width using the local simulator.
- Browser Arm new → Start → Stop & save produced a complete second demo take. Input selection stayed locked while armed/recording.
- Setup backup-path draft survived switching sections without saving it.
- Library search showed the no-match message, cleared successfully and selected the sectioned demo take.
- Soundcheck started with its routing review, jumped from Toms to Groove, continued through navigation to Room Control, and returned to Live.
- Shows created a test show, imported three sections, marked Snare checked and hid it while retaining Toms and Groove. Progress showed 1/3. History still exposed Reload latest.
- Mix keyboard fader adjustment saved; Undo restored its earlier value; preview generation completed with WAV and MP3 links; refresh retained the original fader value and current-preview status.
- Responsive browser inspection used isolated 390px and 768px iframe viewports in a development-only preview connected to the simulator. Phone Record, Library and mixer controls and tablet Setup were inspected. This is layout/mouse verification, not physical touchscreen-device qualification.

The Pi and XR18 could not be reached for an installed-release smoke check. The existing two-hour recording qualification remains deferred. These interface changes add no network services or dependencies to the Pi.

## Prepared release

`artifacts/usability/studio-ui-usability-20261025.tar.gz` contains the Python package with the built interface and the existing deployment helpers. It deliberately excludes an engine binary: retain the installed ARM engine, since audio-engine code did not change.

When the Pi is reachable, extract into a fresh staging directory with directory mode 0755 and file mode 0644 (Windows archive modes may be read-only). Copy `/opt/xr18-studio/current/xr18-engine` into `build/xr18-engine` in that staging directory. Use `deploy/manage-releases.py stage` with a fresh release ID and then activate through the existing release manager while idle and in Live routing. The manager keeps the previous release for rollback. Verify checksums, service health and the new screens after activation.

Additional browser checks: a Toms section started stereo audition from Mix & Export; opening Soundcheck while it ran showed an explicit mode warning and disabled its playback/section controls. Return Live completed and the final simulator state was idle, Live inputs, zero overruns. The final Setup storage URL survived refresh. The final production page had no captured browser console errors.

Follow-up on 25 October: browser access succeeded and full phone/tablet layout checks are documented in responsive-review.md. The usability changes plus responsive fixes are now installed on the Pi as studio-20261025-r2. The earlier pending-installation status above records the original review attempt; it is superseded by this successful release.
