# XRSM-17 — Waveform listening review

Choose **Lyrics timeline** or **Chords timeline** while song playback is stopped. The editor opens on the saved section or its browser draft, with the chosen lane selected. The header shows the song, section, bar range, meter and tempo. The recording, chords and lyric onsets share one waveform.

Drag chord starts and endings or move lyric onsets. Moving a shared chord boundary adjusts both adjoining regions. When you delete one chord or a range from the middle of a continuous passage, the preceding chord holds until the next chord starts. Existing rests and gaps in the mapped beats stay open. At either end of the passage the remaining chords keep their timing. Undo restores the deleted placements and the original hold in one step. Unplaced lyric lines keep their text.

**Snap to** defaults to **Free** when the workbench opens. **Beat** and **Half beat** use subdivisions interpolated from the saved, adjusted reference anchors. Meter and pulse determine beats per bar, including dotted-quarter or written-eighth 6/8. The timeline shows the saved section BPM and meter; it does not change arrangement geometry. Red areas have unsupported reference timing. Lyrics allow a one-bar pickup. A missing final anchor is not extrapolated.

The **Unplaced markers** panel below the timeline shows one card per unplaced chord or lyric line. Hover over or focus a lyric card to read the full line. Drag a card into its matching lane to preview and place it. On a touch screen, swipe along a row to scroll it or drag a card up to its lane. A chord dropped inside an existing chord takes the rest of that chord’s interval. Dropping at an occupied start or outside mapped timing leaves the card in the panel. **Undo edit** reverses a drop and its split together.

Click or tap a card to select it for playhead placement. The start icon sets the onset. The end icon sets the ending of an unplaced chord with a start. Click a chord region or lyric label to select it, and drag a placed marker or chord edge to adjust it. Click the **Recording** lane to seek or drag there to select a loop. [Timeline playback](#playback-through-the-mixer) goes to the mixer by default.

**Undo edit** and **Redo edit** cover the last 10 draft actions across both lanes. An accepted text edit, drag, range removal, applied paste or applied research preview counts as one action. The browser draft survives reopening when local storage is available. Saving starts a fresh draft history. Use **Save both lanes**, **Save chords** or **Save lyrics** to publish the draft. Saving chords discards unplaced chords. A lyrics-only save can also discard unplaced chords unless the recovered grid preserves that lane. Unplaced lyric text is saved without an onset. Saved acceptance persists across reopening, and saved-song **Undo** restores an applied version. The section length and original research evidence are preserved.

Open **Copy chords from another section**, choose a saved source section and the destination bar, and inspect the purple ghost regions against the recording. **Apply ghost chords** replaces the covered range in the draft, including deliberate gaps in the copied pattern; Undo restores it. Then accept and save. The source section and target lyrics are preserved. Copying uses section-relative bars/beats on the destination's reference grid, so differing recording timestamps or tempos do not shift the pattern. Source and destination need the same meter and beat unit. Overlapping source regions, patterns that do not fit and unmapped destination intervals are blocked. Unplaced source rows are counted and excluded rather than assigned guessed positions.

The server checks idle transport, song revision, frozen arrangement and reference mapping before reading or applying a timeline. Save pending song edits and align a reference first. Drafts from another revision are not automatically applied. Waveform peaks come from the same bounded mono WAV used for listening. Audio preparation is cached only after a complete WAV is validated. No provider call is needed to open or edit a saved section.

The **Chord symbol** and **Lyric text** boxes show the selected marker. Use the pencil to edit, then the tick to accept or the cross to cancel. **Insert** pauses playback and opens a chord-or-lyric choice at the playhead. The lane’s + also starts an insertion. **Delete** or − sends a marker or selected chord range to **Unplaced markers**. Clicking the recording lane clears the selection and moves the playhead.

**Space** plays or pauses anywhere in the active editor while no text field is being edited. With the waveform focused, the arrow keys step through mapped beats. The magnifying-glass buttons step from 1× to 128×. At higher zoom the playhead moves to the centre, stays centred during the middle of playback, and moves towards the right edge near the end. Manual panning is available while paused. Reference alignment uses the same zoom and playback follow.

The timeline lane regression reproduced the missed lyric selection and verified that chord regions and lyric text select their markers. Clicks in gaps in the editing lanes keep the playhead in place. The recording lane still seeks, including during research preview. [XRSM-79](https://kelvinkroll.atlassian.net/browse/XRSM-79)

XRSM-79 verification used a disposable API with synthetic audio and a simulated mixer. The Timeline and Songs Chromium suites passed, along with 39 JavaScript checks, 83 Python checks and the production build. One Python check requires a native Linux engine and was skipped. Saved-song Undo restored the fixture's arrangement after the review was saved. [XRSM-79](https://kelvinkroll.atlassian.net/browse/XRSM-79)

### XRSM-79 Pi rollout

On 22 November 2026, the guarded updater activated `studio-20261122-xrsm-79-timeline-editing` with the timing API and built UI from commit `5e72d0b`. All 147 manifest entries and all 44 served UI files passed checksum verification. The native engine matched the previous release. The 143-file `studio-20261122-xrsm-77-tail-recovery` package passed its manifest check and remains the rollback target. [Deployed commit](https://github.com/krollk/XR18-RecordingStudio/commit/5e72d0b9eb3a2c2cabec7bb9c6d49abae6e15432)

Chrome opened the live HTTPS app and used the retained recording for *Do You Remember the First Time?*. In Chorus 3, the timeline showed the consolidated heading and checked zoom from 1× to 128×, playback follow, Space, draft chord edits, Delete, Insert, Undo and Redo, and the phone layout. Edit alignment passed zoom, playback follow, paused panning and **Show playhead**. In this initial release, starting reference playback reset alignment zoom to 1×.

The live library had no current research result. A disposable browser response exercised preview Apply, Cancel and Undo on the served UI, and the installed backend resolved overlapping in-memory chord candidates on a retained grid. The checks used existing audio and fixture evidence. Studio returned idle with the engine online, all three services active, and the recording volume mounted read-write. The 16-song library, its 15 stem bindings, saved calibration, and all pre-existing timing jobs matched the earlier checks. Opening the timeline created one manual session.

#### Keep zoom when starting reference playback

The open Edit alignment dialog now keeps its zoom while reference data refreshes at playback start. Opening a new dialog starts at 1×. The Chromium regression reproduced the 8× to 1× reset on the original build and passed at 8× after the fix. The Songs browser suite, 39 JavaScript checks, TypeScript and the production build passed.

On 22 November 2026, the guarded updater activated `studio-20261122-xrsm-79-alignment-zoom` from `a80d8c5`. All 149 manifest entries and 46 served UI files matched. The native engine and Python runtime matched the verified 147-file rollback release, `studio-20261122-xrsm-79-timeline-editing`. In live Chrome, selecting 16× before Play kept 16× through Play, Pause and Resume. The playhead centred during playback and **Show playhead** worked while paused. The test stopped playback and Studio returned idle with the engine online. The saved alignment and song library matched their earlier readbacks. [Deployed fix](https://github.com/krollk/XR18-RecordingStudio/commit/a80d8c5fafac61430e215ab0ef2d4a5fc60cf567)

#### Timeline marker selection on the Pi

On 22 November 2026, the guarded updater activated `studio-20261122-xrsm-79-timeline-selection` from `475d8f6`. All 152 manifest entries and 49 served UI files passed verification. The engine and Python runtime matched the verified 149-file `studio-20261122-xrsm-79-alignment-zoom` rollback release. [Deployed fix](https://github.com/krollk/XR18-RecordingStudio/commit/475d8f63d04c3399e94a8349bc9515bbe6f4c81d)

In live Chrome on Chorus 3 of *Do You Remember the First Time?*, a chord bar and the lyric text each selected a marker and kept the playhead in place. Clicks in the Recording lane moved the playhead, and a gap in the lyric lane kept the selection. Phone-sized touch emulation passed the same checks at 4×. Studio finished idle with the engine online and the recording drive mounted read-write. The 17-song library, its 17 stem bindings and existing timing jobs matched the pre-activation snapshot.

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

The default editor was installed as `studio-20261115-waveform-review-r2` from [ad1992a](https://github.com/krollk/XR18-RecordingStudio/commit/ad1992a). Update, rollback to `studio-20261115-waveform-review`, and reinstall passed. Served asset hashes, saved library, existing reviews, engine and unrelated runtime checks passed. Before deployment, the manifest check detected 12 generated Python cache files from the diagnostic import; no tracked files differed. Removing only those caches restored verification, and subsequent diagnostics use Python's `-B` option.

Installed Chromium found both entry points in all 13 Whiskey In The Jar sections. It opened the clean Instrumental 1 chord timeline automatically, loaded and played retained audio, selected a bar loop and required explicit lane acceptance. Verse 1 opened with its first lyric selected; a half-beat move and Undo passed. Desktop and 390-pixel layouts passed; no research or real-song apply request was made, and the saved library was unchanged. A server-side dry run against copies of seven current review-section models passed, preserving unresolved saved chords exactly; no real song was saved.

The installed long verse exposed overlapping overview labels on phones. The final UI refinement spaces bar/beat labels to the available width and clips marker labels before the next marker in the same row, preserving every grid line, marker, snap target and full text in the selection inspector. The production build and both browser suites passed again. The Songs suite initially counted controls before navigation had finished; waiting for the section control fixed that test race.

Final release: `studio-20261115-waveform-review-r3`, from [4a77c6d](https://github.com/krollk/XR18-RecordingStudio/commit/4a77c6d). Update, rollback to `studio-20261115-waveform-review-r2`, and reinstall passed with the same manifest and preservation checks. Installed Chromium repeated the chord/lyric checks above and verified that phone overview labels do not overlap and marker text stays clipped to its available space. The live-data dry run also passed again. The Pi finished idle with its engine online. Local follow-up evidence is under `artifacts/xrsm-17-r2/` and `artifacts/xrsm-17-r3/`, excluded from Git. This remains functional editing validation, not independent musical accuracy verification.

## Full-screen editing, durable acceptance and section copying

The owner reported that pressing Apply saved neither the visible corrections nor acceptance after reopening. Pi inspection found saved corrected rows; the new real-backend browser regression reproduced the display reversion. After a successful save, React briefly mounted the new revision with the previous request's proposals, which cached those stale proposals under the new revision. Loaded data is now bound to its exact job, section and revision before a draft can mount. Browser cache v2 avoids reopening previously contaminated v1 entries; old v1 entries remain in browser storage but are not loaded automatically. A single-lane save transfers only the other lane's unsaved edits into the fresh revision.

Acceptance is now a durable section-lane decision tied to the saved content and musical geometry, independent of analysis-job history. The old selection-only checkboxes and separate Apply button are replaced by direct Accept and save actions. Success remains visible after reopening; failures remain beside the save controls. New research evidence remains separate from owner acceptance. The editor fills the viewport and adds the requested ghost-copy workflow described above.

Validation passed: 40 targeted Python tests, 82 JavaScript tests, TypeScript/Vite, the real-backend waveform browser integration and the production Songs browser regression. The regression now checks independent and combined lane saves, close/reopen, refresh, cleared review prompts, successive saved Undo operations, full-viewport dimensions, and ghost preview/apply/Undo/persistence without changing the source. Copy tests cover destination timing, bounds, meter, mapping gaps and preserving material outside the copied range. A browser test initially failed on the new chooser's accessible name; explicit labels fixed it and the complete integration passed.

On 15 November 2026, the owner authenticated the staged installer after unattended sudo required a password. Release `studio-20261115-waveform-review-r4` from [f834593](https://github.com/krollk/XR18-RecordingStudio/commit/f834593f10db0385286e00c0f78596b556194f74) is installed. Update, rollback to r3, and reinstall passed. The deployment report confirms unchanged engine/unrelated runtime, saved library and existing timing-job files, plus verified served assets. Independent read-back confirmed r4 running idle with the engine online, both release manifests valid and every staged file hash matching the installed release.

Installed Chromium then exercised the production HTTPS UI with the installed Pi timing backend and an isolated temporary song Document on the Pi. The fixture reused the real retained Whiskey In The Jar / Verse 1 WAV and saved arrangement/reference mapping. Only song read/review/Undo and clip requests were directed to that isolated fixture; reference status and the production UI came from the live service. No provider calls were made. The test previewed six placed Intro 1 chords as ghosts (six unplaced source rows were explicitly excluded), applied them, used draft Undo/Redo, moved a lyric by half a beat, played the recording with a selected bar loop and accepted both lanes. Saved values and acceptance survived close/reopen and full page refresh; both section review prompts cleared. Saved Undo restored the fixture's starting song, the source section was unchanged and desktop/390-pixel full-viewport checks passed.

The production library matched before and after the installed test. The temporary server and Document were removed. This isolated save check does not apply test corrections to an owner's song or establish musical accuracy. Screenshots and reports are under `artifacts/xrsm-17/` and `artifacts/xrsm-17-r4/`, excluded from Git.

## Chord entry focus

**Add chord at playhead**, clicking an existing chord on the waveform, and choosing a chord from **Selected marker** all focus **Chord symbol** and select its text for immediate typing. Focus moves when a waveform click finishes so it does not interfere with dragging chord markers. The production build and local Chromium timeline suite passed, including focus from both selection controls and replacing the default symbol after keyboard activation. [XRSM-22](https://kelvinkroll.atlassian.net/browse/XRSM-22)

The Pi runs `studio-20261116-chord-focus` from `072ea46`. In Chromium, the installed HTTPS editor focused and selected the symbol from the marker picker, a placed chord on the waveform, and **Add chord at playhead**. Typing `E7` replaced the selected default `C`. The waveform check used a disposable copy of a section containing placed chord markers. The production song and undo history files matched byte for byte during activation and the fixture check. The served UI matched the packaged assets. The web, engine, and appliance services were active with the Pi idle. The previous `studio-20261116-song-detail` release remains available as the verified rollback target. [Implementation commit](https://github.com/krollk/XR18-RecordingStudio/commit/072ea4685c49059afa024f0d3b8f30ee57156566)

## Timeline keyboard shortcuts

Click the recording waveform, Tab to it, or press **Enter** after editing a chord symbol. With the waveform focused, **Space** plays or pauses the reference excerpt. **Left** and **Right** move to the previous or next mapped beat and keep the playhead in view at higher zoom. Stepping outside an active loop turns looping off and keeps the range available. Text fields, dropdowns and buttons keep their usual keys. [XRSM-24](https://kelvinkroll.atlassian.net/browse/XRSM-24)

The TypeScript and Vite production build passed. The Chromium integration fixture verified focus, playback toggle, repeat suppression, beat seeking with zoom, and normal Space behavior in the chord symbol field. It also passed the existing draft, copy, save and reopen checks with disposable data. Touch editing, screen-reader announcements and installed Pi behavior were outside this check. This frontend change needs no data migration. Reverting the change with its matching UI bundle restores the previous keyboard behavior.

## Editing and repeating chord progressions

Double-click a chord name on the waveform to edit it in place. Press **Enter** to keep the edit in the draft or **Escape** to cancel. The **Chord symbol** field is also available for a selected marker.

Click the first chord and **Shift-click** the last to select a progression. **Set range start** under Progressions and **Selected marker** under Marker editing also let you choose the endpoints. Copy the selection, move the playhead, then choose **Paste at playhead**. **Ctrl+C / Ctrl+V** or **⌘C / ⌘V** use the system clipboard, so the progression can go to another song or tab. Purple ghosts show the destination before **Apply paste** replaces the covered chord range in the draft. Placement follows the destination beat grid, preserving relative durations and gaps. The section must have the same meter and beat unit, with enough mapped timing to place the chords. **Undo edit** restores the previous range in one step.

Right-click a chord or lyric in its lane to hear that part of the reference. Marker editing also offers **Play lyric** for a selected lyric. A chord plays to its ending, and a lyric plays to the next timed line or the section end when there is no next onset. The exact stop is limited by browser audio timing.

The production build and nine timeline unit tests passed. The disposable Chromium timeline fixture checked Enter, Escape and Undo for inline editing, same-section and cross-section paste, and playback stopping at both marker boundaries. Draft, save, reopen and phone-width checks also passed, as did the production Songs browser regression at desktop and mobile widths. Physical touch, screen-reader announcements and the installed Pi were outside these checks. Changes are frontend-only and can be reverted with the matching UI bundle. No data migration is required. [XRSM-25](https://kelvinkroll.atlassian.net/browse/XRSM-25)

## Placement and lane review

Click the recording lane to seek, including within mapped pickups. Unmapped positions and edits that would create invalid or overlapping regions show an explanation above the waveform. A rejected move leaves the draft and neighboring chords intact. Placing an unplaced chord uses its existing ending when valid or the next mapped boundary, shortened if needed to fit before the following chord.

Open the unplaced count under Marker editing or choose **Next unplaced chord** to select one. At an occupied start, **Edit [chord] at playhead** focuses the existing symbol. Adding a research suggestion at that start names the chord it would replace. When only one lane needs review, that lane has the primary save action. When both need review, you can save them together or individually. The save area shows how many unplaced chords the save will discard and how many lyric lines will remain without an onset.

The production build, eleven timeline unit tests, and 39 Python timing tests passed. The disposable Chromium timeline suite verified pickup and half-beat seeking, rejected placements, placement from the unplaced list, explicit edit at an occupied beat, single and combined saves, and preserved unplaced chords after reopening. The production Songs browser suite passed at desktop and mobile widths. The checks did not exercise physical touch, screen readers or the installed Pi. The changes need no data migration. Revert the frontend and its matching UI bundle to roll back. [XRSM-26](https://kelvinkroll.atlassian.net/browse/XRSM-26)

## Installed timeline checks on 17 November 2026

Installed `studio-20261117-timeline-editor` from commit `71669bc` through the guarded updater. All seven served UI files matched the release manifest. The backend and native engine hashes matched the previous release, `studio-20261116-song-save-fix`, which remains available as the verified rollback target. The web, engine, and appliance services were active and the recorder was idle after the checks. [Deployed source](https://github.com/krollk/XR18-RecordingStudio/commit/71669bc7ca3dc5a869da8d386ea4f78a8c3ec2c8)

Chromium opened the installed HTTPS app with certificate validation. A loopback fixture used the installed Pi timing code, a disposable copy of Lonely Boy, and its existing retained reference audio and alignment. Space played and paused, the arrows stepped the playhead, and entering a fractional beat moved it to the requested position. Double-click editing committed to the draft with Enter and cancelled with Escape. Right-click playback reached the chord ending and next timed lyric respectively. Keyboard copy and paste previewed a two-chord progression in the same section and Undo restored the original range. Pasting into Verse 2 survived saving and reloading while preserving the source section and destination lyrics. Playback was checked against saved marker positions in the browser.

The live library, undo journal, and existing timing-job files matched their pre-deployment hashes. One new ready manual timeline job appeared during the verification window and was preserved. The test browser routed its song calls to the fixture. The fixture and staging files were removed after verification. [XRSM-24](https://kelvinkroll.atlassian.net/browse/XRSM-24) · [XRSM-25](https://kelvinkroll.atlassian.net/browse/XRSM-25) · [XRSM-26](https://kelvinkroll.atlassian.net/browse/XRSM-26)

## Discarding unplaced chords on acceptance

Accepting chords, lyrics, or both now removes unplaced chords in the selected section. A lyrics-only save preserves placed chord edits in the browser draft and retains valid saved chord endings. The production build, 53 Python timing and song-history tests, and the Chromium timeline regression passed. The regression checked all three acceptance paths in the backend and verified that a placed chord edit survives reloading after a lyrics-only save. Saved-song Undo restores the discarded chords. The matching backend and UI shipped together in the [system clipboard rollout](#installed-system-clipboard-rollout-on-17-november-2026). [XRSM-27](https://kelvinkroll.atlassian.net/browse/XRSM-27)

## Controls and system clipboard

The waveform fills the editor width. On wide windows, **Playback and navigation**, **Marker editing**, and **Progressions** sit next to each other below it. On narrow windows, they stack in the same order. The save area still states how many unplaced chords acceptance will discard.

Progressions use a plain text format headed `XR18 chord progression v1`. It records the time signature, the number of beats per bar (which distinguishes written and dotted beats), and each chord's relative start and end beats. You can store the text in a notes app and copy it back later. Plain chord names without timing and progressions in an incompatible meter or beat unit are rejected. Every valid paste opens a preview at the playhead; **Apply paste** changes only the draft.

Use **Ctrl+Z** or **⌘Z** to undo and **Ctrl+Y**, **Ctrl+Shift+Z**, or **⌘Shift+Z** to redo when the waveform or a timeline control has focus. Text fields and selected page text keep normal clipboard behavior, and text fields keep their own undo and redo. If a browser blocks a clipboard button, focus the waveform and use the corresponding keyboard shortcut.

The production build and 12 timeline unit tests passed. Chrome on Windows verified the layout and tab order at 1200, 390, and 320 pixels; native keyboard copy and paste across songs and tabs; a plain text round trip that kept a one-beat gap; invalid and incompatible clipboard handling; the button permission fallback; and draft undo and redo. The regression also covered inline chord editing, playback, saving, and reopening. macOS, Linux, and screen readers were outside these checks. No data migration is required. [XRSM-28](https://kelvinkroll.atlassian.net/browse/XRSM-28)

## Installed system clipboard rollout on 17 November 2026

Installed `studio-20261117-timeline-clipboard` from [3ae85d6](https://github.com/krollk/XR18-RecordingStudio/commit/3ae85d6c6e13432c83e49f6cb31fff4fcedec7cf). The release includes the XRSM-27 timing backend and the XRSM-28 UI. All seven served UI files matched the release manifest. The native engine and unrelated runtime files retained their previous hashes. The recorder was idle and the web, engine, and appliance services were active.

The first activation rolled back to `studio-20261117-timeline-editor` after it detected a new timing job. Inspection confirmed a ready manual timeline job and unchanged hashes for the saved library, undo history, and all pre-existing timing jobs. The job was preserved. Activation then passed. The previous release remains the verified rollback target.

Windows Chrome verified the installed app over HTTPS with certificate validation. The full-width waveform and three panels fit at 1440 px and stacked at 390 px. With a disposable copy of Lonely Boy and its retained audio, Space and arrow keys, inline chord editing, right-click chord and lyric playback, the system clipboard and its plain text round trip, draft Undo and Redo, and cross-section paste with save and reload all passed. Accepting chords discarded an unplaced chord in the fixture. The live song and history files remained unchanged, and the fixture and staging files were removed. These checks verified playback at saved timings, without assessing musical accuracy. [XRSM-27](https://kelvinkroll.atlassian.net/browse/XRSM-27) · [XRSM-28](https://kelvinkroll.atlassian.net/browse/XRSM-28)

## Timeline header and save actions

Section review uses one full-screen dialog with no padded cards around the waveform. The **Save both lanes**, **Save chords**, and **Save lyrics** actions sit at the right of the header and stay visible as the editor scrolls. The same header shows the unplaced chord discard warning and the outcome of a save. On narrow screens, the save choices fit on a row below the title.

The production build and Windows Chrome timeline regression passed. The test checked waveform width and header access at 1200, 390, and 320 px, including a 320 × 568 viewport. It also verified that a failed save reports the error in the header, a retry persists the edit, and a successful save keeps the waveform and audio mounted. The production Songs browser suite also passed at desktop and mobile widths. [XRSM-29](https://kelvinkroll.atlassian.net/browse/XRSM-29)

### Installed timeline header on the Pi

Installed `studio-20261117-timeline-header` from [ac6cc3c](https://github.com/krollk/XR18-RecordingStudio/commit/ac6cc3c3a8a41ac119f560741667e92a531e19f6) through the guarded updater. All seven served UI files matched the release manifest. The backend and engine matched the preceding release, `studio-20261117-timeline-clipboard`, which was verified and retained for rollback. The recorder was idle and the web, engine, and appliance services were active.

Windows Chrome verified the installed editor over HTTPS at 1440 × 1000 and 320 × 568. The waveform used the available width and the save buttons stayed visible when the editor scrolled. The buttons fit below the title on the narrow screen. Saving from the header on a disposable copy of Lonely Boy kept the waveform mounted and removed the fixture's unplaced chords. The checks also covered reopening a saved section, Space and arrow keys, right-click playback, inline chord editing, and clipboard paste with draft Undo and Redo. The live library, undo history and existing timing jobs matched their pre-deployment hashes. The temporary fixture and deployment staging files were removed. Playback was verified against the saved timings.

## Faster workbench opens

The workbench keeps a lightweight index of ready timing jobs by song, section, and library revision. It parses newly added or changed job files and verifies the selected job against the current song and timing map before reusing it. Each listening excerpt now keeps its waveform peaks alongside the WAV. The editor rebuilds either cache when it is missing, invalid, or out of date.

Windows Chrome measured the time from clicking **Edit** to seeing the waveform with the installed Pi frontend and isolated backends running on the Pi. The baseline and candidate used the same two Lonely Boy sections, 86 copied timing jobs and the existing retained reference audio. First opens started without cached audio or a matching job for the fixture revision. Reopens are medians of three timings per section. The table shows approximate times in seconds.

| Section | Baseline first open | Indexed first open | Baseline reopen | Cached reopen |
| --- | ---: | ---: | ---: | ---: |
| Intro 1 | 2.24 | 1.14 | 0.38 | 0.21 |
| Verse 1 | 2.15 | 0.95 | 0.31 | 0.23 |

Building the index took about 0.96–0.98 seconds. When the first Intro 1 open also built the index, it took 2.13 seconds. Playback was ready after about 1.10–1.39 seconds on a first open with the index built and 0.36–0.43 seconds on reopen. The browser received identical editor data and waveform peaks across the runs. The live library and undo journal matched their baseline bytes.

65 focused Python tests passed, with one skipped. The legacy Whisky review test failed on both builds because its fixture lacks the Versions service. The candidate was first tested in isolation on the Pi. [XRSM-31](https://kelvinkroll.atlassian.net/browse/XRSM-31)

### Installed workbench cache on the Pi

Installed `studio-20261117-workbench-cache` from [1b1c0e2](https://github.com/krollk/XR18-RecordingStudio/commit/1b1c0e2ebfc428dbd88120071505ee1c827276e5) through the guarded updater. The three timing backend files matched the candidate package. The UI, native engine, and other backend files matched the verified rollback release, `studio-20261117-showtime-chords`.

Windows Chrome measured click to waveform directly against the installed HTTPS app. Intro 1 was the first open after activation and built the index. Verse 1 used the built index. Both opened fresh WAV excerpts and created peak files. Each section reused its excerpt on three reopens. The table shows approximate times in seconds.

| Lonely Boy section | Installed first open | Installed median reopen |
| --- | ---: | ---: |
| Intro 1, including the index build | 2.42 | 0.43 |
| Verse 1, with the index built | 1.18 | 0.35 |

For a matched comparison, Chrome used the same installed frontend with separate copies of the song and 88 timing jobs. The two temporary backends loaded code from the rollback and active Pi releases. Once the index was built, first open went from 2.30 to 1.15 seconds in Intro 1 and from 2.05 to 0.95 seconds in Verse 1. Median reopens went from 0.37 to 0.26 seconds and from 0.33 to 0.22 seconds. The index took about one second to build, and the editor data and peaks matched across releases.

The live library, undo journal, and existing timing jobs matched their pre-deployment hashes. The direct browser opens created two manual jobs, which were kept with their cached excerpts. The Pi later switched to `studio-20261117-showtime-chord-alignment`. Its three workbench files matched the tested release byte for byte. On that release, three reopens per section reused the same excerpts. Median times were 0.38 seconds for Intro 1 and 0.36 seconds for Verse 1. The temporary comparison fixtures and deployment staging were removed.

## One-request workbench opening

Opening or switching sections sends one request. The response contains the session ID, status, selectable sections, and the data used by the editor. The server keeps the saved job snapshot and validates the song revision and timing map before reusing it. Research review and older clients can still load a timeline by session ID.

Windows Chrome measured click to waveform with the old and new bundles and isolated backends on the same Pi. Both variants used Lonely Boy with 99 copied jobs and an already-built index, and started each first open with a fresh excerpt. The first-open medians use two samples per section and the reopen medians use six. The editor data matched across both variants. The table shows approximate times in milliseconds and uncompressed JSON in decimal kilobytes.

| Section | First open | Reopen | Opening responses |
| --- | ---: | ---: | ---: |
| Intro 1 | 1,079 → 1,032 ms | 198 → 124 ms | 187.3 → 29.2 kB |
| Verse 1 | 943 → 848 ms | 207 → 114 ms | 185.1 → 27.1 kB |

All 54 focused Python tests, the production build, the Chromium timeline integration, and the production Songs browser regression passed. The browser confirmed one request for a normal open and for a section switch, and confirmed save without remounting the waveform. The isolated Pi trials verified the live library and undo journal against their starting bytes. No storage migration is required. [XRSM-32](https://kelvinkroll.atlassian.net/browse/XRSM-32)

### Installed one-request workbench on the Pi

Installed `studio-20261117-workbench-one-request` from [5fdfde0](https://github.com/krollk/XR18-RecordingStudio/commit/5fdfde090d9977d44a29118368a752b37e077790). Playback resumed before the installer finished waiting for idle. A separate check confirmed that the updater had completed and that the active backend and all seven served UI files matched the release. The engine and unrelated backend files matched the verified rollback release, `studio-20261117-showtime-margin`.

Windows Chrome measured click to waveform directly on the installed HTTPS app after the recorder went idle. The timing index already existed. Both Lonely Boy sections produced fresh excerpts on their first open and reused them across three reopens.

| Section | First open | Median reopen | JSON per open |
| --- | ---: | ---: | ---: |
| Intro 1 | 1,265 ms | 182 ms | 28,918 bytes |
| Verse 1 | 932 ms | 186 ms | 26,754 bytes |

All eight opens used one workbench request, with the compact response. The live song library, undo journal, and existing jobs matched their pre-deployment hashes. The two manual timing jobs and their cache files were kept, as was a separate timing job that appeared during the deployment window. Temporary staging was removed, the services were active, and the recorder was idle at the final check.

## Research inside the timeline

**Research new suggestions** sits below **Progressions** and contains **Ask AI to fix this section**. Research runs against the saved song while you edit. **Review suggestions** displays an auditionable candidate on the waveform. The candidate starts with an empty chord lane and resolves overlapping research intervals. When there are no usable mapped chords, the draft chord lane stays visible. **Apply preview** brings the candidate into the draft as one action. **Cancel preview** restores the prior draft and selection. Save when you are ready to publish. [XRSM-79](https://kelvinkroll.atlassian.net/browse/XRSM-79)

The production build, Chrome timing integration against the local API, and Chrome Songs browser regression passed on Windows. The Songs fixture checked the card at 1,440 and 390 pixels and verified that starting, cancelling, failing, and completing research preserved the active waveform and draft. It also verified that explicitly opening results leaves the saved library intact. The browser fixture simulated research responses. [XRSM-33](https://kelvinkroll.atlassian.net/browse/XRSM-33)

### Research card installed on the Pi

Installed `studio-20261117-timeline-research-card` from [bcb648a](https://github.com/krollk/XR18-RecordingStudio/commit/bcb648a96d58efc6ef845a9e860d7119bea5294a) through the guarded updater after playback stopped and live routing was restored. All seven served UI files matched the release manifest. The backend and engine matched `studio-20261117-workbench-one-request`, which passed its manifest check and remains available for rollback.

Windows Chrome opened the real Lonely Boy timeline on the installed app. At 1,440 and 390 pixels the Research card sat directly below Progressions without horizontal overflow. With simulated start, progress and cancellation responses, the same waveform stayed mounted and a draft edit survived cancellation. The test undid the draft edit in its browser session. The saved library, undo history and existing timing jobs matched their pre-deployment hashes. The real timeline open created one manual editing session, which was retained. The recorder was idle, the services were active, and temporary staging was removed.

## Simpler marker controls

**Place** and **End** use the playhead to set the marker start or chord ending. Marker editing drops **Listen here**, **Play chord**, **Earlier**, and **Later**. Right-click auditions chords and lyrics on the waveform. **Play lyric** remains available for lyric markers.

The production build and Windows Chrome timeline regression passed. The browser fixture checked placement on a half beat, moving a shared chord boundary with **End**, undo, and right-click audition. [XRSM-34](https://kelvinkroll.atlassian.net/browse/XRSM-34)

### Marker controls installed on the Pi

Installed `studio-20261117-timeline-marker-controls` from [d9e3750](https://github.com/krollk/XR18-RecordingStudio/commit/d9e3750f08a4a59b3e34a185a23100b441b9f1d9) through the guarded updater. All seven served UI files matched the release manifest. The backend and engine hashes matched the verified rollback release, `studio-20261117-showtime-centered`.

Windows Chrome opened Intro 1 of Lonely Boy on the installed app. It checked the updated buttons at 1,440 and 390 pixels, used **Place** and **End** to move a chord start and ending to the playhead, and played the chord by right-clicking it. Both edits were undone in the browser. The saved songs, undo history, and existing timing jobs matched their pre-update hashes. The timeline open created one manual editing session, which was retained. The recorder was idle, the services were active, and temporary staging was removed.

## Marker icons beside the editing fields

The start and end arrows sit beside **Selected marker**. They dim for placed markers. Lyrics have a start only. A chord with no start gets a default ending when placed, which can then be adjusted by dragging. The plus and minus beside **Chord symbol** add a chord at the playhead and remove the selected chord. At an occupied start, the plus becomes a pencil that opens the existing chord symbol for editing. [XRSM-36](https://kelvinkroll.atlassian.net/browse/XRSM-36)

The production build, 13 timeline unit tests, and the Windows Chrome timeline and Songs regressions passed. The browser checked the icon rows at desktop and phone widths, placing an unplaced lyric, repairing a chord ending, adding and removing chords, and the disabled states for placed markers.

### Marker icons installed on the Pi

Installed `studio-20261117-timeline-marker-icons` from [03f3718](https://github.com/krollk/XR18-RecordingStudio/commit/03f371893c2bbfa4500969983b745c94530d7eee) through the guarded updater. All seven served UI files matched their release hashes. The backend and engine matched `studio-20261117-reference-waveform`, which passed its manifest check and is available for rollback.

Windows Chrome opened Intro 1 and Verse 1 of Lonely Boy in the installed app. At 1,440 and 390 pixels, the icons aligned with their fields and the timeline fit without horizontal overflow. Both timing arrows were disabled for a placed chord. The test added and removed a draft chord and placed an unplaced lyric at the playhead. All draft edits were undone. Repairing an incomplete chord ending was covered in the local browser regression.

The saved song library, undo history and existing timing jobs matched their pre-deployment hashes. The test opened two manual timeline sessions, which were retained. The recorder was idle, the services were active, and temporary staging was removed.

## Playback through the mixer

The timeline opens with **Output** set to **Mixer**. **Play** and marker auditions use the same XR18 Aux return on USB 17/18 as Songs reference playback. The recording uses the saved alignment, and the click, announcements, levels and channel routing follow the choices on the Songs screen. Playback starts at the playhead. An announcement plays when its scheduled cue falls within the playing range.

Use **Pause** to hold your position, **Stop** to release the mixer return, or **Loop this bar** to repeat a passage. Right-click a chord or lyric to play that passage. Closing the timeline or saving timing changes stops its mixer playback and restores the return. Choose **Browser** under **Output** for half-speed or three-quarter-speed listening through the current device.

The production build, Windows Chrome Songs regression and browser timeline regression passed. The Songs fixture checked the selected audio mix, seek and pause, loop and audition bounds, closing during playback, and saving after the mixer stops. An Ubuntu WSL build passed 55 focused Python and native tests with the engine in simulation. Those checks verified stopping at the requested sample, looping back, and cancelling a preview while the return was being prepared. [XRSM-38](https://kelvinkroll.atlassian.net/browse/XRSM-38)

### Timeline mixer installed on the Pi

The first live check caught a startup error. The recorder briefly entered the routing state while preparing the XR18 return, which caused the timeline to close its playback session. The guarded rollback restored `studio-20261117-alignment-dialog`. The corrected build keeps the timeline mounted through routing changes, and the updated Chrome regression exercises that state. [Routing fix](https://github.com/krollk/XR18-RecordingStudio/commit/2ad55b68d977253d18b7d662a71972ae865965b6)

Installed `studio-20261117-timeline-mixer-r2`. The Pi built the ARM engine from the committed source. In simulation on the Pi, bounded playback stopped at frame 12,000. The installed engine, four backend files and seven served UI files matched their release hashes. The prior alignment dialog release remains available for rollback.

Windows Chrome played a short loop in Lonely Boy Intro 1 using the installed timeline. The XR18 Aux meter showed signal during the mix and during separate click-only and announcement-only runs. Pause froze the recording cursor. Stop and the ends of the bounded runs restored the return. These checks measured the native output and the mixer meter. Speaker listening remains to be checked.

The saved library and pre-existing timing and alignment files matched the starting hashes. A concurrent major checkpoint updated the undo journal, whose current song data still matched the saved library. New timing jobs were preserved. The final check found the Pi idle with all three services active, and temporary staging was removed.

## Unplaced marker cards installed on the Pi

On 22 November 2026, Studio's guarded updater installed `studio-20261122-xrsm-78-marker-drag`. All 35 served UI files matched the 138-file release manifest. The 103 files outside the UI, including the native engine, matched the previous release. The 133-file `studio-20261122-xrsm-77-section-timing` manifest passed verification and remains the rollback target. The web, engine, and appliance units returned active, with Studio idle and its engine online. The 15-song library matched its pre-update fingerprint. [Deployed commit c035c48](https://github.com/krollk/XR18-RecordingStudio/commit/c035c4897a98d5ac62754c606f613b317221a402) · [XRSM-78](https://kelvinkroll.atlassian.net/browse/XRSM-78)

Chromium opened Chorus 3 of *Do You Remember the First Time?* on the installed HTTPS app. **Snap to** opened on **Free**. Temporarily unplacing one lyric in the browser draft showed both card rows below the waveform and the full lyric on hover. Undo removed the card, and the saved library matched its earlier readback. Dragging, splitting, and saving were exercised in the disposable timeline fixture.
