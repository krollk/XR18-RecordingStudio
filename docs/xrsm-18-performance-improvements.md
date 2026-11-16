# XRSM-18 performance improvements

Implementation date: 16 November 2026. [XRSM-18](https://kelvinkroll.atlassian.net/browse/XRSM-18). Follows the [performance review](performance-review-2026-11-15.md) and the owner's request to implement its improvements autonomously.

**Deployment follow-up, 16 November:** The owner subsequently authorized installation. `studio-20261116-performance` is now installed, including the rebuilt Pi native engine. See the deployment evidence below. Earlier statements that deployment was pending describe the source-delivery stage.

## Outcome and scope

The Songs list now requests a compact catalog backed by an invalidated in-memory cache. Reference indicators batch their requests, idle reference polling can return an unchanged revision, and display/status work avoids repeated storage checks and appliance payloads. Recording queue and periodic disk-sync telemetry make later hardware validation more useful. No database, dependencies, data migration or audio buffer changes were introduced.

This is a source implementation with local regression coverage and an isolated read-only comparison on the Pi. It is **not deployed**. The installed release remains `studio-20261115-waveform-review-r4`. No services were restarted, mixer settings changed, or production recordings, playback, exports or research jobs initiated.

## Changes and code references

| Area | Change and boundary |
| --- | --- |
| `studio/edits.py`, `Document` | Cache journal state by document/history file identity, under an instance lock. Reads copy the current value rather than the full journal. Changes invalidate before durable writes and publish the cache only after success. Existing journal/mirror recovery and revision conflicts remain. Tests cover external replacement and interrupted mirror writes. |
| `studio/songs.py`, `Songs.read`, `catalog`, `command` | Cache validated library and compact catalog. Read/save work runs off the event loop under an I/O lock; session updates return to the event loop. Compact records are explicitly rejected by full saves. |
| `frontend/src/Songs.tsx` | Initial list uses `read` with `view: catalog`. Detail opening, deep links, mutations and export hydrate the full library first. This intentionally retains the existing full-library save/conflict contract; it is not yet a per-song detail API. Sorting and arrangement ranges are memoized. |
| `studio/song_reference_transport.py` | Reference status cache keys include song content and relevant asset/map/alignment/verification file identities. Cache retains at most 16 entries, each below 1 MiB serialized. New summary/batch endpoints omit large maps; unchanged idle status returns a revision token. Live playback positioning remains dynamic. |
| `frontend/src/SongIndicators.tsx`, `useReferencePlayback.ts` | Coalesce mounted saved-song indicators, including duplicate responsive views, into a batch. Idle detail polls accept unchanged responses. Memoize song serialization. |
| `studio/service.py`, `studio/web.py` | Refresh display storage health in a worker once per second. Command checks retain fresh storage validation. Sessions/takes reads use a two-slot worker semaphore. Opt-in `compact_status=1` omits unchanged appliance data after the first WebSocket frame; reconnect sends it in full. Legacy clients retain full frames. |
| `frontend/src/store.tsx` | Reconstruct compact frames with connection-local appliance state. Avoid rewriting preferences/localStorage when the recording destination and input list have not changed. Broad status-context rendering is not fully redesigned. |
| `engine/main.cpp` | Expose observed capture queue high-water blocks, capacity and maximum periodic file-sync duration. Reset per capture. Buffer size, audio settings and sync durability are unchanged. High-water is sampled after enqueue and can miss occupancy already drained by the consumer; sync maximum does not include final close sync. |

Caches are process-local and rebuilt after restart. File identities include device, inode, size, modification and change timestamps; normal external replacement invalidates them. They are not a new source of truth. The full journal still consumes memory, and cold load/save costs still depend on its size. A file edited concurrently by an external process is not a transaction coordinated by these instance locks; the existing revision conflict model remains important.

## Measured Pi comparison

The committed `scripts/benchmark_song_reads.py` compares installed modules with a temporary candidate module overlay in a separate Python process. It loads real metadata without printing song contents or connecting an engine. It checks that transport is idle and unarmed before every sample and compares document/history SHA-256 fingerprints before and after. Both completed runs reported unchanged metadata. It used the installed Python environment/configuration and the same ten-song library. The candidate overlay contained the modified metadata modules; it did not replace the running application.

Each sample includes the method call and JSON encoding. These are sequential, small-sample observations, not controlled load testing or HTTP/browser timings. OS caches and background browser activity were not controlled. Values below are approximately milliseconds.

| Read path | Five samples (ms) | Encoded bytes |
| --- | --- | --- |
| Installed full read | 685.81, 697.92, 644.68, 651.19, 671.98 | 844,318 |
| Candidate full read | 756.22, 126.21, 92.44, 92.74, 92.44 | 844,318 |
| Candidate compact catalog, after those full reads | 17.47, 14.39, 14.55, 14.46, 14.50 | 94,074 |

The compact payload is approximately 89% smaller. The warm catalog took approximately 14–17 ms versus 645–698 ms for the installed full read in this comparison. The first candidate full read took approximately 756 ms: caching does not eliminate the first journal parse/validation. A cold catalog request was not separately timed. The first detail opening still downloads a full library, though subsequent server reads benefit from the cache.

Expected user benefit is a faster warm Songs list and less repeated reference/status work. No defensible numerical gain is yet available for deployed page loads, save completion, command latency, CPU/RAM usage, audible latency or dropout rates. The old review's browser samples are not an after-change comparison. Moving disk work off the event loop should reduce blocking, but does not remove disk-write duration or contention.

## Validation

These are correctness checks, not performance measurements. All used existing local dependencies; no software was installed on the Pi.

- Python: 100-test service/HTTP/Songs/reference/workflow run passed during implementation; 69-test follow-up passed after batch and compact-WebSocket coverage. Final focused performance/reference-verification/alignment run: **17 passed in 15.09 s**, including the final input guard and external replacement assertion. Runs overlap and must not be summed.
- Native engine rebuilt in Linux/WSL. Native/playback-buffering/song-record-start run: **25 passed in 24.16 s**. Uses simulated/local audio conditions, not Pi physical capture.
- JavaScript unit tests: **87 passed**. TypeScript and Vite production build passed; tracked production assets were rebuilt.
- Final Songs browser fixture passed desktop/mobile workflows, including catalog hydration, preventing compact records from being saved, reference controls and section timing review.
- Additional timing/reference regression run: **50 passed in 32.48 s**. This overlaps other runs and does not certify musical accuracy.

New focused tests are in `tests/test_performance_reads.py`; browser fixtures in `tests/song-workspace-browser.mjs`; native telemetry assertions in `tests/test_native.py`. Coverage includes cache copy isolation/invalidation, revision conflicts, journal recovery, nonblocking reads, compact save rejection, conditional status, batched missing-song handling, fresh command storage checks, and first/delta/changed/reconnected WebSocket frames.

## Decisions and remaining validation

**Adopt in this change:** revision/file-aware caching, compact catalog, batched reference summaries, conditional idle status, off-event-loop disk work, display health caching and capture telemetry. These retain offline operation and existing file formats. Costs are bounded reference caches plus the current metadata/journal caches in RAM, extra invalidation logic and worker synchronization.

**Defer SQLite for authoritative Songs/history:** the measured warm-read overhead is substantially reduced without schema migration. SQLite would not by itself remove full payload transfer, validation or broad UI rendering. No database adoption or migration is justified by this comparison.

**Trial a rebuildable recording catalog only if later measurements warrant it:** follow the original review's concurrency, WAL/power-loss, backup and rollback criteria. Benchmark larger recording-library scans against incremental file indexing first, including recording I/O contention. Keep audio in files and the file metadata authoritative during any trial.

**Defer further waveform/export/research and status-context architecture changes:** their end-to-end impact was not measured here. The earlier suggestion to coordinate the local-analysis worker with capture is withdrawn for the current routes: `studio/ai_settings.py` returns 410 for retired start/resume actions and disables startup recovery. Changing unreachable worker scheduling would not address today's lag.

After an explicitly authorized deployment, measure cold/warm Songs list and detail opening, save/update completion and reference readiness separately on the installed app. Check reconnects and external metadata changes. Measure CPU/RAM, event-loop delays and storage latency with the same measurement conditions before claiming further gains. Physical recording/playback and longer-session validation remain separate authorized trials; inspect the new queue/sync telemetry alongside underruns/dropouts. A fast metadata benchmark cannot establish recording reliability.

## Deployment and rollback

No deployment or rollback was performed for this change. The temporary benchmark overlay was not a release. Source rollback can revert the implementation commit and rebuild the UI/native binary; persistent metadata formats remain compatible. A later release should preserve the existing installed release and use the project's release/rollback procedure, with idle/unarmed checks, metadata fingerprints and post-install health/browser validation. Cache contents disappear on process restart. No database restore or data migration is required.

## Installed release verification — 16 November 2026

Following explicit deployment authorization, installed `studio-20261116-performance` from implementation commit `e89a9c3f7eae49db79a701b2f095cec85bdd6abf`. The native engine was built on the Pi using its existing compiler/dependencies, CMake Release configuration and one low-priority compiler process. The staged release replaces the five changed backend modules, the production UI and the engine, preserving unrelated installed runtime files. Native binary SHA-256: `d67f010a4c66fe33a92936014ad029d4684cb9efff4ce4d1da6653a3ae4bc63c`.

`scripts/xrsm18_deploy.py` checked idle/unarmed transport, staged a new immutable release, installed it, rolled back to `studio-20261115-waveform-review-r4`, and reinstalled. Full saved-library responses and existing timing-job hashes matched the baseline. All served UI asset hashes passed. Both release manifests subsequently verified, and every patched backend/UI hash matched the local committed files. The old release remains available for rollback. No data migration was needed.

For a cleaner browser comparison, another guarded rollback/reinstall pair was performed after compilation finished. The final current symlink is `studio-20261116-performance`; web, engine and appliance services were active, and the bounded warning-or-higher web/engine journal query returned no entries. These checks are snapshots, not a guarantee about future operation.

### Actual browser timings

`scripts/measure_songs_page.mjs` used the same installed Chromium, Windows client, local-network HTTPS endpoint and 1440×1000 viewport on each release. Each run used a fresh browser context, followed by five reloads. A MutationObserver and animation-frame callback timestamped the visible Caroline list button with the browser's performance clock. This is visible-row timing, not first-contentful-paint or completion of all reference indicators. No network/CPU throttling was applied. The browser's first load has a fresh browser cache; server and OS cache state were not controlled. Background user activity remains a possible source of variance.

The settled runs below had no compiler or deployment running. Values are approximately milliseconds:

| Measurement | Previous r4 | Performance release |
| --- | --- | --- |
| First list load in fresh browser context | 1,141.2 | 375.7 |
| Five subsequent visible-list reloads | 939.8, 933.2, 924.8, 904.0, 911.2 | 135.1, 155.0, 131.8, 132.1, 131.3 |
| Median of those five reloads | 924.8 | 132.1 |
| First detail opening after list, one sample including automation | 135.0 | 851.7 |

Warm list median improved by approximately **86%**, or about **793 ms** in this small comparison. The first browser load improved by approximately **67%**. These are observed browser results, separate from the earlier isolated Python benchmark.

**Detail opening regressed in this comparison.** The previous list already held full song data; the new compact list fetches the full library on first detail opening. An earlier exploratory pair measured approximately 150 ms before and 388 ms after, showing substantial variation. That exploratory pair is not the headline comparison because compilation/deployment timing was less controlled. Do not describe all page interactions as faster. A per-song detail payload or carefully bounded prefetch is follow-up work; it must preserve revision conflicts and avoid competing with capture. Save completion times and fully settled reference-indicator timings were not measured in this deployment.

Browser Resource Timing also showed 17 completed Songs requests per old list sample versus two per new sample at the script's observation point (list read plus batched reference summaries). These counts are specific to this ten-song desktop layout, not a general bound. Search, opening detail, returning to list and a 390-pixel layout check passed; no page JavaScript errors were observed.

### Installed functional checks and limits

`scripts/verify_performance_release.py`, using the installed environment and modules, passed live catalog/full-read consistency for ten songs, summaries for every song, unchanged reference revisions, compact WebSocket frames and full initial frames on reconnect, session listing and native telemetry availability. It also exercised durable save/reopen/Undo/external-edit invalidation and the actual Songs save/Undo command path with compact-record rejection in a disposable directory. The live library was unchanged across these checks. The disposable fixture was removed automatically.

The prior local Python/native/browser regression evidence remains applicable to the implementation; it was not relabelled as Pi hardware testing. No production recording, playback, export, research or mixer-setting operation was initiated during deployment verification. The new native engine started and reported healthy idle status, but physical audio and long-session reliability were not retested. Queue/sync telemetry availability is verified; its behaviour under physical capture remains to be measured in an authorized audio trial.

Raw reports and screenshots are local under `artifacts/xrsm-18-deploy/`, excluded from Git. Committed evidence contains aggregate measurements and code only. Credentials, song contents and operational logs are not included.
