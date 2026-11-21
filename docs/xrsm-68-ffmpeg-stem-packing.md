# Faster portable stem packing

21 November 2026 · [XRSM-68](https://kelvinkroll.atlassian.net/browse/XRSM-68) · [Original split profile](xrsm-67-stem-performance.md)

## Implementation

FFmpeg now interleaves the six stereo playback WAVs in the existing order,
applies the common PCM gain, and writes eight-second signed 16-bit chunks. One
PCM packet per chunk keeps the boundaries exact, including the unpadded final
chunk. Studio checks every chunk's byte count and hash, syncs each file, then
moves it into the staged generation and syncs the directory. The existing
checkpoints pause FFmpeg while the recorder is busy and stop on cancellation.
A complete generation still publishes through the existing attachment and
version checkpoint. The WAV, PCM and offline player contracts are unchanged.

## Full packing benchmark

The benchmark ran on Raspberry Pi 4 with FFmpeg 7.1.5 and the recording
drive used by Studio. Both runs used the already-published 48 kHz sources for
Pulp's **Do You Remember the First Time?**. The comparison included chunk
generation, SHA-256, writes, file sync and directory sync. The old loop used
raw float data decoded beforehand from the same WAVs, as it does in Studio.
That preparation took 30.67 s and is excluded from the packing comparison.
Each implementation ran once, with FFmpeg first and uncontrolled filesystem
caches. Studio stayed idle at the benchmark checkpoints. The benchmark files
were temporary and the existing generation served as the checksum oracle.

| Packing path | Seconds | Chunks | Bytes | Published hashes |
| --- | ---: | ---: | ---: | --- |
| Existing Python loop | 174.00 | 33 | 302,776,320 | All matched |
| FFmpeg with writes and sync | 29.07 | 33 | 302,776,320 | All matched |

The packing step was about **6.0× faster**, saving **144.93 s** in this
comparison. This isolates packing from provider processing, downloading and
the other assembly steps. The original live packing step took 211.70 s under
different conditions. No new prediction was submitted.

## WAV and MP3 from Replicate

The pinned Demucs API schema, read directly through Replicate, advertises WAV,
MP3 and FLAC. Studio keeps float WAV as the default. A caller can opt into MP3
for a new split by including `"output_format": "mp3"` in the existing
`POST /api/openai/stems-start` or `stems-retry` request. Studio records the
output format with the job so resumed downloads use the same prediction and
format. Older jobs default to WAV. A saved generation can continue to be used
without sending another prediction. [Pinned Replicate model API](https://replicate.com/cjwbw/demucs/versions/25a173108cff36ef9f80f854c162d01df9e6528be175794b81158fa03836d953/api)

Both provider formats produce the same playable asset types. The recorder
continues to deliver 48 kHz playback WAVs and synchronized portable PCM, so
live and practice players can use either source format without switching MP3
decoders at playback time. MP3 involves lossy encoding. For tagged MP3s,
FFmpeg applies the encoder's timing metadata. For tagless LAME output,
Studio checks that all six stems have equal, plausible MPEG frame counts,
removes 1,105 leading samples at 44.1 kHz, and discards padding beyond the
retained reference length. The existing clipping, frame count and zero-lag
reconstruction gates must still pass. [Demucs MP3 encoder implementation](https://github.com/chenxwh/demucs/blob/main/demucs/audio.py#L184-L200)

The published Replicate example from version `abf8fe28` had four 44.1 kHz
stereo tagless MP3 stems. Their decoded length exceeded the tagged input by
1,704 samples. Sampled left-channel reconstruction using the four outputs
gave a best alignment at 1,105 samples and correlation about 0.9992 after trimming.
The current six-source path was tested with generated tagged and tagless MP3
fixtures. A fresh six-source MP3 prediction on the pinned version and musical
isolation of lossy stems are outside this validation. [Replicate example](https://replicate.com/cjwbw/demucs/examples)

At 320 kbps per stem, six MP3s for this 262.841-second recording would total
approximately 63 MB, around 89% smaller than the 556 MB of cloud WAVs in the
original split. At that run's effective delivery rate this suggests roughly
13 s of transfer versus 111 s. Provider encoding, MP3 decoding and connection
overheads can change the end-to-end savings. The provider's FLAC option is
worth a separate measurement for lossless transport, including its actual bit
depth and compression. [Replicate API bitrate and output settings](https://replicate.com/cjwbw/demucs/api/schema)

## Verification and deployment

All 46 focused tests passed under Ubuntu WSL, covering the packing boundaries,
stereo order, cleanup on cancellation, WAV and MP3 assembly, recovery, API
format selection and native playback. Four packing and MP3 tests passed on
Windows. The additional integrated WAV playback test reached playback and
could not start `ffprobe`, which was absent from the Windows test PATH.

The new packing function ran on the Pi against the existing published assets
in a temporary benchmark. The Studio HTTPS API still reported the original
Pulp generation ready with 12,615,680 frames. The follow-up records the
[managed Pi deployment and live six-source MP3 qualification](xrsm-69-pi-mp3-qualification.md).
