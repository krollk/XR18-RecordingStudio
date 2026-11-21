# Pi deployment and live MP3 stem qualification

21 November 2026 · [XRSM-69](https://kelvinkroll.atlassian.net/browse/XRSM-69) · [Packing implementation and benchmark](xrsm-68-ffmpeg-stem-packing.md)

## Deployment

The Pi activated `studio-20261121-xrsm-69-stem-packing` from the existing
`studio-20261121-xrsm-66-saved-beats` release. The overlay applied the three
reviewed Python changes from [5b01bce](https://github.com/krollk/XR18-RecordingStudio/commit/5b01bce5d570f4aab2dc125fcfbfa10b0f094f00)
to the installed source. It retained the Pi's newer Song Repair routes.
The other 122 release files, including the engine binary, matched their
prior SHA-256 hashes. All 25 served UI files matched the installed manifest.

| Managed operation | Completed in London | Time |
| --- | --- | ---: |
| Stage and verify release | 13:45:05 | |
| Activate and check recorder | 13:45:23 | 15.76 s |
| Roll back to the saved-beats release | 13:45:38 | 15.41 s |
| Reactivate and check recorder | 13:45:56 | 17.34 s |

The recorder came up idle, with the native engine online after each switch.
The before/after comparison covered 149 protected metadata paths and the
published Pulp generation's manifest and 39 asset sizes and timestamps.
The installed Songs API still reported Pulp's original WAV generation ready.

## Live qualification setup

The installed release handled the MP3 request on a private loopback Studio
instance backed by an isolated directory on the same recording drive. It
used the exact retained source bytes of Pulp's **Do You Remember the First
Time?**, along with a private copy of the chart and timing. This tested the
same recording used in the [earlier WAV split](xrsm-67-stem-performance.md)
while leaving the published Pulp song and its WAV assets in place. The
qualification used the normal Studio split endpoint with explicit MP3 output
at 320 kbps and the enrolled live Replicate connection. Float WAV remains
the default in the installed release. The upload is the same attenuated
44.1 kHz float WAV for either output choice.

## End-to-end split log

| Start in London | Stage | Duration |
| --- | --- | ---: |
| 13:48:32.485 | Studio API request | 0.10 s to queued response |
| 13:48:32.584 | Decode and attenuate the retained reference | 2.62 s |
| 13:48:35.200 | Upload 92,725,340 bytes to Replicate | 19.30 s |
| 13:48:54.502 | Submit the one MP3 prediction | 0.73 s |
| 13:48:55.234 | Wait for the terminal provider result | 200.64 s |
| 13:52:15.875 | Download and retain the six MP3s | 16.78 s |
| 13:52:32.652 | Decode retained files and check lengths | 27.05 s |
| 13:52:59.705 | Check reconstruction and combine piano into Other | 86.32 s |
| 13:54:26.025 | Prepare studio playback WAVs and peak-scan output | 92.83 s |
| 13:55:58.854 | Pack, hash, write and sync 33 portable PCM chunks | 51.35 s |
| 13:56:50.202 | Publish the isolated generation | 0.26 s |
| 13:56:50.457 | Studio reports five aligned groups ready | **497.97 s from request** |

Replicate recorded creation at 13:48:55.155, start at 13:48:55.238 and
completion at 13:52:15.244. It reported 200.01 s of compute and 200.09 s total
prediction time. Studio estimated **US$0.0450** in compute at the configured
T4 rate. The invoice was not checked. [Replicate timing fields](https://replicate.com/docs/reference/http/#predictions.get) · [T4 rate](https://replicate.com/pricing)

| MP3 retained | Time in London | Bytes |
| --- | --- | ---: |
| Vocals | 13:52:18.827 | 10,514,808 |
| Guitar | 13:52:21.611 | 10,514,808 |
| Bass | 13:52:24.257 | 10,514,808 |
| Drums | 13:52:27.249 | 10,514,808 |
| Piano | 13:52:30.293 | 10,514,808 |
| Other | 13:52:32.642 | 10,514,808 |

The six MP3s totalled 63,088,848 bytes. The earlier WAV outputs totalled
556,351,836 bytes and took 111.42 s to retain. MP3 reduced the transferred
bytes by **88.7%** and retention time by **94.65 s**. Replicate itself used
200.01 s of compute with MP3 versus 28.87 s with WAV in the earlier run.
The API reports combined prediction compute. Its log reached a 100% batch
progress marker at `00:09` and did not identify a timed encoding stage.
These single runs cannot isolate encoding time or predict repeat performance.

Each MP3 decoded to 11,592,576 frames at 44.1 kHz, compared with 11,590,656
input frames. FFprobe found no skip metadata in the first vocals packet.
The installed tagless path removed the 1,105-sample LAME priming delay and
discarded 815 padding frames from the end of each stem before validation.

The earlier WAV run finished in 605.12 s. The MP3 run reached local assembly
about 16.67 s later, then finished the full split about 107.15 s sooner.
The installed FFmpeg packer was one of the changes between the two runs.
The total difference therefore measures both release and format together.

## Playback and preservation checks

All 39 MP3-derived assets matched their manifest hashes. The six playback
WAVs each contain **12,615,680 frames at 48 kHz**. The master WAV matched
the published Pulp master byte for byte. The stem sum's zero-lag correlation
against the reference was approximately **0.99358**. The verifier compared
1,188 portable PCM samples with their source WAV positions, sampling both
sides of chunk boundaries across all 33 chunks. The maximum difference was
zero PCM counts.

The isolated import normalized some chart fields. The playback verification
used the original saved chart and byte-identical map and alignment sidecars
with the new stem binding. It reused the same completed MP3 prediction.
All 576 saved beat anchors were present.

The installed native engine played the verified outputs in an isolated
simulation with physical mixer routing disabled. Switching through all five
groups, the master, and back to vocals kept the same playback run and epoch.
The cursor advanced at every switch and the engine metered signal from every
selection. Pause held frame 2,333,978. Three paused seeks landed exactly at
frames 1,761,785, 5,582,825 and 9,007,662. Resume advanced from the final seek.
The verifier completed at 14:03:13 London time. These checks establish
transport and sample alignment in simulation. Audible isolation and the
physical XR18 output were outside the qualification.

The final preservation check matched all 39 published WAV-generation assets
against their original manifest, verified the production Pulp chart and timing,
and confirmed that Studio still reported the original generation ready. The
production recorder ended idle. The private MP3 playback workspace was removed
after verification. Raw deployment, split, and playback logs are kept under
`artifacts/xrsm-69/` outside Git.

The [same-release WAV follow-up](xrsm-70-wav-mp3-comparison.md) compares the
two output formats with FFmpeg packing in both runs.
