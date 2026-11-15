# XRSM-5: detecting and repairing timing after edits

The revised timing panel appears in the song workspace, including Arrangement. It detects missing timings, imported lengths that no longer match the edited section, out-of-section chord positions, and changes since a timing repair. A saved edit to the source identity, tempo/meter, section geometry, lyric text or chord chart invalidates affected playback coordinates while preserving the original evidence. Renaming a song does not invalidate its timings.

Affected sections are selected automatically. **Research selected sections** starts one combined candidate; **Save edits & research timing** saves a dirty draft using the normal revision check first. Section selection is optional. **Accept reviewed corrections** applies the batch in one durable history entry. Nothing is accepted automatically. Reject/cancel leaves the saved song unchanged. The latest batch is recovered from the Pi, so it is available across browsers rather than tied to one browser's storage.

## Audio analysis

Lyrics receive paired section alignment followed by bounded phrase-level refinement when a line fails. A shortened onset hypothesis may be used to recover a stable phrase start while preserving every displayed word; such a result deliberately leaves the ending unknown. Each section is limited to ten alignment requests, with included ElevenLabs credits and overages disabled. Failed components remain explicit and do not erase successful evidence from other sections.

Chords are newly analysed from the retained recording, using the synced beat grid. A separate, single-threaded audio worker compares harmonic constant-Q features with Fourier chroma and bass evidence. It groups evidence into chord changes rather than showing frame-level guesses. Supported major/minor triads become chart proposals. A `5` suffix can indicate a root/fifth estimate whose major/minor quality remains unresolved. Unsupported passages retain explicit candidate labels and recording times for review. Chord events have bounded endings so playback does not sustain a supported chord across an unknown passage.

The worker also measures nearby percussive-onset offsets as a diagnostic check against the synced grid. This does not independently prove the section boundaries or downbeat labels. It never moves section boundaries or changes lengths to force a match. Sections without supported reference anchors remain unresolved.

The harmonic representations follow the approach described in the [librosa chroma documentation](https://librosa.org/doc/0.11.0/auto_examples/plot_chroma.html). Classification rules and score margins are engineering review gates, not calibrated accuracy probabilities. Distorted guitars, missing chord thirds, inversions and extensions remain limitations. A chord at the excerpt's first beat represents the harmony sounding there; its earlier onset may lie outside the analysed section.

## Verification

Local checks: 30 Python regression tests, 19 frontend timeline tests, TypeScript compilation and the production build pass. Tests cover detection, preservation of text/structure, stale-result rejection, component failure, cancellation, batch chord acceptance and durable undo.

The Pi's existing audio environment has NumPy, SciPy and librosa. A synthesized C-major / A-minor / F-major progression was identified with changes at the known 3-second and 6-second boundaries. This is a path check, not a benchmark of recognition accuracy on real music. Evidence: `artifacts/xrsm-5/v2/synthetic-result.json`.

The exact retained Whisky recording was hash-checked before local acoustic trials. Chroma methods disagreed on some real passages; uncertain results are kept for review rather than forced into the chart. Fresh deployed phrase-refinement and combined-candidate results are to be recorded after installation.

The prepared release is `studio-20261114-timing-repair-v2`, based on the installed `studio-20261114-timing-repair`. Installation uses `scripts/xrsm5_v2_deploy.py`, with library/history backup, rollback checks and comparison of saved songs and reference maps. No candidate is to be accepted during validation.

## Deployed app validation, 14 November 2026

The v2 deployment and rollback checks passed; saved songs and reference maps were unchanged. In the browser, detection flagged 11 sections and a single research action ran Verse 3 and Chorus 2 together. The candidate contains four lyric proposals for each section, including the previously unresolved Verse 3 final line at approximately 145.12 seconds. Chorus 2's final two phrases remain outside the edited eight bars. The full saved library, including revision, still matches the deployment baseline. Nothing was accepted.

The deployed chord worker failed. Reproducing library initialization with an unavailable home directory exposed Numba's unwritable cache error. Setting an explicit writable NUMBA_CACHE_DIR fixed initialization and the full retained Chorus 2 worker run completed (five candidate events, with uncertainty gates still applicable). This does not yet prove the corrected worker inside the service sandbox. A cache-path correction is staged as studio-20261114-timing-repair-v21 and awaits interactive sudo installation, followed by another in-app check. Evidence: artifacts/xrsm-5/v2/app-validation.json and cache-fix-result.json.

## V21 completed validation

Installed release `studio-20261114-timing-repair-v21` passed deployment rollback checks. Fresh combined research was triggered in the app for Verse 3 and Chorus 2. Both acoustic workers completed without component errors. Verse 3 produced four lyric proposals and seven chord proposals; Chorus 2 produced four lyric proposals and two chord proposals. Fourteen uncertain chord passages and the two out-of-section Chorus 2 lyrics remain explicitly flagged. Verse 3 line 3 has a proposed onset but no supported ending. Power-chord/root-fifth proposals do not establish major/minor quality.

The app displayed the new chord charts and restored the same ready, unapplied candidate after a browser reload. The full saved library, including revision, remained equal to the pre-deployment baseline. No accept or reject action was taken. This verifies the research workflow and preservation of the arrangement, not independent musical correctness of every estimate. Evidence: `artifacts/xrsm-5/v2/v21-app-validation.json` and `v21-deployment-report.json`.

## V22 individual review (staged, installation pending)

Each lyric, proposed chord and uncertain chord passage now has a Listen control. The Pi prepares a bounded recording excerpt with a 1.5-second lead-in and serves it from a same-origin audio endpoint supporting range requests. Playback uses the browser's audio output; the recorder transport is not started. If autoplay is blocked, the native player provides Play. Repeated Listen restarts the excerpt.

Accept and Defer persist choices in the existing candidate without changing the saved library. Unsupported entries cannot be accepted. Apply accepted changes only writes accepted lyrics and accepted chord intervals, preserving chart fragments outside those intervals. Other rows remain untouched. The original evidence and deferred proposals remain in the candidate, with applied item IDs tracked to prevent duplicate application. Subsequent partial application is supported; normal library Undo restores the saved version. Stale revisions/maps block writes. Legacy whole-batch acceptance is disabled for v2 candidates.

Validation: 33 relevant Python tests passed (12 environment-specific tests skipped); 19 frontend timeline tests passed; TypeScript and production build passed. Actual Whisky evidence was used in tests for partial acceptance, a second application, deferred-item preservation, original lyric/structure preservation, stale rejection and undo. Six excerpts (lyric, chord and uncertain chord in both Verse 3 and Chorus 2) were generated on the Pi from the fingerprint-matched recording and retrieved via the actual HTTP handler, including byte-range requests. Test library and candidate were unchanged after listening. The live candidate still equals the pre-test snapshot and the live saved library remains unchanged. No new ElevenLabs research was needed.

Release studio-20261114-timing-repair-v22 is staged. The installer backs up and compares every pending job as well as songs and reference maps. Interactive sudo installation and final in-app control/playback verification remain pending. Evidence: review-listen-validation.json and review-live-baseline-check.json under artifacts/xrsm-5/v2.

## V22 installed browser verification

The v22 deployment reported rollback tested and pending reviews, songs and maps unchanged. A browser reload was needed to load the updated controls. In the live app, Listen played the retained Verse 3 and Chorus 2 lyric and chord excerpts; the audio element reported progressing time, loaded media and no errors. An uncertain Chorus 2 chord excerpt also played and its Accept button was disabled. Accept and Defer were exercised on Verse 3 lyric 1 and Chorus 2 chord 1; accepting enabled Apply accepted changes, and deferring left the song unapplied. Apply was never clicked.

The two test choices were restored to their original pending states through the review API. Comparison with the install backup confirmed the full saved library and all proposal evidence unchanged, with no applied items. Explicit pending entries may now exist in the choices map; these are semantically identical to the original absent/default pending entries. A browser reload showed both tested items Awaiting review and Apply accepted changes (0) disabled. Evidence: v22-ui-review-validation.json and v22-deployment-report.json in artifacts/xrsm-5/v2. This confirms browser playback operation, not an independent listening judgment of the musical estimates.
