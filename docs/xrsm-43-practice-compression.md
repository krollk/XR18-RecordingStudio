# Compressed offline stem practice

[XRSM-43](https://kelvinkroll.atlassian.net/browse/XRSM-43) follows up [XRSM-42](https://kelvinkroll.atlassian.net/browse/XRSM-42).

## Playback and compatibility

Compatible browsers request version 3 practice packs. Each eight-second chunk
contains six 112 kb/s target-rate stereo Ogg Opus streams. The encoder includes
up to 120 ms of adjacent audio on either side of a chunk. The pack records the
exact frame count and trim position for every chunk. Studio checks Opus pre-skip
and the final frame position. The browser decodes at 48 kHz, checks the frame
count of each stream, discards the extra audio, and interleaves the six sources
for the existing AudioWorklet. The worklet keeps one cursor and gain ramps for
every source, with the current and following chunk in memory. [Ogg Opus framing](https://www.rfc-editor.org/rfc/rfc7845.html)

The first connected refresh prepares the smaller assets locally while Studio is
idle. The compressed files are derived caches excluded from backups. There is
no new cloud separation or change to the saved stem generation. Existing clients
can still request version 2 PCM packs. Downloaded version 1 and 2 packs remain
playable. The version 3 download verifies each asset by length and SHA-256 and
probes the device decoder before replacing the previous pack in one transaction.
It also leaves a master-only offline copy readable by the previous release.

## Samsung tablet qualification

On the Samsung SM-X526B, the retained *Hypersonic Missiles* practice pack went
from **278,639,613 to 25,163,353 bytes**, a **91.0%** reduction. The master-only
compatibility record references 4,478,973 bytes already in the pack. Those are
asset sizes from IndexedDB records. Physical browser storage was not measured.
The first compact asset was requested about 53 seconds after the test started,
including the connected refresh wait and first local encode.

All 180 stereo streams across 30 chunks decoded at their expected frame counts
on the tablet. Both formats use the same 11,423,360-frame reference timeline.
An interrupted tablet download kept the full previous pack usable. Automatic
retry installed the compact pack. After a forced offline reload, playback
switched from Master to guitar-only on the same worklet and cursor epoch, passed
the first chunk boundary without buffering, held its frame when paused, and
resumed after a section jump. Independent FFmpeg tests checked exact lengths
across chunk boundaries and verified channel identity and sample alignment with
synthetic signals. The production build, 21 focused Python/native tests, three
worklet tests, and the Chromium playback regression passed.

Opus is lossy. Native Pi playback still uses the retained float WAV generation.
This qualification measured timing and signal output. Listening review and
physical Android phone and iPad Safari checks are outstanding.

## Deployment

The Pi is running `studio-20261118-practice-opus`. Rollback to
`studio-20261118-reference-stems-r2` and reinstallation passed with matching
runtime hashes, including the same native engine. The song library, saved chord
and lyric work, all 516 beat anchors, stem association, and master alignment
matched through the exercise. The saved alignment for the test song is −0.356 s
at 131 BPM.
