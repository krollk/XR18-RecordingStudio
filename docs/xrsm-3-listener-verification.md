# Listener verification and reference count-in

The song toolbar now has a **Verification** checkbox. Turn it on to reveal **Checked by ear** checkboxes beneath each section name in the run of show. Tick or untick while stopped or playing; checks save immediately without starting, stopping or seeking playback.

The song list also shows **Checked by ear** when every current section is checked. Partial or invalidated checks show **Needs review**, including a structure edit that leaves no matching map. The badge appears in desktop Status cells and mobile song cards. Headphones/book shortcuts remain available. An empty arrangement is never labelled checked. This does not certify lyric timing or suppress other song-review issues.

Listener checks are stored in separate `.verification.json` files beside the retained reference map. They bind to the exact recording/map, arrangement and saved offset/BPM. They do not edit arrangements, timing anchors or saved alignment. Changing that basis requires another listening check. Save or revert an unsaved alignment before ticking sections. These are listener approvals, separate from acoustic model verification; existing detailed uncertainty notes are retained. Backup inventory includes the check files.

Reference playback now honours the same Off/1/2/4-bar count-in selector as ordinary playback; the default remains four bars. The count-in ends at the first mapped beat of section 1, including Whiskey's Opening. A derived PCM copy supplies any required leading silence, leaving the exact original recording untouched. Any recording lead-in falls in its aligned place. The first section announcement plays during the last count-in bar when a fitting speech clip is available. Click and voice gains/selections still apply. The On Stage panel shows count-in bar/beat, and Pause/Resume and Stop continue to work. Alignment nudges are disabled until the count-in finishes.

Count-in requires a mapped first beat for section 1; it does not invent a missing opening anchor. A count-in does not certify the reference grid or change musical alignment.

## Verification and release

- TypeScript/Vite production build passed.
- 26 combined Linux tests passed, covering existing reference/native playback, buffering, saved alignment, listener checks and derived count-in sample placement.
- Isolated browser: toolbar toggle revealed section checkboxes, a tick survived reload/reopening, four-bar reference count-in appeared in On Stage, pause held the count-in and resume continued into playback. Test song only; no real song was checked on the listener's behalf.
- Isolated physical XR18 fixture passed all 14 checks, including the existing transport/mix checks, listener approval during playback without restarting, and a four-bar count-in entering the first section. Both mixer and USB routing were restored.
- Independent analysis of the first seven seconds of the captured stereo return matched 16 count-in clicks, the first-section announcement and reference entry with correlation above 0.99999. Capture offset is not a latency measurement. The analysis uses the fixture's known 158 BPM base and saved tempo scale; an initial comparison using the wrong scale was corrected before this pass.
- Deployed `studio-20261114-listener-verification`; rollback to `studio-20261114-reference-resume-fix` and reactivation passed. Deployment compared saved songs, anchors, review metadata and saved alignments and found them unchanged.
- Installed Whiskey and Sympathy checks passed: four-bar count-in, pause/resume during count-in, transition into the first section's bar 1/beat 1, then four forward/backward navigation cycles per song. Saved song records and all map/alignment file hashes remained unchanged. Final transport was idle, error-free, with both returns off. No production listener checkboxes were ticked by these tests.

Evidence lives under `artifacts/xrsm-3/listener-verification/`. Production real-song count-in/navigation results are in `real-song-transport-report.json`. Scripts include `xrsm3_verification_hardware.py`, `xrsm3_count_in_waveform_analysis.py`, `xrsm3_verify_listener_release.py` and `xrsm3_deploy_listener_verification.py`.
