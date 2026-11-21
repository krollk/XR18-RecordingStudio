# Live WAV and MP3 stem comparison on the same Pi release

21 November 2026 · [XRSM-70](https://kelvinkroll.atlassian.net/browse/XRSM-70) · [MP3 deployment and qualification](xrsm-69-pi-mp3-qualification.md)

## Test conditions

Both trials used the same retained copy of Pulp's **Do You Remember the First
Time?**, the same installed `studio-20261121-xrsm-69-stem-packing` release and
the same Replicate `cjwbw/demucs` model version and `htdemucs_6s` settings.
Each upload was a 92,725,340-byte attenuated float WAV prepared from those
same source bytes. The trials used
separate loopback Studio instances on the Pi and the same physical recording
drive for playback assets. FFmpeg packed the portable PCM in both trials.
The MP3 job explicitly requested 320 kbps. The WAV job used the API's normal
default and the transmitted settings showed float WAV. Both trials used the
published Pulp master and saved timing as the playback reference. Neither
test attached the new generation to the production song.

Times are from one live prediction per format. The provider queue, instance
conditions, download speed and Pi filesystem cache were uncontrolled. The
model used its normal random shift. The measured durations compare these two
runs and the alignment checks compare timing, without measuring audible
separation quality. [Pinned Replicate API](https://replicate.com/cjwbw/demucs/versions/25a173108cff36ef9f80f854c162d01df9e6528be175794b81158fa03836d953/api)

## WAV phase log

| Start in London | Stage | Duration |
| --- | --- | ---: |
| 14:08:47.132 | Studio API request | 0.075 s to queued response |
| 14:08:47.222 | Decode and attenuate the retained reference | 2.41 s |
| 14:08:49.635 | Upload the exact prepared recording | 16.10 s |
| 14:09:05.734 | Submit the one float WAV prediction | 0.21 s |
| 14:09:05.948 | Wait for the terminal provider result | 215.41 s |
| 14:12:41.361 | Download and retain six float WAVs | 114.07 s |
| 14:14:35.429 | Decode retained files and check the frame counts | 30.07 s |
| 14:15:05.499 | Check reconstruction and combine piano into Other | 105.56 s |
| 14:16:51.058 | Prepare studio playback WAVs and scan peak levels | 97.87 s |
| 14:18:28.926 | Pack, hash, write and sync 33 portable PCM chunks | 49.94 s |
| 14:19:18.866 | Publish the isolated generation | 0.32 s |
| 14:19:19.190 | Studio reports five aligned groups ready | **632.06 s from request** |

Replicate recorded creation at 14:09:05.869, start at 14:12:08.904, and
completion at 14:12:40.329. Its reported 214.46 s of total prediction time
comprised 183.03 s in queue and 31.43 s of compute. The worker detected
completion about 1.03 s later. The final batch progress markers showed
`00:10` for WAV and `00:09` for MP3. Replicate reports aggregate compute time,
with no separate codec timing for either run. [Replicate timing fields](https://replicate.com/docs/reference/http/#predictions.get)

| Source | Retained in London | Bytes |
| --- | --- | ---: |
| Vocals | 14:13:01.101 | 92,725,306 |
| Guitar | 14:13:20.232 | 92,725,306 |
| Bass | 14:13:38.967 | 92,725,306 |
| Drums | 14:13:58.471 | 92,725,306 |
| Piano | 14:14:16.939 | 92,725,306 |
| Other | 14:14:35.424 | 92,725,306 |

The six WAVs totalled 556,351,836 bytes. The vocals file was 32-bit
floating-point stereo at 44.1 kHz with exactly 11,590,656 source frames.
Preparing the WAVs for playback used the existing exact frame-count gate.
For comparison, the six MP3s totalled 63,088,848 bytes and took 16.78 s to
retain on the same drive, saving 97.29 s of download time in this pair.

The WAV test paused local work at idle checkpoints while the production Pi
was in use. Status sampling observed the busy interval from 14:15:37.762 to
14:16:11.992, about 34.23 s, during reconstruction checking. The durations
above and below retain the full wall time. The comparison also shows the
effect of subtracting that sampled interval and the provider queue time.

## Same-release comparison

| Metric | Float WAV | MP3 at 320 kbps |
| --- | ---: | ---: |
| Prepare and upload the reference | 18.51 s | 21.92 s |
| Replicate queue | 183.03 s | 0.08 s |
| Replicate compute | 31.43 s | 200.01 s |
| Download and retain the six files | 114.07 s | 16.78 s |
| Downloaded bytes | 556,351,836 | 63,088,848 |
| Local assembly and publication, including any idle wait | 283.76 s | 257.81 s |
| FFmpeg packing within local assembly | 49.94 s | 51.35 s |
| **Request to Ready, measured** | **632.06 s** | **497.97 s** |
| Request to Ready minus Replicate queue | 449.02 s | 497.89 s |
| Request to Ready minus queue and observed Pi busy interval | ≈414.79 s | 497.89 s |
| Studio's estimate of provider compute cost | US$0.0071 | US$0.0450 |

MP3 reached Ready 134.09 s sooner in wall time and transferred 88.7% fewer
bytes. After subtracting the two observed Replicate queues, WAV was 48.87 s
faster. Also subtracting the WAV trial's sampled Pi busy interval puts WAV
about 83.10 s ahead. Those adjusted totals remove specific waits from the
same measurements and are not additional test runs. Provider compute and
network performance can vary even on the same release. The cost estimates
use the configured T4 rate. Invoice totals were outside the check.

## Playback and preservation

All 39 WAV-derived assets matched their manifest checksums. Like the MP3 run,
every playback source had 12,615,680 frames at 48 kHz, and the master matched
the production Pulp master byte for byte. Reconstruction correlation at zero
lag was about 0.99413 for WAV and 0.99358 for MP3. The generated stems are
separate model results, so this comparison does not grade audible isolation.
For each format, 1,188 sampled offline PCM values across the 33 chunks
matched their playback WAV source values exactly.

The installed Pi engine ran in simulation for both playback checks. Switching
between all five stem groups and the master kept the same playback epoch and
advanced the shared cursor. Pause held the frame. The same three seeks hit
frames 1,761,785, 5,582,825 and 9,007,662 exactly for both formats. Resume
advanced the cursor. The WAV transport check finished at 14:19:49.236.
The test used all 576 saved beat anchors and did not route to the physical XR18.

The original Pulp generation remained selected. All 39 original assets
matched the published manifest, and the saved chart, timing map, alignment and
production song document matched preflight. Preservation checks finished at
14:20:19.721, after the Ready measurement. Production reference playback was
active at that point and was left running. The isolated WAV workspace was
removed after verification. Raw comparison evidence is under
`artifacts/xrsm-70/` outside Git.

## Android playback follow-up

On 21 November 2026, XR Personal Mix `0.2.8-dev` (version code 10) was
copied from the Samsung to an isolated Android emulator with WebView
`145.0.7632.218`. Studio assembled the same ten seconds of synthetic stereo
signals twice, once from float WAV and once from 320 kbps tagless MP3.
Both used the production FFmpeg stem assembler and Showtime pack builder.
Each pack covered 480,000 frames at 48 kHz, in two chunks starting at frames 0
and 384,000. Cloud calls and production song data were outside this test.

| Replicate output simulated | Normal Practice download, v3 Opus | Practice download with Opus support disabled, v2 PCM |
| --- | --- | --- |
| Float WAV | Pass | Pass |
| Tagless MP3 | Pass | Pass |

The Android app verified and saved each download. After a reload with
networking disabled, both formats delivered nonzero samples on all 12
channels to the worklet, which rendered a non-silent mix. Toggling vocals
updated the mix, and playback crossed the eight-second chunk boundary with no
reported buffering. Pause held the same frame, picking the first section
landed at frame zero, and resume advanced the shared cursor. The 34 Studio
tests in `tests/test_reference_stems.py` and `tests/test_showtime.py` passed.

The installed store APK `0.2.8` (version code 10) contains a different Practice
interface bundle and the same audio worklet by SHA-256. Its extracted bundle
passed the same WAV and MP3 Opus playback checks in desktop Chromium with a
test pairing and Studio requests blocked after download. That check covered
the bundled web player. The Android runtime check above used the dev APK.

Connected Showtime sends transport and mix commands to Studio. The Pi plays
the normalized WAV assets, as exercised on the retained Pulp recording in the
earlier native engine checks above. This follow-up exercised actual Android
Practice playback in the emulator with synthetic clips. The physical phone
and the XR18 audio output were outside the playback test. The app and Pi
required no deployment or code change for this check.
