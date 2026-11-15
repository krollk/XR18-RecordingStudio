# XRSM-3 isolated playback prototype — 14 November 2026

This is an engineering prototype, not an installed Studio feature. It uses the real Pi and XR18 with a separate renderer and ALSA playback/capture processes. The installed release is unchanged.

## Baselines and access

The owner's renewed sudo session restored access to the service cache. No permanent permission change or credential export was needed. Scoped manifest inventory is in `artifacts/xrsm-3/cache-inventory.jsonl`.

All four saved songs with reference fingerprints had intact originals: Motorcycle Emptiness, Sympathy for the Devil, Whiskey In The Jar and Hypersonic Missiles. Their bytes were copied and hashed again under `/home/xradmin/xrsm-3/baselines/<sha256>/reference.webm`, with adjacent manifests. See `baseline-report.json` in the local evidence directory.

She Sells Sanctuary's archived cloud job also retained its original. Caroline's original was in the local PC analysis archive and matched its historical fingerprint; it was copied to the Pi and checked again. These two saved songs lack reference fingerprints, so the baseline reports retain the analysis provenance without asserting a verified association with the current edited arrangements. No original needed re-downloading. No One Knows has source-based score/lyric research and no saved audio-analysis identity or exact audio URL; it remains without an attached audio baseline.

The baseline directory is outside disposable analysis jobs but remains a prototype store on the Pi system card. Production drive storage, automated ownership/cleanup, backup/export and song linking are still phase-2 work. The files are not covered by the existing recording backup inventory.

## Harness and measurement method

- `scripts/xrsm3_reference_prototype.cpp`: separate C++ renderer, compiled on the Pi. Reads a decoded mono reference through mmap; advances source position once per unpaused output frame; emits mapped clicks from ordered source-frame anchors. Reference and click occupy USB 17 and 18 separately for measurement. The production design may mix them; separating them here makes errors measurable.
- `scripts/xrsm3_hardware_probe.py`: requires idle/disarmed Studio, snapshots Aux and USB-send controls, stops the web/engine services for exclusive PCM access, configures USB 17/18 return capture, mutes Aux to speakers and restores its saved controls in `finally`. It restarts the services afterward. Capture of channels 1–16 is discarded; retained evidence contains only the two test return channels.
- `scripts/xrsm3_analyse_loopback.py`: compares independently captured click onsets with the anchor schedule and checks pause interiors. For actual music, cross-correlates captured reference windows against the decoded source PCM, including after navigation.

Constant and varying-interval synthetic runs last 48 seconds each. Each applies three two-second pauses/resumes and three source-frame seeks. Their reference markers share the renderer's event accumulator with click; they test transport/output continuity, not an independently detected musical beat. The real reference uses retained Sympathy bytes with the matching archived model beat map. Full playback includes the unanchored final tail; no invented tail clicks are added.

Commands are scripted at exact output frames. They are not asynchronous UI commands. These tests do not measure browser-to-device control latency, flushing arbitrary queued PCM, stale WebSocket messages or visual playhead behaviour. Production will need explicit transport epochs and audible-position acknowledgement before those behaviours can be claimed.

The capture starts before playback. Reported absolute offsets therefore include the deliberate capture lead-in and process startup; they are not device-latency measurements. Offset variation and relative reference/click displacement are the synchronisation measurements.

## Results

The constant run returned 83 scheduled clicks; the variable run returned 87. Each run had exactly constant click offset throughout, with zero frames of offset spread or first-to-last change. Both return channels' marker onsets matched sample-for-sample. All six pause interiors contained zero samples. ALSA reported no underruns or overruns in these runs.

The full retained Sympathy reference played all 18,151,040 decoded frames (approximately 378.15 seconds) through the XR18. All 693 mapped clicks matched with zero frames of offset spread and zero first-to-last offset change. Cross-correlation against the source at 5, 90, 180, 270, 350 and 375 seconds found the same reference offset in every window. Correlation exceeded 0.99999998 in those windows. The click threshold onset was one sample after the reference offset, consistent with its zero-valued first sine sample. The approximately 20-second unanchored tail played intact without extra clicks. No ALSA underruns or overruns were reported.

These are observed integer-frame results for this run, not a universal latency/accuracy guarantee. `artifacts/xrsm-3/hardware-report.json` confirms restoration of the inspected Aux and USB-send settings. `synchronisation-analysis.json` contains the measured offsets. A mid-run process snapshot showed approximately 60 MiB renderer resident memory and approximately 1% CPU; it is not a peak or stress benchmark.

The additional 48-second real-reference navigation run passed all 82 expected clicks with zero offset spread, three silent two-second pause interiors, and three seeks. Six sampled windows before/after navigation matched the expected source positions with a constant reference offset and correlation above 0.9999999999. Its evidence is `navigation-hardware-report.json`, `realnav/events.jsonl` and the `realnav` entry in `synchronisation-analysis.json`.

Across the four runs, 945 mapped clicks were detected at their expected schedule positions after accounting for a fixed capture offset per run. No underruns or overruns were reported. Both hardware reports confirm Aux/USB restoration. `final-status.json` confirms idle/disarmed Studio, online engine and console, inactive temporary returns and the unchanged `studio-20261114-one-bar-announcements` release.

Exact captured stereo samples remain on the Pi at `/home/xradmin/xrsm-3/{constant,variable,real,realnav}/return.npy`; source PCM, beat-frame maps, routing snapshots and device logs are alongside them. These files and the retained baselines were left on disk. Local reports and event traces are under `artifacts/xrsm-3/`. Python scripts passed syntax compilation and the native renderer compiled and executed on the Pi.

## Boundaries

This validates a shared-frame rendering approach only to the extent measured in the reports. It does not independently validate the model beat map against the song's musical downbeats, or resolve the estimated tail. Speakers were muted; no human listening assessment is claimed. Mmap plus a separate pipe-fed ALSA process demonstrates feasibility, not the final engine's bounded read-ahead design or its behaviour under injected disk stalls. Normal routing restoration is checked; crash/power-loss recovery for this prototype is not established.

The shared-frame playback feasibility gate now has physical evidence. The remaining phase-1 timing decision is how to review/repair uncertain musical anchors and expose unmapped regions. Phase 2 must still implement durable production asset ownership, asynchronous control/queue flushing, audible playhead reporting and recording exclusion inside the installed app; the prototype does not replace those requirements.
