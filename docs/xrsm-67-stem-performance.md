# Reference stem creation performance

21 November 2026 · [XRSM-67](https://kelvinkroll.atlassian.net/browse/XRSM-67)

## Baseline setup

The saved Pulp recording of **Do You Remember the First Time?** is 262.841
seconds long. Studio used its exact 4,298,178-byte retained source and checked
its SHA-256 against the saved source manifest. The Pi was idle at preflight and
was running `studio-20261121-xrsm-66-saved-beats`. The earlier cancelled attempt
had no recorded upload, prediction ID or published generation. After owner
approval, the observer called the normal Studio `stems-retry` API once, which
queued a new job on the installed web service.

The service uses the pinned Replicate `cjwbw/demucs` six-source model,
`htdemucs_6s`, at one shift and 0.25 overlap. The Pi prepares the upload, then
Replicate handles inference. The Pi retains six returned WAVs, checks
alignment and clipping, combines piano with Other, restores the shared gain,
and assembles the 48 kHz playback files and portable PCM. Studio's displayed
spending target is an estimate. The installed request uses the normal
15-minute prediction deadline. [Replicate model](https://replicate.com/cjwbw/demucs)

The observer sampled the durable job and recording-drive file completions about
every 0.2 seconds. Worker phase times use the durable status timestamps.
Replicate reports inference `predict_time` separately from its prediction
lifecycle, including the queue. Checks after publication are outside the
request-to-ready time. [Replicate HTTP API](https://replicate.com/docs/reference/http/#predictions.get)

## Live split log

| Time in London | Stage | Duration |
| --- | --- | ---: |
| 13:12:06.718 | Studio API request | About 0.08 s to the queued response |
| 13:12:06.823 | Decode the exact reference to attenuated 44.1 kHz float WAV | 3.13 s |
| 13:12:09.956 | Upload the 92,725,340-byte WAV to Replicate | 17.83 s |
| 13:12:27.784 | Submit the prediction and retain its ID | 0.27 s |
| 13:12:28.058 | Wait for the prediction and poll for the terminal result | 90.73 s |
| 13:13:58.790 | Download and retain six cloud WAVs in order | 111.42 s |
| 13:15:50.213 | Decode the seven retained files and check frame lengths | 6.76 s |
| 13:15:56.972 | Check reconstruction and combine piano with Other | 61.85 s |
| 13:16:58.818 | Resample, prepare the float playback WAVs and scan peak levels | 96.51 s |
| 13:18:35.324 | Pack 33 portable PCM chunks | 211.70 s |
| 13:22:07.026 | Finish and sync generated assets | 1.65 s |
| 13:22:08.678 | Publish the new generation on the saved song | 3.16 s |
| 13:22:11.841 | Studio reports five aligned stem groups ready | **605.12 s from request** |

Replicate recorded creation at 13:12:27.982, start at 13:13:27.916, and
completion at 13:13:56.784. That is about 59.93 s before start and 28.87 s
of inference, 88.80 s in total. The Studio worker began downloading about
2.01 s after provider completion. Studio estimates approximately US$0.0065
from the public T4 rate of US$0.000225 per second. The provider invoice was
not checked. [Replicate hardware pricing](https://replicate.com/pricing)

Each returned WAV was 92,725,306 bytes. The six totalled 556,351,836 bytes.
File times below are from the start of each transfer to its final data-write
timestamp. The download phase also includes flush, sync, rename and progress
updates, which were not timed separately.

| Source | Final data write, London | Transfer to final write |
| --- | --- | ---: |
| Vocals | 13:14:14.358 | 15.57 s |
| Guitar | 13:14:32.309 | 15.42 s |
| Bass | 13:14:50.921 | 15.62 s |
| Drums | 13:15:09.489 | 15.57 s |
| Piano | 13:15:27.608 | 15.38 s |
| Other | 13:15:47.304 | 16.69 s |

Local assembly and publication accounted for 381.63 s, approximately 63% of
the full run. PCM packing alone took around 35% of the request-to-ready time.
Faster inference would affect only 28.87 s of this run. The wait before
inference started was separately measurable and may vary by prediction.

## Publication checks

The Studio HTTPS API confirmed ready and returned 12,615,680 frames at 48 kHz.
The master and five stem groups share that frame count. Direct checksums matched
the manifest for all six WAVs and 33 PCM chunks (908,329,512 bytes total). A
`stems` checkpoint appears in the saved song's history. The saved chart hash,
timing map hash and alignment hash matched preflight. The map contains all 576
beat anchors. The reconstruction check returned approximately 0.99349 at zero
lag. Listening and musical isolation were outside this performance check.

All 24 tests in `tests/test_reference_stems.py` passed under Ubuntu WSL. A
Windows-only run hit `OSError: [Errno 9]` in the existing file-sync step after
assembly. The upload-preservation test and seven destination and mix checks
passed on Windows. The normal production runtime for this split is Linux.

## Isolated packing benchmark

On the same Raspberry Pi 4 (64-bit, FFmpeg 7.1.5), a 60-second synthetic
six-source fixture took approximately 65.5 seconds through the installed
assembly stages. The fixture used temporary storage. The individual phase times
and the standalone pack comparison came from single runs.

| Synthetic assembly phase | Seconds |
| --- | ---: |
| Read and decode retained files | 3.0 |
| Check alignment and combine piano with Other | 12.4 |
| Prepare float playback files and scan levels | 12.4 |
| Build offline PCM | 37.7 |
| Sync manifest and output | <0.1 |

In a second 60-second synthetic fixture, the Python packing loop took 36.39 s
and the FFmpeg prototype took 2.50 s, a 14.6× speedup for packing alone. The
34,560,000 signed 16-bit output samples matched byte for byte across all eight
chunks. The same synthetic comparison on the Windows development host took
5.62 s and 2.33 s, respectively, and returned the same sample match. The Pi's
standalone comparison overlapped the start of the live job and is indicative.

## Candidate checks against the published song

The FFmpeg prototype read the six already published 48 kHz WAVs, streamed
and hashed all 33 portable chunks in 10.02 s. All 151,388,160 signed 16-bit
samples matched the published chunks byte for byte. The live Python packing
stage took 211.70 s with chunk writes and progress reporting. The prototype
timing includes stream reads and checksums, with its inputs recently read for
verification. A production benchmark must include writing and syncing the
replacement chunks and exercising the idle-audio pause. The prototype issued
no additional prediction.

A temporary 24-bit FLAC of the same attenuated input was 48,559,399 bytes,
about 47.6% smaller than the uploaded WAV. Both had 11,590,656 stereo frames at
44.1 kHz and identical decoded samples at 24-bit precision. FLAC encoding took
2.33–2.41 s over and above WAV preparation. The difference from the float WAV
peaked at about −138.5 dBFS. A simple estimate using this upload's effective
throughput gives about 6 s of net savings. The FLAC was measured on the Pi,
with no second upload or separation.

## Optimisation candidates

1. **Move portable PCM packing into FFmpeg on the Pi.** Stream the six stereo
   inputs in the existing channel order, use the existing common gain and split
   at the same frame boundaries. Keep the existing alignment gate, checksums,
   progress checkpoints and atomic generation commit. A production version
   should preserve the idle-audio pause, enforce exact byte counts per chunk,
   and test rounding ties, high gain, channel impulses, interrupted conversion
   and the last partial chunk. The prototype leaves the model and the float
   playback WAVs alone. This uses the FFmpeg already installed for playback.
   After packing, profile peak scanning and the extra 48 kHz raw-file pass.
   The live run spent 96.5 s producing the float WAVs, reopening them to
   produce raw float, hashing the WAVs and scanning their levels. A follow-up
   should time those operations separately before combining them.
2. **Consider 24-bit FLAC for large sub-limit uploads.** The production upload
   currently uses WAV up to 99 MB and already supports FLAC above that point.
   Evaluate FLAC based on encode time versus time saved on the upstream link.
   Preserve the 44.1 kHz stereo frames and common gain. The existing local float
   copy remains the reference for validation. [Replicate input files](https://replicate.com/docs/topics/predictions/input-files)
3. **If transfer remains significant, test two concurrent downloads.** Each of
   the six lossless output files currently downloads in sequence. Measure any
   wall-clock win before raising concurrency. Preserve completed files across
   recovery, partial-file validation, expiry handling, timeouts and the single
   paid prediction. Replicate's API deletes prediction outputs on its retention
   schedule, so the recording drive still needs its copy. [Replicate data retention](https://replicate.com/docs/topics/predictions/data-retention)
4. **Cloud option for playback preparation.** A custom Replicate Cog model
   could run the same separation and then verify frames, merge piano into Other,
   and package playback assets in the same job. The current public version
   returns individual stem files and exposes no Studio pack output. Compare a
   custom endpoint's lifecycle, egress bytes, content equivalence and billing
   using a fixture before moving preparation off the Pi. The Pi would still need
   to validate the delivered bundle and attach it to the saved song atomically.
   [Pinned model API](https://replicate.com/cjwbw/demucs/versions/25a173108cff36ef9f80f854c162d01df9e6528be175794b81158fa03836d953/api) · [Custom model guide](https://replicate.com/docs/guides/build/push-a-model)

The baseline ran on the installed Pi release and the tuning candidates remain
benchmarks. A different model, four-source output or lossy output would require
a separate playback and musical quality evaluation.

The local `artifacts/xrsm-67/` directory contains the stage trace, provider
timing, synthetic runs and publication verification. The stage observer logged
the ready state before its optional provider read failed outside the service's
credential environment. A separate read with the installed API client supplied
the provider timestamps, and an independent Pi run checked the published files.
