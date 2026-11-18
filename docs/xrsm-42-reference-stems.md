# Reference stems and offline practice

[XRSM-42](https://kelvinkroll.atlassian.net/browse/XRSM-42)

## Use

Save a song with its retained reference recording. In Songs, open **Reference
stems** and choose **Split into stems**. Starting or cancelling cloud work uses
the existing unlocked Song lookup connection. Progress remains visible after a
browser reload. Cancellation preserves the original recording and any previous
completed generation. A failed or uncertain attempt requires an explicit retry.

The five playback groups are **Vocals, Guitars, Bass, Drums and Other**. Other
includes the model's piano output. Select **Master** or **Stems**, then change
enabled groups and their levels during playback. At least one group remains
enabled. The existing overall Reference level, click, voice and output routing
still apply. The same controls are available during mixer timeline playback,
for permitted shared Showtime controllers, and in downloaded Reference practice.

All six stereo sources continue advancing when muted. Switching a source changes
its gain with a short ramp; it does not seek or restart the audio. Pauses, seeks,
section jumps, loops and count-in padding use a common recording position.

## Timing and version preservation

Stem completion changes only the saved song's `_reference_stems` association and
adds a `stems` checkpoint to its version history. Publication reads the latest
saved song under the existing document locks. It does not save a stale chart,
invalidate timing acceptance, rewrite beat anchors, or change saved alignment.
An ordinary browser save preserves the current server-owned association when
the reference recording is unchanged. Replacing the recording clears it.

Each generation identifies its actual hashed assets, including the portable
PCM chunks. Model parameters alone do not identify a generation because the
provider may use random shifts. Historical generations are never overwritten.
Restoring an older song version restores its original stem association, including
the absence of stems on versions saved before separation.

Practice-pack version 2 includes the generation, asset hashes and frame metadata.
Ready stems are included automatically, including when they are added after a
song was first downloaded. The existing connected refresh detects the new pack
revision. The previous complete pack remains usable until every replacement
asset has passed size/hash checks and the IndexedDB transaction commits. Version
1 master-only packs remain playable.

Reference practice uses eight-second, interleaved PCM chunks and one AudioWorklet
cursor for all six stereo sources. It buffers the current and next chunk rather
than decoding six whole songs. Missing PCM freezes the common cursor. One shared
resampling phase handles a device sample rate different from the retained rate.
Mix choices stay in that device's local storage. Practice needs no cloud or Pi
connection after a successful download. Packs are larger than the compressed
reference; the downloaded size and stem availability are shown in the pack list.

## Cloud and storage

The adapter uses `cjwbw/demucs`, version
`25a173108cff36ef9f80f854c162d01df9e6528be175794b81158fa03836d953`, with
`htdemucs_6s`, float WAV output and one common input attenuation/restoration.
It combines piano and other without independent normalisation. Returned frame
counts, finite samples, clipping and zero-lag reconstruction agreement are checked
before publication. Reconstruction agreement is a heuristic alignment gate,
not independent musical or source-isolation verification.

Credentials remain in the existing encrypted Pi store. Provider credentials are
never attached to output-file downloads. Downloads accept only the documented
Replicate delivery destinations. Persisted prediction IDs support polling and
download recovery; completed local downloads can finish after cloud URLs expire.
A lost submission reply is marked uncertain and is never automatically resubmitted.

The spending target is US$0.25 per explicit attempt, with a provider deadline of
900 seconds. The estimate uses the T4 rate checked on 18 November 2026 and leaves
headroom below that target. This is a compute-time guard, not a guaranteed invoice
cap. No automatic fallback provider or paid retry is used.

Jobs live in private Pi state under `reference-stem-jobs`. Committed generations
live alongside the reference in `recordings/.song-references/<audio-sha>/stems/`.
They contain six float WAVs, portable PCM chunks and a manifest. Rate-specific
twelve-channel native playback WAVs are derived caches. Backups include committed
generation manifests and assets, and exclude job staging and derived caches.
Local conversion waits for idle audio and checkpoints between bounded blocks;
FFmpeg conversion processes pause while audio is active.

Provider contracts: [model schema](https://replicate.com/cjwbw/demucs/versions/25a173108cff36ef9f80f854c162d01df9e6528be175794b81158fa03836d953/api),
[hardware pricing](https://replicate.com/pricing),
[prediction deadlines](https://replicate.com/docs/topics/predictions/create-a-prediction#prediction-deadlines),
[output retention](https://replicate.com/docs/topics/predictions/data-retention).

## Validation and deployment state

18 November 2026. The production TypeScript/Vite build passed. All 91 JavaScript
unit checks passed. The new browser test passed real worklet playback, repeated
live source changes without an epoch reset, minimum-one protection, pause,
section seeking and desktop/tablet/phone widths. The existing Showtime and Songs
workspace browser regressions passed.

The initial full Linux suite returned 884 passes and five failures. One new
stale-timeline-position regression was corrected. The other four failures were
reproduced on an untouched HEAD checkout with its original native engine:

- `test_song_local.py::test_only_trusted_same_origin_can_start_local_work` expects
  the retired local endpoint to start instead of returning its existing 410.
- `test_songs.py::test_prepared_voice_starts_with_click_timeline_without_numbers`
  observes zero rather than the expected native voice peak.
- `test_two_bar_cues.py::test_native_ignores_numeric_and_count_bank_clips` also
  observes a zero voice peak.
- `test_timing_review.py::ReviewTests::test_whisky_review_apply_and_undo` uses a
  fixture without the existing `versions` interface. Its retained evidence file
  was supplied to the baseline replay before confirming the same AttributeError.

A subsequent regression sweep passed 886 tests with precisely those four tests
deselected. This is not a claim that the unfiltered full suite passes. Focused
stem/timeline checks passed all 18 tests against both the working checkout and
the actual staged runtime candidate. They cover approved chord/lyric preservation, unchanged beat-map
and alignment bytes, song-version restore, backup inventory, cache reuse, damaged
assets, job recovery, native cursor preservation, and both engine sample rates.

The reviewed candidate is built from the installed runtime baseline, with only
the stem changes applied. Its ARM engine compiled on the Pi and staged hashes
were checked. The previous installed research worker is preserved. The connected
Samsung SM-X526B is available through ADB and its existing paired HTTPS Showtime
page is visible.

**Deployment and the paid Hypersonic Missiles qualification are pending Pi
administrator authentication.** The Pi still runs
`studio-20261118-shared-showtime-r5`. No paid separation has been claimed or
performed in this delivery record. Real stem output, tablet/offline playback,
audible separation acceptance and iPad Safari qualification remain unverified.

The staged installer performs idle checks, activation, rollback/reinstallation,
asset checks and byte-preservation checks before the single authorised
**Hypersonic Missiles — Sam Fender** cloud trial. That trial checks the exact
retained fingerprint and compares the entire chart, approved timing, master beat
map and saved alignment before and after publication. It reports measured
reconstruction and estimated compute cost separately from listening acceptance.

Record the actual deployment and tablet outcomes here after authentication;
leave XRSM-42 In Progress until the requested end-to-end work is complete.
