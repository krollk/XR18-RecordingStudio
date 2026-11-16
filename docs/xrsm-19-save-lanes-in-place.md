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

This follow-up is implemented and locally verified; it has **not been deployed**. The Pi still runs `studio-20261116-performance`. No production song was changed to test saving. Deployment needs the backend and rebuilt UI together; no native-engine change or data migration is required. The existing release can be retained for rollback.
