# Current Phase 3 checks — 14 November 2026

Result: **not passed** on installed release `studio-20261114-song-shortcuts`.
Saved arrangements were not edited. Both retained original files matched their saved SHA-256 identities.

Follow-up: the transport failure was reproduced and fixed in `studio-20261114-reference-resume-fix`. See [the fix and repeat hardware checks](xrsm-3-resume-fix.md). The musical alignment uncertainties below remain open.

## Current audio alignment

The current API snapshots were compared with the earlier full/cropped audio-derived Beat This outputs. Saved offset and BPM were applied before comparison. This is a new comparison of the current grid, not a new acoustic transcription or human listening sign-off. The 60 ms screening tolerance is not a perceptual accuracy guarantee. Beat agreement does not verify bar phase or section identity.

Whiskey currently has a saved offset of 0.6211278195488723 seconds at 133 BPM. Its current structure fingerprint is `53cd65f5a20855f3534d90f0d8c84a03adc9df88e3a512e8c1e570d3f625c3ed`. This is an estimated constant-BPM grid, so earlier measured-map section verdicts cannot be transferred to it.

- Opening, Intro 1, Verse 1 and Instrumental 1 remain uncertain (approximately 0.62–65.13 seconds). Agreement is inconsistent across these passages.
- Verse 2 through Chorus 3 (approximately 65.58–249.19 seconds) has at least 95% eligible-beat agreement in both existing tracker runs for each section. That corroborates pulse only; bar phase and named section boundaries remain unverified.
- Outro 1 (approximately 249.64–285.28 seconds) has 60% beat agreement in each run and remains uncertain. Unmapped audio is not certified.

Sympathy retains zero offset at 116 BPM. Verse 2 and Chorus 2 remain disputed, particularly approximately 93–116 seconds. Chorus 2 has no beats within 60 ms of either full-mix tracker run, but the earlier exact-reference drum-stem analysis favoured the existing phase. This conflicting evidence does not justify shifting the map. Other mapped sections agree with both tracker runs on eligible beats; section identity and full-song listening still need sign-off.

## Installed Pi/XR18 transport

Tests started only while idle and disarmed. Reference, click and voice gains were effectively silent (reference gain 1e-12, below PCM resolution; other gains zero). These tests exercise the physical playback device and cursor, not audible mix quality. No loopback waveform was captured in this run.

The Whiskey pause/seek/resume sequence reproduced `Playback device stopped accepting audio`. The retained failed status shows an idle engine at reference frame 6872521 (143.177520833 seconds), a pending reference operation and zero reported xruns. The device accepting no audio is not equivalent to an underrun, and zero xruns does not make this a pass. The first test's cleanup attempted a reference-stop after automatic failure and received HTTP 409; the subsequent status inspection confirmed both returns off and the full song snapshot unchanged.

Sympathy's independent repeat failed the resume-progress assertion. An earlier attempt was confounded by the previous error remaining in application status, so it is not counted as a new engine failure. The later failure establishes that this test did not observe expected cursor progress; it does not establish the same underlying cause as Whiskey. The final report confirms all saved songs and all map/alignment file hashes unchanged, idle transport and both audio returns off.

The engine's error originates in its two-second no-successful-write guard (`engine/main.cpp`). That identifies the failure condition, not its root cause. No engine changes or deployment were made.

## Evidence and remaining work

`artifacts/xrsm-3/phase3-current/` contains current song/status snapshots, `current-grid-comparison.json`, `failed-transport-status.json` and `transport-report-sympathy.json`. `transport-report.json` is the initial all-zero-volume validation rejection, not a successful hardware run. The repeatable transport probe is `scripts/xrsm3_current_transport_check.py`.

Phase 3 stays open. Diagnose pause/resume/seek device starvation before certifying repeated navigation, then repeat the integrated UI and audible full-recording checks. Live mix balance, saved-alignment restart, lyric following, status-icon navigation and full-duration drift were not newly certified by these failed runs. No uncertain map was marked verified or silently corrected.

The live status also reports backups not configured. Earlier inclusion of reference files in backup inventory must not be represented as an operational backup. Recovery acceptance remains open.
