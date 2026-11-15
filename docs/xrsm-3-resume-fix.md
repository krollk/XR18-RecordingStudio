# XRSM-3 pause/resume and seek fix

Deployed `studio-20261114-reference-resume-fix` on 14 November 2026. Update, rollback to `studio-20261114-song-shortcuts`, and reactivation all passed. Saved songs, maps and listening alignments were preserved.

## Failure and change

An isolated silent XR18 probe reproduced the failure at the first pause/seek/resume cycle. Diagnostic output showed ALSA reporting `RUNNING, available=0` until the two-second write watchdog expired. The reference transport had reset the USB endpoint with `snd_pcm_drop` followed by `snd_pcm_prepare`.

Reference resets now close and reopen the playback endpoint before continuing from the frozen or selected source position. The write-watchdog timer resets with the new endpoint. Failure diagnostics include the device state and available frames. Ordinary playback's pause path is unchanged. This establishes a working recovery for the observed hardware failure, not a claim about the exact kernel/firmware cause. Reference resets can have a brief restart gap; they are not guaranteed gapless.

## Verification

- The same silent XR18 probe passed 12 pause/seek/resume cycles (36 commands) with the fix.
- 21 focused Linux regression tests passed, including native reference transport, live mixing, alignment and ordinary playback buffering. Initial test-environment setup failures were resolved before this successful run.
- On the deployed app, Whiskey and Sympathy each passed 12 pause/seek/resume cycles at early, middle, backward and late positions. Paused cursors stayed frozen, seeks matched the selected anchor within one sample, and resumed cursors advanced. No xruns were reported.
- Reference off/on preserved alignment. An unsaved +10 ms nudge followed by Revert restored the saved alignment without writing it. Final comparisons found the complete saved song list and every map/alignment file hash unchanged. This test deliberately did not overwrite either saved listening alignment.
- The existing isolated XR18 loopback fixture passed all 12 checks, including live levels/muting, alignment changes, saved alignment reload in the synthetic fixture, pause/resume, beat/bar navigation, EOF, missing-map handling and recording exclusion. Mixer and USB routing were restored and production services restarted.
- Captured waveform comparison passed: independent reference gains matched their expected values, muting produced zero signal, and the reference/click/speech mix and shifted/scaled clicks matched their expected waveforms (correlations above 0.99999). Capture offset is not a device-latency measurement.

Real-song transport tests used effectively silent gain, so their cursor results are not a listening sign-off. The synthetic loopback separately checks actual audio output. Whiskey's opening/early sections/outro and Sympathy's approximately 93–116-second dispute remain unverified against musical ground truth; no anchors or uncertainty flags were changed.

Evidence: `artifacts/xrsm-3/resume-fix/diagnostic-report.json`, `regression.log`, `deployment-report.json`, `real-song-transport-report.json`, `report.json`, captured stereo WAVs, and waveform analysis output. Reproduction scripts: `scripts/xrsm3_resume_hardware_probe.py`, `xrsm3_verify_resume_fix.py`, `xrsm3_resume_loopback.py`, `xrsm3_resume_loopback_analysis.py`, and `xrsm3_deploy_resume_fix.py`.
