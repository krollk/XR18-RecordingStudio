# Latest result: Scribe lyric trial and speed requirement (12 November 2026)

Short line-onset gate PASSED: 8/8, maximum difference 0.20 s; shifted excerpt also passed. Full song run in cloud; long aligner failed, so overlapping excerpts recovered partial results. Final 44/69 saved lyric lines corroborated, 25 need review. Separate Studio draft sympathy-cloud-lyrics-20261112 saved; original songs/chords preserved. Do not claim full-song verification or calibrated accuracy.

Additional actual usage approximately $0.16: Replicate invoice $0.02 -> $0.18, existing credit, no purchase. Usage-priced additional $0.156051530230075; failed public-model run is unbilled. Original $5 budget ID unchanged; conservative remaining $3.9441200270707704 including old $0.72 reserve. No local ML, manual uploads, OpenAI unlock or new API token needed. No running inference should remain.

USER SPEED REQUIREMENT: normal song interpretation must not take 20 minutes. Proposed normal path: one transcription pass, only targeted verification, three-minute end-to-end deadline, return partial/flagged results instead of long retries. Deep validation optional. This deadline is NOT deployed or benchmarked yet; do not present it as achieved. Further paid tests in this run were declared finished.

Full evidence/report: artifacts/pi-audio-fallback-20261112/scribe-lyric-report.md. 11 mocked tests passed. Production Research UI unchanged; workflow is currently Pi scripts plus additive saved draft.

--- Historical notes below ---

# Specialist cloud candidate — 12 November 2026

Status: tested on 12 November. Pi connection works, eight inference calls succeeded, but lyrics FAILED the short gate twice (3/8 within 0.5 s). Chords passed consistency (10/10 within 0.35 s; 99.09% label overlap). Full song withheld. Replicate invoice $0.02 rounded; runtime-priced $0.02203344721095. Existing $5 budget has $4.15338186334686 remaining under its guard. See `artifacts/pi-audio-fallback-20261112/replicate-short-report.md`. Do not describe the song as verified or this candidate as production-ready.

The proposed quinten-kamphuis aligner below was REJECTED before inference after source review found equal-span word grouping and evenly distributed fallback timestamps. Actual tests used cureau/force-align-wordstamps and victor-upmeet/whisperx (version 655845d6190ef70573c669245f245892cd039df4b880a1e3a65852c09252f5cc). The account is connected with a dedicated XR18-Song-Verification token stored encrypted on the Pi; Default was masked and not reused. No further account creation, unlock, or token transfer is needed for a subsequent authorized test. The earlier proposal below is retained as history, not the installed production workflow.

## Candidate selected for a bounded trial

Use Replicate's existing hosted public models. No models are installed on the Pi, no custom cloud image is built, and no model weights are uploaded. The Pi already retrieves and fingerprints the official digital Beggars Banquet performance automatically. Retain the existing original-album default and no-upload user experience.

The workflow would run:

1. Reuse the exact official audio and existing sourced lyrics; withhold the old guessed timings. Cache by audio SHA, lyric-text hash and pinned model versions.
2. Separate vocals in the cloud with [cjwbw/demucs](https://replicate.com/cjwbw/demucs). Retain original mix for chord analysis. Check duration preservation before aligning.
3. Align the existing lyric text to isolated vocals using [quinten-kamphuis/forced-alignment](https://replicate.com/quinten-kamphuis/forced-alignment). Cross-check with [cureau/force-align-wordstamps](https://replicate.com/cureau/force-align-wordstamps), a stable-ts/Whisper-base aligner. Neither model is proven on this recording. The second aligner is a cross-check, not ground truth.
4. Analyse the original mix with [triadmusic/chord-detection-cnn-lstm](https://replicate.com/triadmusic/chord-detection-cnn-lstm). It returns chord_segments with start_time/end_time/chord. Compare a shifted excerpt and preserve unknown/no-chord regions. Do not fit labels to a remembered E/D/A chart.
5. Run a short excerpt first; require word coverage, finite chronological times, meaningful confidence, independent line-onset agreement, and stable non-empty chord changes. Proposed tolerances remain 0.35 seconds for overlapping starts and 0.5 seconds for independent lyric onsets. These are acceptance tolerances, not claimed measured accuracy.
6. Only if the short test passes, process the complete 378.1466875-second recording and retain per-cue evidence. Merge lyric and chord events by their common audio clock, including instrumental sections. Save a separate reviewable draft; never replace the user's song automatically.

Known published model revisions:

- Chords: be95be0303fd42000c413aec595922499f8b946d65416f31fb0034c2daf81f19, confirmed in the live model API page.
- Forced alignment: 566a5a9530375ba0428344b66027520e83f832527bc04c5c4770cea1d3e6fcc7, shown in the model's API reference.
- Demucs and stable-ts revisions must be resolved and pinned from authenticated model metadata before a paid submission. Do not guess versions or input schemas.

## Budget

Continue existing budget ID sympathy-5usd-20261112, job e4f174a5-32d1-41ad-b376-a8e353b4db1e. Never create a fresh $5 allowance.

- Existing limit: $5.00.
- Previous native test recorded usage at published rates: $0.075309.
- Current conservative token cost guard: $0.092178 (higher than usage-priced cost).
- Prior container reserve retained: $0.72; this is a reserve, not an asserted billed charge.
- Available under that guard: $4.187822.
- Proposed maximum additional inference allocation: $2.00 across short and full tests. This is a cap, not a cost estimate or a new spending request.

[Replicate pricing](https://replicate.com/pricing) currently lists T4 at $0.000225 per processing second and CPU at $0.000100 per second. Public models charge processing time; setup/idle time is free per the [billing documentation](https://replicate.com/docs/topics/billing). Model-page typical run prices are not per-song quotes.

Before each POST, reserve its hardware rate times the server-side Cancel-After deadline, plus a margin, in the SAME ledger. Stop before the shared $5 limit or $2 candidate allocation. Keep the reservation if an outcome is uncertain; do not automatically replay the POST. Cache prediction IDs and resume read-only polling. Record returned processing time separately from final billed charges.

Check account billing before the first job. Do not buy a minimum credit package that exceeds the remaining budget, subscribe to anything, or enable auto-reload. If the account cannot fund this trial within the existing allowance, stop and report that constraint.

## Access blocker

No Replicate token is configured in the inspected local environment; the live model page is signed out and disables running. It states that signing in accepts Replicate's terms. A one-time account connection is required; the OpenAI key cannot authenticate to Replicate. No key should be pasted into chat. The production credential/UI integration must wait until provider access and the short test are proven, so this is not an installed replacement for Research song yet.

## Other candidate checked

[Music.AI's alignment module](https://music.ai/modules/utilities/lyrics-and-speech-alignment/) explicitly supports sung lyrics, and its [chord module](https://music.ai/modules/transcription/chords/) returns timestamped harmonic annotations. Published pay-as-you-go rates are $0.09/minute for word alignment and $0.04/minute for chords; optional vocals add $0.07/minute. Those three operations on this recording would be approximately $1.26 before repeats or other modules. However, the live dashboard sign-in page offers new users only 'Get Enterprise access', despite documentation advertising free signup. The published $25 credit offer belongs to the $25/month Professional plan, not a verified free trial. Do not assume new-account access or purchase that plan under this $5 budget.

No provider result has been tested on Sympathy for the Devil. A suitable API and plausible cost do not establish reliable musical accuracy.
