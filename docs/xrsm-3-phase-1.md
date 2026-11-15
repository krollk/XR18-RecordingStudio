# XRSM-3 phase 1 — reference lifecycle and playback feasibility

Investigation: 14 November 2026. No application deployment, library edits, paid analysis, mixer writes or audio playback were performed. Phase 1 is partially validated: Pi decode feasibility passed; integrated XR18 synchronisation and acoustic timing accuracy remain unverified.

This describes the initial investigation. The subsequent authorised physical tests and recovered cache access are documented in [the isolated playback prototype report](xrsm-3-playback-prototype.md). Read that report for the updated hardware and baseline findings; acoustic correctness of the model timing maps remains a separate limitation.

## Evidence and current lifecycle

The read-only probe is `scripts/xrsm3_phase1_probe.py`; its captured output is `artifacts/xrsm-3/pi-probe.json`. It ran on XR18-SoundEngineer, release `studio-20261114-one-bar-announcements`, idle and disarmed before and after. XR18 USB streams were stopped and advertised 18-channel packed 24-bit, 48 kHz operation. This observation does not establish current 44.1 kHz support.

1. `studio/song_reference.py` validates recording identity and downloads WebM/Opus bytes. The manifest records SHA-256, video/channel identity, byte count and duration. The field named decoded duration comes from ffprobe format duration; it is not a verified PCM frame count. Limits are 30 MiB and 1,800 seconds. Cache reuse hashes the bytes again.
2. `scripts/song_native_research.py` places explicit references beneath the cloud job's `reference/` directory. Automatic selection can reuse an exact-query reference from another recent job after hash checking. This creates cross-job ownership, not a durable song-owned asset. Explicit references reuse their own folder; they do not take that cross-job search path.
3. Cloud research attaches `audio_quality.source_manifest` to the draft. Local analysis stores audio and measurements under local job folders; cancellation retains cached measurements. Hosted-agent fallback also downloads and fingerprints bytes, then uploads an expiring copy. Provider upload expiry is independent of local file retention.
4. `studio/songs.py` saves song JSON in `.songs.json` with document history. Saving does not promote the reference bytes into song-owned storage. The inspected retrieval/job paths have no song-reference-aware garbage collection. This is not proof that external maintenance never removes job folders.
5. `studio/backups.py` includes `.songs.json` and its history but does not inventory these job-owned references. Backup creation also currently requires a completed recording. `studio/song_research_audit.py` deliberately exports JSON evidence without audio. Existing song JSON imports cannot restore missing audio bytes.

Production service-state directories and the recording directory were not readable by the SSH account; passwordless sudo was unavailable. Consequently a complete production cache inventory could not be established. The application API did expose seven saved songs: three without audio-quality metadata and four with source manifests. A manifest alone does not prove its referenced bytes remain available.

## Timing assessment

`engine/song_timeline.h` advances beats using sample_rate * 60 / section BPM. It supports section tempo changes, not measured variable beat intervals within a section. `frontend/src/song-clock.ts` likewise projects musical position using uniform beat_frames within the confirmed bar. Both need a reference-mode clock contract.

The saved Sympathy for the Devil map reports 173 measured bar intervals and ten estimated tail bars beginning at 357.69 seconds. Its affine source-clock fit reports a median inlier residual of approximately 0.190 seconds and explicitly says independently_calibrated=false. These are model-fit diagnostics, not listening accuracy measurements.

Archived evidence in `artifacts/motorcycle-research-20261112/final-evidence/sympathy/validation/music-playability-evidence.json` contains 693 model beat timestamps from 0.42 to 357.69 seconds. An endpoint-aligned constant grid differs by approximately 0.176 seconds mean absolute residual and 0.446 seconds maximum. Intervals range approximately 0.43–0.67 seconds. Calculation output: `artifacts/xrsm-3/timing-assessment.json`. This diagnoses disagreement with a uniform grid; model errors may contribute. It does not prove real tempo fluctuation or beat correctness. The final approximately 20 seconds of that reference lack these model beat anchors.

Conclusion: existing section BPMs and affine source-clock fits are insufficient evidence for full-recording reference synchronisation. Preserve raw beat/downbeat candidates, review their meter and section assignment, and expose unverified regions. Never extrapolate the estimated tail while claiming measured alignment. Acoustic review of representative early, middle, late and transition downbeats remains required, followed by full-song listening.

## Proposed storage contract

- Store immutable original bytes on the mounted recording drive under `.song-references/<sha256>/`, outside disposable job caches. Validate the mount and existing free-space reserve before writes. Stage, hash, sync and atomically publish before linking a song revision. Never overwrite an existing asset with different bytes.
- Manifest v1: asset hash, source URL/provider identity, original format/bytes, verified decoded frame count and rate, decoder/version, decode offset convention, derived PCM hash and timing-map IDs. Preserve original bytes; derived PCM is regenerable. Fixed-rate conversion is allowed to match the device; practice-tempo time stretching is not.
- Timing-map v1: asset hash, map revision/hash, arrangement revision, pulse convention and ordered anchors containing source frame, section ID, bar, pulse, provenance and review status. Require finite in-bounds strictly increasing frames and unique musical positions. Represent lead-in, tail and uncertain gaps explicitly. Structural edits invalidate affected associations without erasing the arrangement or original evidence.
- Song JSON references asset and map IDs. Commit links with the existing revision check. History, undo, drafts and active playback pin assets. Cleanup is explicit and only removes assets unreachable from saved/history/active references after a grace period; use recovery trash before permanent removal.
- Backups must include reachable originals, maps and manifests, verify hashes and support song-only snapshots. Portable song bundles include those files; JSON-only export clearly reports omitted audio. Imports validate paths, size limits, hashes and map association before publishing.
- Older songs remain usable in click-only mode. Recover existing audio only after matching its stored hash. A changed download is a new reference requiring review, never a silent repair. Missing audio/map does not delete arrangement edits. Automatic migration must not invent reference identity.

## Proposed playback contract

Use the existing native engine and XR18 output stream, extending the song renderer with bounded read-ahead PCM. Keep disk/decode work off the USB writer. Use one source-frame cursor for reference samples, click events and position reporting. Retain submitted-output-frame accounting separately so ALSA output delay resolves to the correct audible source position.

At each mapped anchor, emit the click at that exact decoded frame. Interpolate the display only between confirmed neighbouring anchors, rather than using a section-wide BPM. Unmapped regions can play audio but must report unavailable musical position/click coverage. Reference disable should mute its contribution without changing the timeline; ordinary practice mode retains its existing tempo rules. Disable nudges/default-BPM bypass in reference mode.

Pause must freeze the source cursor and flush queued output; keep the USB clock fed with silence if needed. Resume starts at the confirmed paused frame. Seek must flush audio, click/cue state and stale clock history, refill at the target source frame, then acknowledge the new transport epoch. Distinguish requested and applied position; discard messages from older epochs. Explicitly test compressed decoder priming by deriving a canonical PCM file before playback.

Reference mode uses the current verified song-output routing and recovery mechanism. Reject entry while recording, armed, soundchecking, previewing or otherwise using the transport; also reject recording starts while reference mode owns it. Check and reserve ownership under the existing service lock. Start with count-in disabled in reference mode; a later pre-roll design must not trim the recording's lead-in. Spoken cues must be rebuilt against the measured map or disabled with an explanation.

## Pi feasibility results and limits

Two readable retained references matched their manifest SHA-256 values. Full stereo decode/resampling to 48 kHz completed successfully to a null sink: approximately 285 seconds and 378 seconds of audio decoded in approximately two and three seconds respectively, with approximately 50 MiB maximum resident memory. Exact run logs are in the probe JSON. This supports pre-decoding on the Pi, not real-time USB playback reliability. Stereo 48 kHz signed 32-bit PCM needs 384,000 bytes per second: approximately 0.69 GB for the current 30-minute limit. Prefer disk-backed PCM and a bounded ring buffer over loading complete recordings into RAM.

The current song renderer already combines click and speech in one 18-channel buffer on USB 17/18. Existing generic recorded playback implements pause and seek, but its controls reject song mode; reference transport cannot be added solely in the UI. The native song renderer, timeline, service ownership checks and browser clock all need coordinated changes.

No reference-plus-click prototype was sent through the physical XR18. Decode benchmarking does not measure device latency, pause tails, seek correctness, underruns or drift. Production cache permissions also prevented checking every saved reference. These are explicit outstanding phase-1 checks, not passing acceptance criteria.

## Next gate before dependent implementation

1. Obtain read access to the service-owned reference cache through an authorised diagnostic/export path; match each saved manifest to intact bytes and raw timing evidence.
2. Review the candidate beat maps acoustically; resolve missing/estimated regions and agree an alignment tolerance. Proposed engineering targets, not measured results: scheduling within one output sample of supplied anchors; no accumulating relative audio/click drift; musical anchor error assessed separately against reviewed downbeats.
3. Build an isolated frame-mapped renderer prototype and run it on the Pi/XR18 with known constant and variable-tempo test audio. Capture waveform/clock evidence over a full reference, repeated pause/resume and seeks, and verify unchanged live routing after stop/error. Test bounded memory and buffer starvation.
4. Decide count-in/cue behaviour and approve the map-readiness policy based on those results. Only then treat the phase-1 hardware/timing gate as complete. XRSM-4 shares the mode rules; XRSM-5 must consume the same immutable asset/map identities.
