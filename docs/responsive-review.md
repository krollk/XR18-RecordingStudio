# Phone and tablet layout review — 25 October 2026

The browser-control retry succeeded. Checks used Chrome's explicit viewport override against the local simulator, with the production UI bundle. No development iframe or live audio was needed for the layout tests.

## Fixes

- Recording inputs now fit three columns on phones and six on tablets. The old intrinsic strip width caused the entire page to scroll sideways at 360px and 390px.
- Mixer group labels sit above pan controls, with long labels truncated visually and available in the title. The master stays beside the horizontally scrolling bank.
- Active phone transport uses two rows, keeping the take, clock, Pause/Resume and Stop readable. Content has enough bottom padding to clear it.
- Dialogs have a viewport height limit, spaced fields, a pinned header and pinned form actions. Group discard controls also remain visible on a short phone screen.
- Section time nudges share a row. Small-screen section and strip actions have larger hit areas.
- Backup enable controls keep their checkbox beside the label. Library sorting keeps a usable width. Long notices and icon labels wrap.
- The console connection form wraps its button within its tablet panel.

Only interface CSS and a group-label title attribute changed in this follow-up. Fader calculations, audio processing, console command handling, storage and routing code are unchanged.

## Checks

- All seven screens checked for document overflow at 360×640, 768×1024 and 1024×768. In every recorded check, document scroll width equalled its client width. Horizontal scrolling within navigation, track tables and mixer banks remains intentional.
- Additional visual checks at 390×844 covered the mixer and section editor.
- Library session/take selection, catalog, Trash view and deletion confirmation inspected; deletion was cancelled.
- Room and Mix groups/inputs/saved-mix controls inspected; the group draft Keep editing / Discard workflow worked. No draft was applied to the real console.
- Section creation and Undo worked in the simulator. Section time fields, playhead and Save/Cancel remained reachable on the short phone screen.
- Mixer keyboard adjustment saved, then Undo restored the original −8 dB input value and current-preview state.
- Simulated Soundcheck loop playback continued into Room Control. Phone Pause/Resume, Snare→Toms switch, Stop and Return Live worked; the simulator reported zero overruns afterward.
- Setup's three sections and Shows checklist/editor inspected. Dialog headers and actions remained within the viewport.
- Production TypeScript/Vite build passed. All 17 existing Node interface-logic tests passed. No browser console errors were captured.
- The prior usability pass's 200 Python/native regression tests had passed. They were not rerun for this CSS/title-only follow-up.

These are browser viewport, mouse and keyboard checks, not physical iOS/Android touch or on-screen-keyboard qualification. The deferred two-hour recording test remains separate.

## Evidence and release

`artifacts/responsive/viewport-checks.json` records viewport/document bounds and active phone transport button bounds. Screenshots include `phone-section-after.png`, `phone-transport.png` and `tablet-mixer-after.png`. `review.diff` isolates this follow-up from the earlier usability changes.

The final bundle is `artifacts/responsive/studio-responsive-20261025.tar.gz`, with its SHA-256 and UI file hashes in `release-manifest.json`. The installed Pi ARM engine is reused. Release activation and final service checks are recorded below after completion.

Installed as studio-20261025-r2 on the Pi. The recorder was idle; Return Live completed before activation. Both services are active, UI hashes match the final bundle, the ARM engine hash matches the preceding release, and the final status is idle with Live routing restored, zero reported overruns and no engine error. Previous active release studio-20261024-r12 is retained for rollback. The hostname served the new interface successfully in Chrome.
