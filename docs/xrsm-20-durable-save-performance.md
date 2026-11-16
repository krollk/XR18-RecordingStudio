# XRSM-20 — Faster durable song saves

Follow-up to XRSM-19. The editor stayed in place after saving both lanes, but the Pi still took about seven seconds to complete the save. [XRSM-20](https://kelvinkroll.atlassian.net/browse/XRSM-20).

## Profile and change

The installed browser and Pi save fixture captured five both-lane saves using disposable copies of the song file and journal on the same recording drive. Before the change, the files were approximately 1.2 MB and 14.6 MB respectively. Median Pi request time was approximately 7.01 s, including 6.59 s in `Document.change`. The two journal writes took approximately 4.34 s combined. Streaming indented JSON took approximately 3.58 s across document writes, and file/directory sync took approximately 0.95 s. Serialization and sync counters are included in the write counters, not additional time. History size calculation, whole-history copies and related work accounted for part of the remainder; the profile did not isolate deep copy time independently.

`studio/edits.py` now writes the bounded undo journal as compact JSON using the buffered encoder in `studio/storage.py`. The journal schema, entries, digests, byte/entry eviction rules and readable song mirror stay the same. The document shares its own immutable history entries between transactions, copies incoming new data when it takes ownership, and keeps public readers detached. This avoids repeatedly cloning the whole journal. Other JSON callers retain the previous formatting by default.

The write sequence is unchanged: atomically write and sync the journal with recovery metadata, atomically write and sync the existing mirror, then atomically write and sync the journal with its final mirror fingerprint. Each write still flushes and syncs the file, replaces its destination and syncs the directory. There is no migration or history reset. The previous release reads both JSON layouts.

## Durability and deployment

121 targeted Linux tests passed. Coverage includes interruption before each of the three durable writes, reopening and traversing pre-existing history after a save, redo, stale revisions, external edit detection and separating caller data from retained history. Existing Songs, timeline, storage, personal mix and workflow regressions passed.

16 November 2026: installed `studio-20261116-durable-saves` from [7baf52e](https://github.com/krollk/XR18-RecordingStudio/commit/7baf52ed22f5c5c73f886b88df6aaff6ed5840fe). The guarded installer made an admin-only backup of the song file and journal on the Pi before activation. Update, rollback to `studio-20261116-save-lanes-r2`, and reinstall passed. It verified both production files byte-for-byte before/after and checked existing review jobs, the saved-library response, the native engine and all other runtime files. The UI was preserved and its served assets verified. The previous release is retained.

## Installed browser measurements

Five saves on each release used byte-identical source snapshots, verified by SHA-256, and the same Chromium client, installed HTTPS UI, loopback Pi fixture through SSH and recording drive. Every sample began with a fresh copy of the same metadata. The browser measured from the click to the confirmation frame. The Pi request timing includes apply and response JSON encoding; document counters are nested within it. Disk caches and background activity were not controlled. Values below are approximate.

| Measurement | Previous release | Optimized release |
| --- | ---: | ---: |
| Browser click to confirmation, median (range) | 7.16 s (7.14–7.29 s) | 2.44 s (2.39–2.83 s) |
| Pi save request, median (range) | 7.01 s (6.99–7.14 s) | 2.27 s (2.24–2.66 s) |
| Document change, median | 6.59 s | 1.82 s |
| Two journal writes, median combined | 4.34 s | 1.08 s |
| Streamed JSON writes, median | 3.58 s | 0.16 s |
| File and directory sync, median | 0.95 s | 0.53 s |

The user-visible median dropped by around 4.72 seconds (66%). The journal still syncs at the same points; elapsed sync times vary. In all five installed saves the dialog, waveform and player stayed mounted, and selection, zoom, playhead and speed were preserved. Each save issued one apply request. The lyric change and both accepted lanes persisted, including after reopening the editor. The previous installed release then read the new journal on the disposable copy, undid and redid the save, and the updated release verified every history entry and the undo cursor remained identical after that round trip.

Production fingerprints remained stable during each test run. The temporary files were removed; only the private predeployment backup remains. Both release manifests verified. The Pi finished idle and unarmed with web, engine and appliance services active. No production songs were edited for the test. Raw reports remain ignored under `artifacts/xrsm-20-deploy/`.
