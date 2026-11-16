# XRSM-19 — Save waveform lanes in place

16 November 2026. The owner reported that **Accept and save both lanes** was slow and visibly refreshed the full-screen editor.

## Cause and change

Code inspection found a save/reload chain: the new library revision caused `TimingRepair` to clear its job and reopen it; `TimingTimeline` then fetched the waveform again and remounted a revision-keyed `Workbench`. This was a component reload, not an intentional browser page navigation. It discarded the editor's transient view state despite staying on the same section.

Successful own saves now return the canonical saved lane model together with the library. The UI adopts that revision/model in the same mounted workbench, reuses its waveform/audio and skips the redundant open/fetch. The other lane's unaccepted draft remains intact after a partial save. Zoom, pan, snap, selection, playhead, loop and speed state stay in the existing component. New chord selection follows its canonical saved marker when available. Acceptance is based on the server's saved model, not a speculative success flag.

Unrelated revisions, different jobs/sections and explicit retry still take the guarded reload path. The revision-bound load protection added for XRSM-17 remains: old proposals cannot initialize a draft at a new unrelated revision. Saves still pause browser playback. Saved-song Undo remains available; local edit history resets at a successful save as before.

The backend's document/history writes, job write and library read now run off the event loop while retaining the existing studio operation lock. Atomic write/fsync ordering and conflict validation remain. This does not remove the cost of durable history writes, shrink the full-library save response or establish a numerical Pi save-time improvement. Old API callers without `include_timeline` still receive the library response.

## Validation and delivery state

- 41 Python timing/timeline/review tests passed in 9.88 seconds, including canonical save response, durable acceptance, stale revisions, saved Undo and partial lanes.
- TypeScript/Vite production build passed; tracked UI assets rebuilt.
- The real-backend local browser regression passed saving both lanes with exactly one apply request, no timeline reopen/refetch, unchanged waveform/audio elements, selected lyric, zoom and audio position/speed. It also covers partial-lane preservation, close/reopen/refresh persistence, draft and saved Undo, desktop/phone layout and copying chords.
- Local browser samples reached confirmation in approximately 122 ms and, in the final run, 134 ms. This is a small disposable local fixture, not the installed Pi or a production-library benchmark. Setup failures were resolved by preventing the Linux fixture from importing Windows packages and giving Vite a separate ignored artifact cache.

Changed components: `frontend/src/TimingRepair.tsx`, `frontend/src/TimingTimeline.tsx`, `studio/timing_repair.py`. Regression coverage: `tests/test_timing_timeline.py`, `tests/timing-timeline-browser.mjs`. Local reports/screenshots remain ignored under `artifacts/`.

## Pi deployment and installed verification

The owner authorized installation and asked for real save timings. The first installed browser check exposed one more source of the refresh: saving updates the Songs page's draft song, and its reference status hook temporarily clears the old status while it checks the updated song. The editor treated that pending check as an error and unmounted its waveform and player. The [follow-up fix](https://github.com/krollk/XR18-RecordingStudio/commit/ff009993ebe08e02a3dbcb57c2b2a14b849b9dfd) keeps the just-saved editor mounted during the check and still blocks edits until the check completes. A confirmed reference problem still follows the existing guard. TypeScript/Vite and the full Songs desktop/mobile browser regression passed, including a test that holds the reference response pending after saving.

The Pi release procedure packages the committed `studio/timing_repair.py` with the rebuilt UI, copies forward the existing engine and other runtime files, and verifies both the release manifest and served UI. No data migration is required. `studio-20261116-performance` is the pre-XRSM-19 release and was tested as the rollback target of the first install.

### Measurement setup

The same desktop Chromium and installed HTTPS Songs page were used for five samples before and five after. For each sample, `scripts/xrsm19_save_fixture.py` ran the installed save code under the service account on the Pi, using fresh private copies of the current song file and history on the recording drive. The copies were identical within each run; the source files differed slightly between runs (1,136,990 and 15,051,297 bytes before; 1,153,466 and 14,885,328 bytes after). Review job writes went to disposable state storage. It read an existing retained reference and map without modifying either. The browser harness (`scripts/xrsm19_measure_save.mjs`) routed song/review calls to the loopback fixture through SSH; save requests did not go to the live library.

The main timing starts at the actual save click and ends on the browser frame that displays both-lane confirmation. It includes the fixture route/tunnel, response and UI work. The separate Pi request timing includes validation, metadata/history and review-job writes, library read and JSON encoding. It excludes the network and browser. The test edited a lyric onset on each disposable copy and checked the new revision, changed onset and both accepted lanes. These are small before/after samples from an idle system. The source snapshots, disk caches and other background activity were not controlled across releases, so differences in timing are observations, not a controlled estimate of the fix's effect.

### Installed results

| Five samples per release | Before: `studio-20261116-performance` | After: `studio-20261116-save-lanes-r2` |
| --- | ---: | ---: |
| Save click to confirmation, median (range) | 8.25 s (8.14–8.36 s) | 7.31 s (7.15–7.44 s) |
| Pi apply request including JSON, median (range) | 7.08 s (6.95–7.21 s) | 7.16 s (7.01–7.26 s) |

The before run replaced the waveform and audio nodes and issued extra timing requests after apply. All five final saves kept the same open dialog, waveform and audio nodes, zoom, selected marker, audio playhead and speed. Each made one review apply request and did not reopen or refetch the waveform. The final sample also closed and reopened the editor and confirmed the saved acceptance. The visible result arrived about 0.94 s sooner in this comparison; the apply request itself showed no improvement. Further work should profile the save path before choosing a change to the history or response format.

The correction is installed as `studio-20261116-save-lanes-r2` from [ff00999](https://github.com/krollk/XR18-RecordingStudio/commit/ff009993ebe08e02a3dbcb57c2b2a14b849b9dfd). Guarded update, rollback to `studio-20261116-save-lanes`, and reinstall passed. The installed release and both retained rollback manifests verified. Served assets, existing native engine, unrelated runtime files, saved library and existing review job preservation checks passed. Production metadata fingerprints were unchanged during each fixture run. The disposable fixtures were stopped and their data removed. The Pi finished idle and unarmed, with web, engine and appliance services active; the final bounded warning-level journal query returned no entries.

Local raw reports and staging files are ignored under `artifacts/xrsm-19-deploy/`. No audio playback, recording, research or production song edit was initiated during the installed save test.
