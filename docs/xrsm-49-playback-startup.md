# Playback startup and routing performance

[XRSM-49](https://kelvinkroll.atlassian.net/browse/XRSM-49) investigates the
delay between **Play song** and the start of transport. A count-in is musical
time and is excluded from the startup measurements. The installed Pi's first
Hypersonic Missiles reference preparation took 7.0 seconds in one API check.
Lonely Boy took 39.1 seconds when preparation had to build retained playback
derivatives. Existing derivatives still incurred full stem verification on
the first play in a new process, including files used only by offline packs.

At the stems' native 48 kHz, the updated engine reads the six existing stereo
WAVs together against one frame position. Count-in silence is supplied by the
reader, including on a section jump or seek across the padding boundary. It
does not require another copy of the recording. The server checks the WAVs
needed for live playback and remembers their checksums against filesystem
identity, size and change time. Changed files are verified again. Older
generations need a one-time verification. New generations record this evidence
when assembled. Offline chunks keep their full validation when used for
downloads or backup. The older engine and other stem sample rates can still use
the previously supported playback files.

Practice starts on the first decoded chunk when at least two seconds remain in
it and prepares the next chunk in the background. Starts close to a boundary
still prepare both. The pack format and single audio worklet are shared across
all six sources. XR18 routing snapshots now query in batches of 32. Routing
still verifies the console identity, obtains the full snapshot, and saves
recovery data before any write. It writes changed controls first and verifies
the complete target, including retry and rollback behaviour on failure. A
fresh snapshot that already matches needs no writes.

## Measurements on the Pi and Samsung tablet

The installed and candidate Pi runs used the real retained reference and a
separate simulated engine. Values are elapsed time to the first advancing
engine frame, with XR18 writes and USB output excluded. The timeline used a
representative bounded excerpt. XR18 routing reads were measured separately
against the physical mixer with no writes.

| Playback path | Installed | Candidate |
| --- | ---: | ---: |
| Songs Reference, first verification in the comparison | 19.11 s | 4.89 s |
| Songs Reference, repeat starts | 946–1,003 ms | 249–270 ms |
| Songs Band | 154–157 ms | 151–157 ms |
| Live Showtime Reference, warm | 958 ms | 264 ms |
| Live Showtime Band | 174 ms | 163 ms |
| Mixer timeline excerpt | 1,102 ms | 315 ms |
| Library multitrack, 13 inputs | 260 ms | 257 ms |
| Library multitrack resume | 20 ms | 19 ms |
| Main LR audition | 79 ms | 55 ms |
| Physical XR18 full routing snapshot | 903 ms | 187 ms |
| Offline Practice starts and section jumps, Samsung SM-X526B | 479–548 ms | 245–299 ms |

The Practice samples measure from the tap to the first advancing worklet
report on the already downloaded Hypersonic Missiles pack. The candidate
bundle was supplied only to the test WebView. A separate run crossed the first
eight-second chunk boundary without buffering. Library rendered stereo requires
a preview matching the current mix. No eligible saved preview was found for
that comparison. Voice synthesis for uncached spoken labels and acoustic
startup latency were outside the timed samples.

The native build, production TypeScript build, 155 focused Python/native
regressions, four worklet tests and the Chromium Songs, Practice and Showtime
regressions passed. The
reference comparison kept 368,896 padding frames and the same saved song
library. Coverage includes old/new engine paths, stem switching, exact seeks,
count-in padding, corrupt assets, routing retries and rollback. The Pi's
installed release was `studio-20261119-stem-icons` during the comparison. The
verified `studio-20261119-playback-startup` candidate was staged with that
installed release available for rollback.
