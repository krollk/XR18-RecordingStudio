# Recording Studio performance review

Review date: 15 November 2026. Delivery issue: [XRSM-18](https://kelvinkroll.atlassian.net/browse/XRSM-18).

**16 November follow-up:** The owner subsequently authorized implementation. See [changes, measurements and validation](xrsm-18-performance-improvements.md). One finding below needs correction: the local analysis implementation in `studio/song_local.py` is retired in the current `studio/ai_settings.py` routes (start/resume return 410; startup recovery is disabled). Its pause coordination is therefore not a current runtime bottleneck. The original observations below are retained as historical review evidence; they do not describe a deployed optimized release.

## Conclusion

The reported Songs lag is supported by measurement even with only ten songs. Five read requests made locally on the Pi took approximately 669–701 ms each and returned 844,318 bytes. Three reloads in desktop Chrome showed the song list after approximately 1.24–1.28 seconds, including browser automation overhead. Opening an already-loaded song was much faster in one sample, approximately 183 ms including automation overhead.

Prioritize the Songs read/update path, reference-status requests and broad UI updates. A SQLite database is a reasonable trial for a future recording catalog, but it is not the first fix for these ten songs. Changing the storage engine alone would leave full-library validation, oversized responses and repeated browser work intact.

The short idle observation showed available RAM and no reported throttling. It does not establish recording headroom. No audio, exports, research, deployment or stress tests were initiated, and no application code or device settings were changed.

## Evidence and conditions

The checkout was clean at `70539051f85841513f3382e9ab5d1b2218db29f6`. Jira issues XRSM-1 through XRSM-17 were inspected at summary/status level and the existing Notion delivery record was read. None covered this review, so XRSM-18 was created. The installed release was independently read as `studio-20261115-waveform-review-r4`; its current symlink agreed. SHA-256 hashes of installed `studio/service.py`, `studio/web.py` and `studio/storage.py` exactly matched the checkout. Other source references below describe the checkout; this was not an exhaustive installed-file comparison.

Read-only SSH and loopback HTTP observations were taken on 15 November, starting at approximately 23:20 Europe/London. Transport was idle and unarmed before request sampling and remained idle at its completion. Background browser activity was not controlled. Later browser samples used a new Chrome tab on the installed HTTPS site; the user's existing tab was left intact.

| Observation | Result and limits |
| --- | --- |
| Hardware | Raspberry Pi 4 Model B Rev 1.1; `free -m` reported 3,795 MiB total RAM and 3,387 MiB available |
| Swap | 2,047 MiB configured, 0 used in the snapshot |
| Temperature and throttling | 60.8°C; `get_throttled` returned `0x0` in this sample |
| Recording storage | `/dev/sda1`, kernel `ntfs3`, mounted read/write with `noatime` |
| System sampling | Five one-second `vmstat` intervals after the initial cumulative row: 95–98% idle, 0% reported I/O wait, zero reported block input/output and swap activity at that resolution |
| Process CPU | Separate three-second `/proc` sample: web PID 153019 approximately 13.33% of one core; engine PID 153018 approximately 0.33%. This does not isolate the cause of web CPU use |
| Services | `xr18-web`, `xr18-engine`, appliance and sharing services active. Initial check used nonexistent `xr18-studio`; its inactive result was not an application outage |
| Logs | No warning-or-higher entries returned for web/engine since 23:00 in the bounded journal query. This is not proof of no historical errors |
| Status GET | Five sequential loopback reads: 3.71, 4.10, 3.40, 3.46, 63.29 ms; last response 16,364 bytes |
| Session GET | Five sequential loopback reads: 3.31, 3.12, 3.10, 3.17, 3.11 ms; three sessions |
| Takes GET | One request per session: 5.16 ms / 1 take; 29.47 ms / 15 takes; 3.34 ms / 0 takes. Largest response 29,410 bytes |
| Songs read | Five sequential POST requests with `action: read`: 668.76, 694.41, 700.90, 670.20, 689.91 ms. Ten songs; response 844,318 bytes. A later read returned ten history summaries |
| Reference status | Three sequential reads for the first three library entries: 53.70 ms / 303 bytes unavailable; 8.12 ms / 303 bytes unavailable; 64.28 ms / 70,572 bytes retained. These are not representative of every song |
| Browser reload | Reload to visible Caroline button: 1,281, 1,253, 1,242 ms. Includes tool/automation latency and cached resources; not first-contentful-paint or fully settled reference indicators |
| Browser song opening | Back to list, then Whiskey In The Jar to visible detail heading: 183 ms, one warm sample. Reference controls may settle later |

Loopback timings use Python `perf_counter` around request and complete response read, with short pauses between requests. They exclude client LAN latency and browser rendering. Browser timings use elapsed wall time around reload/click plus a visible-element wait. Performance Resource Timing was unavailable through the browser tool's read-only scope. An initial detail wait targeted an incorrect exact Save button name and timed out; that sample was discarded, not counted as application latency.

Direct recording-directory access was denied to the SSH account. An attempted noninteractive privileged metadata profile required a password and was not performed. Consequently the time split between filesystem reads, JSON parsing, hashing and validation remains unmeasured. No credentials or song contents were retained in this report.

## Findings and recommended changes

### 1. Songs reads do substantial synchronous work for a small library

**High priority; measured endpoint delay, code-supported causes.** `Songs.read` in `studio/songs.py:286` calls `Document.read`, then validates every song with `check_record`. `Document.state/read` in `studio/edits.py:26` reads the current JSON and full history journal, hashes current values and deep-copies the selected value. `Songs.command` invokes this synchronously from the asynchronous web service. Wrapping the coroutine in `create_task` does not move this work off the event loop.

The history stores complete collection values. Although save-time pruning limits history, every read still parses its retained entries. Song count alone understates the amount of work: the current API response is about 844 KB. This is a credible contributor to the measured delay and to delayed unrelated status messages during reads; the exact contribution of each operation is not profiled.

**Adopt:** cache the validated current library by revision and file identity/change metadata, preserving external-edit detection. Separate lightweight list summaries from full song detail, history and export responses. Fetch detail when opening a song and retain it across list/detail navigation. Move unavoidable disk reads off the event loop with bounded concurrency and preserve revision consistency. Instrument parse, history load, validation and serialization before changing their semantics.

**Updates also need attention:** `Document.change` in `studio/edits.py:51` serializes entries to calculate sizes, writes the history, writes the compatibility mirror, writes history again and calls `read`. These durable operations run synchronously through song commands. This provides a code-based explanation worth investigating for reported update lag; no save was performed or timed in this review. Preserve the journal commit point, interrupted-mirror recovery, undo and conflict checks while reducing repeated work. Do not remove durability calls merely to make saves faster.

### 2. Reference indicators request far more than a list badge needs

**Medium priority; measured response size and code-supported request pattern.** `frontend/src/SongIndicators.tsx:9` fetches reference status per identified song, sending the full song. `studio/song_reference_transport.py:46` validates it and computes full reference status, alignment and verification. `studio/song_reference_store.py:133` reads and validates the timing map; the response includes anchors and review details. One sampled status response was 70,572 bytes. The browser visibly showed “Checking reference recording” after list rows appeared.

The selected-song hook (`frontend/src/useReferencePlayback.ts:14`) also serializes the full song to build an effect signature on render and refreshes full reference status every 1.5 seconds while idle. During Songs playback it switches subsequent polls to the smaller position response at 100 ms intervals. Thus an idle detail screen can repeatedly validate and transfer unchanged timing data.

**Adopt:** provide batched compact reference summaries keyed by song ID/revision, and fetch anchors/review details only when the selected workflow needs them. Cache validated maps by source/structure fingerprint and map revision. Share selected-song status between consumers, invalidate on edits and replace idle full-status polling with revision/change checks. Avoid full-song serialization on unrelated status renders. Retain the existing distinction between reference availability and verified musical timing. No claim is made that every reference read hashes the audio: the inspected status path does not do that.

### 3. Status polling multiplies filesystem and browser work

**Medium priority; code-supported, attribution unverified.** Each WebSocket runs its own sender (`studio/web.py:119`) and builds a full snapshot about every 200 ms. `Studio.snapshot` (`studio/service.py:242`) calls `Storage.check` synchronously; that includes mount/device checks, path operations and free-space queries (`studio/storage.py:130`). The sampled status body includes a long release list and other slowly changing information. At the configured nominal five snapshots/second, the sampled size implies approximately 82 KB/s of JSON per client before protocol overhead; this is a calculation, not measured WebSocket traffic.

`frontend/src/store.tsx:122` subscribes every screen to fast meters and song clocks. It replaces shared status on each full update. When armed or recording it also constructs new preference objects, which trigger the localStorage persistence effect (`:109`), even when destination/inputs have not changed.

**Adopt:** sample display-only storage health once in a bounded worker, publish a shared snapshot, move static release/setup data to slower or on-demand responses, and narrow React subscriptions. Persist preferences only when values change. Keep fresh mandatory storage checks at arm/start/commit and native reserve checks; never use a display cache to authorize recording. Existing bounded WebSocket sends and distinct meter/clock feeds are good foundations, not reasons to replace the transport.

### 4. Background analysis has a delayed pause boundary

**High priority for recording protection; code-supported risk, no reproduced dropout.** `studio/song_local.py:145` starts one low-priority worker with three-thread numeric-library limits, checks available RAM, and suspends its process group when transport is busy. The monitoring loop waits up to five seconds between checks; its status HTTP request itself has a five-second timeout. Thus pause is not an atomic prerequisite of recording start, and five seconds is not a guaranteed maximum overlap. Suspending the worker also retains its memory.

**Adopt:** add a shared resource coordinator that confirms local analysis is quiescent before capture starts, bounds its memory footprint and resumes only after recording/finalisation is complete. Preserve the single-job restriction and cached resume behavior. Audit cloud-worker local download/decoding stages against the same policy; the cloud job manager limits its own concurrency but that alone is not a global resource budget. Validate the start handoff with a simulated busy worker before a separate hardware trial.

### 5. Recording catalog scans will scale with metadata history

**Lower current priority; code-supported scaling concern.** `Storage.takes` (`studio/storage.py:198`) reads manifests and generation attempts. `Library.catalog` (`studio/library.py:166`) visits all sessions/takes and loads annotations/history, playlists and Trash. The catalog action is already offloaded to a thread; the direct sessions/takes GET handlers in `studio/web.py:97` are not. `frontend/src/LibraryTools.tsx:140` filters and renders all matching rows.

The current 16-take sample does not establish a catalog bottleneck, and the full catalog was not benchmarked. **Adopt** offloaded bounded reads and incremental caching first. **Trial** indexed search/pagination when representative library measurements justify it. Browser row virtualization is a conditional optimization for larger lists, not an explanation for today's ten-song lag.

### 6. Audio buffering and waveform processing already have useful safeguards

**Code-supported strengths and measurement gaps.** `engine/main.cpp:120` uses a bounded producer/consumer ring. Capture fails explicitly on queue exhaustion or ALSA overrun. Disk writes and periodic sync occur on a writer thread (`:217`). With 128 blocks of 1,024 frames, nominal full queue capacity is approximately 2.73 seconds at 48 kHz; it is not guaranteed stall tolerance because occupancy and partial reads vary. The raw sample arrays consume 9 MiB per ring, excluding metadata. Playback prefill checks for 16 queued blocks (`:561`), approximately 341 ms at 48 kHz, separate from ALSA and command latency.

Waveform generation requires idle transport, caches peaks by generation and runs in a native process at reduced priority (`studio/service.py:936`, `engine/main.cpp:1053`). Rendering similarly uses a native process; Main LR export uses guarded capture/routing. The timing timeline memoizes its waveform geometry but traverses the peak array when the visible range changes (`frontend/src/TimingTimeline.tsx:443`). No browser frame-time or live rendering benchmark was performed.

**Adopt measurement before buffer tuning:** expose queue occupancy/high-water marks, writer sync durations and underrun/overrun counters at low frequency. In a separately authorized recording trial, test sustained selected-channel recording on this NTFS drive with normal browser activity. Do not shrink audio buffers, weaken sync or reformat storage based on idle samples. Use viewport-indexed peak slices only if profiling shows waveform pan/zoom work is significant.

## Technology choices for the Pi

| Proposal | Decision | Reason and cost |
| --- | --- | --- |
| Revision-aware caches, compact responses, bounded workers | Adopt | Directly addresses observed reads and repeated work; bounded RAM and explicit invalidation required; no extra service or internet dependency |
| SQLite recording catalog | Trial after the above | Embedded local indexing fits a Pi; adds schema, reconciliation and recovery maintenance. No measured speedup is claimed |
| SQLite as authoritative Songs/history storage | Defer | Could avoid whole-journal rewrites, but changes conflict, undo, external-edit and rollback semantics. First measure history cost and implement compact read contracts |
| PostgreSQL, Redis or external task broker | Defer | No demonstrated need for separate daemons or remote infrastructure; adds deployment and recovery burden |
| Larger Pi, different filesystem or real-time scheduler changes | Defer | Current evidence does not establish resource exhaustion or scheduler failure |

SQLite is designed for local applications and embedded devices and does not require a separate database service ([official guidance](https://www.sqlite.org/whentouse.html)). Proposed catalog design: audio and JSON manifests remain authoritative; the database is a disposable, rebuildable index in private local application storage, never a database opened by clients over SMB. Index identifiers, summary fields and source revisions, not audio blobs. Reconcile external file changes while idle and validate authoritative manifests before operations.

Start a trial with a single bounded writer, short transactions and short-lived reads. Compare rollback journaling with WAL rather than assuming WAL wins. WAL allows readers alongside a writer, still has one writer at a time, requires local shared-memory access, and adds checkpoint work that must be kept away from capture. Long reads can delay checkpoints. Verify the deployed SQLite version and current fixes before adopting WAL ([WAL documentation](https://www.sqlite.org/wal.html)).

Power loss must never make the index the only source of a recording or song. Rebuild a corrupt/stale index from manifests; test interruption during indexing and resume. Do not relax authoritative data durability. Put rebuilds and bulk writes outside recording windows, bound cache size, and measure SD/USB I/O contention. A first catalog migration should build an index alongside existing files and support a feature switch back to file scans without reverse migration.

Back up authoritative files using the existing project strategy. The disposable index can be omitted and rebuilt. If retaining a live SQLite snapshot, use its supported backup mechanism rather than copying an active database file alone ([backup API](https://www.sqlite.org/backup.html)). Test restore with a missing index. This does not resolve XRSM-7: live status reported backups disabled/unconfigured.

## Validation and follow-up acceptance

The focused existing suite passed under the project's Linux/WSL environment: **24 passed in 11.95 seconds** across `test_health.py`, `test_storage.py`, `test_library.py` and `test_playback_buffering.py`. Command: `.venv-linux/bin/python -m pytest -q tests/test_health.py tests/test_storage.py tests/test_library.py tests/test_playback_buffering.py`. The default Windows interpreter lacked pytest; no dependencies were installed. The native buffering suite exercises the existing Linux engine/shim, not the physical XR18. These functional results do not certify production throughput.

For the next implementation, use the current ten-song payload plus larger synthetic fixtures, retain the current timing baseline, and measure the following independently:

1. Songs read parse/history/validation/serialization time; summary/detail payload bytes; event-loop delays while another browser reads; cold and warm runs.
2. Save acknowledgement and readback with representative retained history, conflict/undo/redo and interrupted-mirror cases. Use disposable data, not live edits.
3. Browser list-ready and reference-ready timings, detail opening, navigation back, input feedback and render duration. Use browser-native instrumentation when available; do not mix automation wall time with paint timing.
4. One versus several clients, ensuring transport acknowledgements remain timely during reads, and preference writes occur only on actual changes.
5. Worker-to-recording handoff, queue headroom and storage sync behavior in a separately scheduled hardware test. No independent musical accuracy claim follows from playback.
6. File cache versus SQLite on identical metadata at current and expanded library sizes, including cold start, incremental updates, missing drive, interrupted index writes, restore and rollback. Adopt SQLite only if measured benefit outweighs its complexity after the simpler fixes.

Proposed engineering targets, not achieved results or owner acceptance: warm current-library summary response below 100 ms on Pi loopback; list visible within 500 ms in a browser-native warm navigation measurement; no metadata-induced event-loop stall above 50 ms in the defined test; no extra audio xruns during the controlled trial. Report distributions and sample sizes rather than inferring percentiles from five requests.

## Delivery state

This is a documentation-only review. No release was installed, so deployment rollback is not applicable; the reviewed Pi release remains unchanged. Recommendations are future work. Live diagnostics, browser observations and local test results are separate evidence classes. The commit, Notion update and final Jira status are recorded in the delivery handoff and XRSM-18.
