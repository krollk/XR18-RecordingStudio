# Reference audio with clicks and announcements

The subsequent [live alignment update](xrsm-3-live-alignment.md) replaces the fixed prepared mix with live level adjustment and saved offset/BPM alignment. The earlier implementation notes below are retained as historical validation context.

## Playback-controls correction

The follow-up UI uses the normal **Play song** button for both practice and reference playback. Enabling Reference audio no longer hides the stage, run of show or transport. Pause/resume, Stop and mapped beat/bar navigation appear in that same playback area. The main section/bar/beat display now reads the reference cursor, including after a paused seek; unmapped passages show no invented musical position.

The separate reference-player box and acknowledgement checkbox have been removed. A compact unverified-alignment warning remains beside Play, and detailed findings live in a collapsed disclosure below the toolbar. Source-retention and JSON-import controls are no longer part of the playback flow. The backend still receives explicit unverified-map acknowledgement when the user presses Play with reference selected; map verification status is not changed.

Validation: TypeScript/Vite build, two reference-position adapter checks, and browser verification of Play, Pause, seeking to bar 2 while paused, Resume and Stop. This correction changes only the frontend; deployment checks compare backend files and the native engine byte-for-byte with the physically tested reference-mix release. Temporary verification tabs are closed after testing so they are not mistaken for the live appliance.

Deployed as `studio-20261114-reference-controls`; rollback to `studio-20261114-reference-mix` and reactivation passed. Saved songs and timing maps were unchanged, and the appliance finished idle. Evidence: `artifacts/xrsm-3/reference-mix/controls-deployment-report.json`.

The song options toolbar now sits beneath the song title, above the workspace tabs. Click, Spoken cues and Reference audio each have an on/off switch and their own level. Selecting Reference audio exposes the combined reference transport; the detailed reference storage, timing map and section-alignment information is in a collapsed expandable panel below the toolbar. Timing uncertainty remains visible before playback and at the current mapped position.

The three signals are prepared into the same PCM file and use the existing native audio transport. Pause/resume and beat/bar seeks therefore affect them together. Levels and output routing are set before playback; stop and restart to change the mix. Mono duplicates the summed reference and cues on USB 17/18; Left and Right restrict the complete mix to the selected channel. Maximum component gains reserve headroom: reference 0.5, click 0.2 and speech 0.3, multiplied by their individual level sliders, with a final peak guard.

Spoken announcements use the same placement rule as practice playback: announce the next section during the previous section's final bar. Custom cues use their saved bar and override a section announcement occupying that bar. Placement uses measured anchor times, not the saved practice BPM. A cue requires a fully mapped bar and its following bar boundary. Missing speech, incomplete timing and clips too long for the available bar are reported and omitted. The first section has no mapped preceding bar and is explicitly omitted. Count-in, practice tempo changes and recording tail do not apply to reference playback; the reference file determines its end.

No saved arrangements or timing-map anchors are changed. The maps remain unverified. The level percentages are relative mix controls, not loudness measurements or a claim that every source sounds equally loud.

Validation: frontend TypeScript/Vite build; 63 Linux tests covering the reference lifecycle and ordinary song/cue regressions; synthetic waveform checks for exact cue sample placement, independent gains, silent unselected output channels, click-only output and cache separation. Browser inspection confirmed the top toolbar, independent selectors and expandable panel. Physical loopback and deployment evidence is retained under `artifacts/xrsm-3/reference-mix/` when completed.

The physical XR18 test passed with a synthetic reference, mapped clicks and a spoken “Check alignment” cue. Captured USB 17/18 matched the exact prepared waveform in seven sampled windows, including the cue passage; all four seek segments matched their requested source positions. Pause/resume, missing-map rejection, acknowledgement and return restoration passed, with no reported xruns. This verifies the transport and mix, not the unresolved musical alignment of the retained commercial references.

Deployed `studio-20261114-reference-mix` on 14 November 2026. Activation, rollback to `studio-20261114-reference-maps`, and reactivation passed. The final checks found saved songs and all existing timing-map anchors/reviews unchanged. The app finished idle. Reports: `report.json`, `physical-analysis.json`, and `deployment-report.json` in the evidence directory.
