# Reference stems and offline practice

[XRSM-42](https://kelvinkroll.atlassian.net/browse/XRSM-42)

## Use

Save a song with its retained reference recording. In Songs, choose **Split into
stems** beside the record icon. The dialog shows the current step. While saving
the cloud output, it shows how many of the six files are saved and how much data
has arrived for the current file. It also counts the blocks prepared for offline
playback and tells you if local conversion is waiting for the recorder to be idle.
Hide it and reopen it with
**View split progress**, including after a reload. When the saved reference has
valid stems, the toolbar shows a disabled **Stems ready** button. Configure
Song lookup and Replicate in Setup to start a split.
Cancellation preserves the original recording and any previous completed
generation. **Resume split** reconnects to the existing prediction after an
interrupted download. After a terminal failure or an uncertain submission,
**Retry split** starts a new paid attempt.

The five playback groups are **Vocals, Guitars, Bass, Drums and Other**. Other
includes the model's piano output. The transport toolbar has one icon button
per group, with all five enabled by default. Use the **Playback settings** gear for
individual stem levels. Muting a group or changing a stem level uses the
synchronised stems. Restoring every group to full level returns
to the original master. At least one group remains enabled. The existing
overall Reference level, click, voice and output routing still apply. The same
controls are available during mixer timeline playback, for permitted shared
Showtime controllers, and in downloaded Reference practice.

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

Stem practice packs include the generation, asset hashes and frame metadata.
Ready stems are included automatically, including when they are added after a
song was first downloaded. Connected refresh detects the new pack revision.
The previous complete pack remains usable until the replacement passes size/hash
checks and the IndexedDB transaction commits. Version 1 master-only packs and
version 2 PCM packs remain playable.

Reference practice uses eight-second, interleaved PCM chunks and one AudioWorklet
cursor for all six stereo sources. It buffers the current and next chunk rather
than decoding six whole songs. Missing PCM freezes the common cursor. One shared
resampling phase handles a device sample rate different from the retained rate.
Mix choices stay in that device's local storage. Practice needs no cloud or Pi
connection after a successful download. The pack list shows the downloaded size
and stem availability. [XRSM-43](https://kelvinkroll.atlassian.net/browse/XRSM-43)
adds the [compressed version 3 pack](xrsm-43-practice-compression.md).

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
An output transfer that stops delivering data times out after 30 seconds. Resume
keeps completed files, restarts the incomplete file and uses the saved prediction
ID. Expired cloud output may require a new paid attempt.

The spending target is US$0.25 per explicit attempt, with a provider deadline of
900 seconds. The estimate uses the T4 rate checked on 18 November 2026 and leaves
headroom below that target. This is a compute-time guard, not a guaranteed invoice
cap. No automatic fallback provider or paid retry is used.

Jobs live in private Pi state under `reference-stem-jobs`. Committed generations
live alongside the reference in `recordings/.song-references/<audio-sha>/stems/`.
They contain six float WAVs and a manifest. Older generations also retain
portable PCM until verified for reclamation. Rate-specific twelve-channel native
playback WAVs are derived caches. Backups include committed generation manifests
and assets. See [storage maintenance and rollback](xrsm-76-stem-storage.md).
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

The ARM candidate compiled on the Pi and all 127 staged files were verified.
The Pi activated `studio-20261118-reference-stems`, rolled back to
`studio-20261118-shared-showtime-r5`, and activated the new release again.
The installer verified the served assets and compared the song library,
timing and alignment files, and research worker with their pre-installation
state. It passed every comparison.

The qualification script initially could not open its file under the
administrator's home directory as the Studio service user. It ran successfully
through standard input as that user. The installer now uses that invocation.

Replicate ran one prediction for the retained **Hypersonic Missiles** by
Sam Fender. All playback sources shared 11,423,360 frames at 48 kHz. The
zero-lag reconstruction correlation was approximately 0.9977. Replicate
reported approximately 27.4 seconds of compute, giving an estimated US$0.0062
at the documented T4 rate. Actual billing was not checked. The trial verified
the retained source hash and compared the complete saved chart, approved
chord and lyric timings, the master beat-map file and saved alignment before
and after publication. Independent API snapshots also matched the pre-install
library chart, all 516 anchors and saved alignment.

The first Samsung offline start exposed a packaging bug. Vite had embedded the
worklet as a data URL, which the installed app's script policy rejected. The
worklet now ships as a separate file from the Studio origin and appears in the
practice cache manifest. The production build and browser regression passed with
the new asset. The Pi activated `studio-20261118-reference-stems-r2` with only
UI assets changed. Package comparison confirmed identical backend and engine
files. The installer verified the served assets, saved library and protected
timing files. `studio-20261118-reference-stems` remains the immediate rollback
target and `studio-20261118-shared-showtime-r5` remains available.

On the connected Samsung SM-X526B, Showtime followed live reference playback
while Studio switched Master to solo guitar and back. The Pi's run and playback
clock stayed the same, and the API rejected disabling the last selected stem.
The tablet automatically upgraded the existing version 1 practice pack to
version 2 using the same pack key. It verified all 30 PCM chunks before replacing
the original download. The installed pack uses approximately 266 MiB.

With network access disabled in the tablet WebView, the app reloaded from its
cache. The worklet produced nonzero samples in Master and solo guitar while
the same playback clock continued to advance. The guitar level changed during
playback, the final enabled stem stayed protected, and pausing held the frame.
After the test the Pi returned to idle. The saved chart, beat anchors and master
alignment again matched the pre-installation evidence. This verifies playback
and timing preservation. An audible isolation review and iPad Safari check
remain open.

## Pi stem request fix

[XRSM-46](https://kelvinkroll.atlassian.net/browse/XRSM-46) fixed the Split into
stems, Retry and Cancel requests when the Pi launches via `python -m studio.web`.
The authenticated routes now use the stem controller registered by the running
app. Previously the integration handler imported a second web module identity
and looked up an application key that the running app did not own.

The failing Lonely Boy requests left no saved job or prediction ID. Its retained
reference fingerprint matched, the drive met the reserve check, and Replicate's
read-only account check passed. An authenticated smoke test on the installed Pi
code verified all three routes with an isolated worker. The focused local suite
passed 33 tests, including reproduction of the original HTTP 503 before the fix.

The guarded updater installed `studio-20261119-stem-endpoint`, rolled back to
`studio-20261119-practice-cues`, and reinstalled the fix. The release changes
only the two backend modules. The saved song library and timing and alignment
files matched through the exercise.

After approval, one Replicate prediction for **Lonely Boy** finished and
published Vocals, Guitars, Bass, Drums and Other. The master and stems share
9,295,360 frames at 48 kHz. Reconstruction correlation was approximately
0.9973. The Songs API returned ready, with the new generation attached to the
saved song and all 540 beat anchors present. The complete chart and saved
master timing files matched the pre-split checks. Replicate reported about
25.9 seconds of compute, with an estimated compute cost of US$0.0058 at the
configured rate. Billing and musical separation quality were outside this
check.

## Long reference uploads

[XRSM-47](https://kelvinkroll.atlassian.net/browse/XRSM-47) fixes the upload
failure seen on **Motorcycle Emptiness**. The roughly 130 MB float WAV exceeded
Replicate's documented 100 MB file limit, and the failed upload created no
prediction. [Replicate input files](https://replicate.com/docs/topics/predictions/input-files)

Studio leaves room for multipart overhead. When the float upload exceeds
99 MB, it prepares a 24-bit stereo FLAC at the same 44.1 kHz sample rate. The
unaltered float WAV still provides the local master and reconstruction check.
An upload that remains oversized after compression stops before prediction
creation. Provider 413 responses on the file upload route now identify the
size failure explicitly. The one-prediction spending guard still applies.

The focused suite passed 35 tests. It covers the original WAV path, FLAC
frame counts and sample precision, the size preflight, and a mocked provider
413 response that never reached prediction creation.

The guarded Pi release `studio-20261119-stem-upload` passed rollback to
`studio-20261119-stem-endpoint` and reinstallation. A local dry run on the
retained **Motorcycle Emptiness** recording reduced the measured upload from
130,169,180 to 68,578,572 bytes. The float WAV matched the original failed
upload byte for byte. Both formats had 16,271,136 stereo frames at 44.1 kHz
and started at frame zero.

The one approved FLAC prediction finished and all five stem groups are ready
on the saved song. The master and stems share 17,710,080 frames at 48 kHz,
and the retained checksums passed. The saved chart, master alignment and
all 664 beat anchors were preserved. Replicate reported about 34.8 seconds
of compute, an estimated US$0.0078 at the configured rate. Listening quality
and actual billing were outside this check.

## Split progress and download recovery

[XRSM-60](https://kelvinkroll.atlassian.net/browse/XRSM-60) adds progress during
cloud output download and local playback preparation. The previous dialog
displayed the same indeterminate track for both stages and continued to show
Song lookup setup guidance after the job had started.

On 20 November 2026, the original **Whiskey In The Jar** job finished on the
Pi and the Songs API reported all five groups ready at 48 kHz. Its job
timestamps show about 12 minutes from queue to ready, including about nine
minutes in local preparation. Replicate reported about 27 seconds of compute.
Studio uses the Pi's CPU to prepare the upload, verify stem alignment, merge
piano with Other and build playback assets. The stage times do not identify the
cost of individual local operations or measure listening quality.

The TypeScript/Vite production build, Songs browser fixture and 35 focused
Linux tests passed. The recovery fixture simulated an interrupted transfer and
verified that Resume reused the prediction and skipped the completed file.

### Pi rollout on 20 November 2026

The Pi runs `studio-20261120-stem-progress` from [5ef6737](https://github.com/krollk/XR18-RecordingStudio/commit/5ef6737a26aa3e54ec9910738641fee03304c31d).
The integration used the installed `studio-20261120-showtime-viewport` baseline
to retain the current Showtime and Song lookup changes. The production build,
Songs and Showtime browser fixtures, and all 35 focused Linux tests passed on
that integration.

The release was staged while a research job was active. The idle guard activated
it after the job finished. The Pi returned to idle with the hardware engine
online. The recorder status and UI entry point also passed trusted HTTPS
checks. Verification covered 10 served UI files, four updated backend files,
and 93 other runtime files that matched the baseline. The saved song library
and all 837 protected timing records matched their pre-deployment snapshots.
**Whiskey In The Jar** remained ready, and the live Resume route rejected a
malformed request before any cloud submission.

`studio-20261120-showtime-viewport` was verified before activation and remains
the rollback target. The rollout used the existing stems and did not exercise
rollback or submit a new paid split. The FFmpeg packing benchmark is separate
from this release.
