# XRSM-17 — Waveform listening review

Choose **Lyrics timeline** or **Chords timeline** in any section while playback is stopped. The visual editor opens immediately with the chosen lane selected, even without warnings or research results. The retained recording, chord regions and lyric line onsets share a timeline. Where current research exists, the initial chord lane overlays mapped research passages on the saved chart, preserving saved material outside those passages. Otherwise it opens the saved chart and lyrics without provider calls. Uncertain harmonic candidates remain labelled for listening. Suggestions without continuous mapped timing can be added at the playhead. Optional research is under **Research new suggestions**; the old per-proposal action lists and manual chord timing form are removed.

Drag chord starts or right edges, add/remove chord changes, edit a chord symbol, or move lyric onsets. Moving a shared chord boundary adjusts both adjoining regions. Removing a chord extends its immediately adjoining predecessor, when present. Unplacing a lyric keeps its text and marks its timing unresolved. Chord gaps can remain intentional; new or changed chords require continuous mapped intervals without overlaps. Untouched saved chords with unresolved timing retain their original values and evidence, so correcting one chord does not require placing every previously unresolved chord. They remain unresolved until placed or removed.

**Snap to** offers beat, half beat and free movement. Musical subdivisions interpolate the saved, adjusted reference anchors. Meter and pulse determine beats per bar, including dotted-quarter or written-eighth 6/8. The timeline shows the saved section BPM and meter; it does not change arrangement geometry. Red areas have unsupported reference timing. Lyrics allow a one-bar pickup. A missing final anchor is not extrapolated.

Click to seek, drag across the waveform to select a loop, or use **Loop this bar**. Listen here starts just before the selected marker. Playback runs on this browser at normal, three-quarter or half speed. Browser seeking is not a sample-accurate audio workstation loop. Zoom and pan are available; marker selection, Earlier/Later and placement controls provide a keyboard alternative to dragging.

**Undo edit / Redo edit** keep up to 100 in-session steps. A versioned browser draft survives closing/reopening the panel when local storage is available. Accept the chord lane and/or lyric timing explicitly, then **Apply accepted lanes**. Chord acceptance replaces this section's displayed chart. Lyric acceptance applies every displayed line onset, clears old line endings, and leaves unplaced lines unresolved. It preserves lyric text and section lengths. Saved-song **Undo** restores an applied version. Applying a review retires old per-item evidence for that lane so it cannot overwrite the human correction. Original research evidence remains unchanged.

The server checks idle transport, song revision, frozen arrangement and reference mapping before reading or applying a timeline. Save pending song edits and align a reference first. Drafts from another revision are not automatically applied. Waveform peaks come from the same bounded mono WAV used for listening. Audio preparation is cached only after a complete WAV is validated. No provider call is needed to open or edit a saved section.

## Validation

- TypeScript and Vite production build passed.
- 34 targeted Python timing/review tests passed. They cover immutable evidence, mapped interval continuity, 3/4 and both 6/8 pulses, independent lanes, invalid charts and lyric identities, stale-map and idle guards, actual waveform peaks, durable apply and saved-song Undo.
- 78 JavaScript tests passed, including beat/free/subdivision mapping, variable reference intervals, gap handling, shared chord edges and add/remove semantics.
- The browser integration uses the production React controls and real TimingRepair/Document backend with a disposable song and generated audio. It passed chord correction and pointer drag, lyric half-beat movement and unplace, chord add/remove, draft undo/redo, loop playback, draft reopening, explicit acceptance, saved persistence and Undo. Desktop and 390/320-pixel layouts passed; waveform labels/handles retain their screen size.
- The existing Songs browser suite passed against the production build, including desktop and mobile reference controls and contextual timing review.
- 39 song/reference transport tests passed in Linux simulation with a freshly compiled current engine. An initial run against the old local binary failed because it lacked `reference_live`; rebuilding the current source resolved that test-environment mismatch. The installed Pi engine will be preserved.

These checks establish editing and playback behaviour, not independent musical correctness of a recognised chord or lyric. Lyric editing currently moves line onsets, not individual words. Passages are bounded to 150 seconds, and acceptance operates on the chosen section lanes. No recognition model or provider was changed for this feature.

## Deployment

On 15 November 2026, `studio-20261115-waveform-review` was installed on the Pi from [e4ea8ff](https://github.com/krollk/XR18-RecordingStudio/commit/e4ea8ffc0f0047f872ad24fcec3a7c1be5ba97c5). Update, rollback to `studio-20261115-song-timing-context`, and reinstall passed. All served UI assets and the five packaged backend files matched their manifests. The engine and unrelated runtime files, saved library and existing timing-job JSON files matched the predeployment snapshots. Final state was idle with the engine online.

The release includes the current committed Songs UI, including XRSM-15/16, plus the required XRSM-14 backend dependencies (`songs.py`, `reference_count_in.py`, `song_reference_transport.py`), the timing repair changes and the new timeline module. The prior Pi release is retained for rollback.

Installed verification opened the existing **Whiskey In The Jar → Intro 1** review. Its actual retained WAV loaded, with 1,792 waveform peaks and 11 chord markers. The production HTTPS UI played the clip in Chromium, accepted a bar-loop selection, required explicit lane acceptance, and rendered at desktop and 390-pixel width. The saved library matched before and after the check. The live review had no lyric lines; both lyric and chord apply/undo were tested using the disposable integration fixture. No edits were applied to a real song, no provider requests were made, and no independent musical accuracy claim is made.

Local screenshots/reports are under `artifacts/xrsm-17/` and excluded from Git. The committed local integration harness can be run with `python tests/timeline_server.py`, then `node tests/timing-timeline-browser.mjs` with `PLAYWRIGHT_MODULE` and `CHROME_PATH` set to the local installation when necessary. Restart the disposable server between runs because saved-song Undo deliberately makes its research job stale.

## Default visual editor follow-up — 15 November 2026

The owner requested direct visual editing in every section, including sections without a call to action. The timeline now opens automatically; clean sections get saved-chart sessions without research. Both section lane buttons remain visible on phones and restore keyboard focus on closing. Playback hides editing controls. The previous action lists and manual chord timing form are no longer rendered.

The reported apply error also exposed saved chords without mapped endings or onsets. The backend now preserves these unchanged rows instead of forcing unrelated corrections; editing such a marker still requires valid mapped timing. Preserved rows are not marked verified.

Validation for this follow-up: 38 targeted Python timing/review tests, 78 JavaScript tests and the production build passed. The real-backend browser integration passed automatic opening, clean sections, edits, looping, undo/redo, persistence and 390/320-pixel layouts. The full production Songs browser regression passed, including clean section access, optional research, lyric lane selection, phone layouts and focus return. An initial phone regression exposed cramped long section headings after adding the buttons; placing the phone controls on their own row and hiding them during playback resolved it.

Pi deployment and installed verification are pending for this follow-up. The earlier release evidence above remains the record of the original deployment.
