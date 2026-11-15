# XRSM-3 phase 3 — Pi/XR18 verification and rollout

Subsequent map publication and the section-uncertainty UI are documented in [the revised-arrangement timing-map report](xrsm-3-timing-maps.md). The release names below record the phase-3 rollout at that point.

Completed on 14 November 2026. The Pi is running `studio-20261114-reference-playback`. Rollback to `studio-20261114-one-bar-announcements` was exercised successfully, followed by reinstallation of the verified candidate.

The candidate is based on the installed `studio-20261114-one-bar-announcements` package, overlaid with the reference storage/transport modules, Songs and backup integration, built frontend and a freshly compiled ARM engine. Test songs and renders use an isolated directory under `/home/xradmin/xrsm-3/phase3`, separate from the production library and recordings.

`scripts/xrsm3_integrated_hardware.py` starts the full candidate app and native engine against the physical XR18. It checks the production transport is idle and disarmed before stopping its services. It saves Aux-return and USB 17/18 routing, disables the test return's speaker/monitor destinations, captures the pre-EQ digital return, then restores routing and restarts production services in cleanup. Only the test stereo return is retained; intermediate captures containing other inputs are removed.

The fixture contains a deterministic changing-frequency reference and an explicitly unverified variable-tempo map. It tests missing-map rejection, acknowledgement, arrangement invalidation, retention after analysis-cache removal, recording exclusion, uninterrupted playback to EOF, pause/resume and forward/backward bar/beat navigation. These synthetic anchors test transport accuracy, not the musical accuracy of historical song analyses.

Hardware testing exposed inconsistent sample quantisation: native seeks truncated fractional samples while the renderer rounded them, and the position lookup compared rounded source positions to unrounded seconds. Reference seeks and lookup now use the render's sample positions. Resume also requests a queue reset at the frozen source frame so queued pause silence is discarded. Ordinary recorded playback keeps its existing seek conversion and pause behaviour.

`scripts/xrsm3_integrated_analysis.py` compares windows from the physical return with the exact mixed reference/click WAV and checks that captured navigation segments match the requested source positions in order. Capture start offset is not a latency measurement. Tiny stereo differences are assessed in 24-bit PCM units, not assumed to be bit-identical.

`scripts/xrsm3_deploy_verified.py` requires successful hardware and waveform evidence before staging a release. It uses the existing appliance update/rollback mechanism, checks application/native health and compares saved songs, recording file sizes/modification times and captured console settings at each transition. Exact identified references are retained before the rollback exercise; originals must survive both rollback and reinstallation. No historical timing maps are invented or marked verified.

## Results

- Initial ARM regression suite: 65 passed.
- After adding fractional-sample cases and the first native fix: 15 reference/buffering tests passed.
- Final native/reference/buffering regression group: 15 passed; the strengthened native resume test also passed.
- Physical run `hardware-r4`: all eight integration checks passed. Pause held the source cursor, four forward/backward seeks selected the correct bar/beat at the rendered sample, and EOF/Stop restored the return. No underrun/overrun was reported for the uninterrupted run.
- The 48-second physical reference/click capture matched the rendered waveform at six sampled positions on both return channels using one constant capture offset. Each measured correlation exceeded 0.99999. The best stereo lag was zero samples; the largest channel difference was 142 units of 24-bit PCM, so the channels are not claimed to be bit-identical.
- All four captured post-seek source segments matched in the requested order, each with measured correlation above 0.99999.
- Observed API resume-to-cursor progress was approximately 0.33–0.44 seconds. This includes polling and setup; it is not a measured acoustic latency or an instantaneous-resume guarantee.
- Update → rollback → update completed successfully. Both releases became idle with the native engine online. Saved song records and existing recording file sizes/modification times were unchanged; captured mixer values and routing matched before/after each transition.
- Four fingerprinted originals were copied into the recording drive's durable reference store: Motorcycle Emptiness, Sympathy for the Devil, Whiskey In The Jar and Hypersonic Missiles. Their retained files survived rollback and reinstallation. All four correctly report missing timing maps.
- Caroline, No One Knows and She Sells Sanctuary report unavailable reference identity in the app. The separate historical Caroline/Sanctuary baseline copies remain preserved; their association is not guessed.
- The installed HTTPS UI was checked in a browser. Sympathy displays “Audio: retained · Timing map: missing”, disables Start reference playback and leaves ordinary Play song available.

The first rollback attempt was rejected because the old release contained six unmanifested generated `.pyc` files. Every original file matched its manifest hash. The generated files were moved to `/home/xradmin/xrsm-3/phase3/old-release-bytecode`; the original manifest/code were unchanged. Rollback then passed through the normal appliance controls.

Evidence is in `artifacts/xrsm-3/phase3/{hardware-report.json,physical-analysis.json,deployment-report.json,final-status.json,regression.log,final-regression.log}`. Physical stereo captures and the complete isolated test state remain on the Pi under `/home/xradmin/xrsm-3/phase3/hardware-r4/`.

## Tested rollback

When idle, disarm and Return Live if necessary, then use Setup's appliance rollback action. The previous release is `studio-20261114-one-bar-announcements`. This exact transition has been tested with the retained references present. Rollback switches application/native code; it does not remove the durable reference files. Reinstall `studio-20261114-reference-playback` through the prepared-release update action to return to this build.

The production timing maps still require explicit recording-specific beat/section associations. Transport verification does not turn model estimates into verified musical anchors. Existing baseline copies without a saved song fingerprint remain separate rather than being attached by title alone.
