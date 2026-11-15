# Pi audio verification

The fallback measures the recording on the Pi when the hosted Agents API cannot
run it. It needs no API key or PC. It is being validated against **Sympathy for
the Devil**, using the official digital *Beggars Banquet* recording in the 50th
Anniversary Edition. This is the accepted digital mastering, not a claim about
the speed of a 1968 pressing.

## Scope

The current resolved-reference profile is for Sympathy only. It reuses the
already sourced lyric text and Alfred chart in the saved song; it does not
invent lyrics or resolve arbitrary new songs without research. The original
album is the default. A requested live version or another recording is rejected
by this profile instead of silently being substituted.

The Pi retrieves the public reference itself and checks title, artist, album,
official channel, video identity, live status, file size and decoded duration.
No user audio upload, browser cookies or authentication workaround is involved.

## Analysis and checks

1. HTDemucs separates vocals, bass, drums and other accompaniment in 30-second
   cores, with four seconds of context on each side. Every completed core has a
   checked file fingerprint. Assembly preserves every original audio frame.
   Boundary effects from chunked separation are not independently calibrated.
2. Drum onsets and three harmonic views fit the existing chart to the recording.
   Root-changing chords are compared between the bass and accompaniment stems.
   Same-root ornaments and voicings remain estimates.
3. Medium English Whisper transcribes vocals without the supplied lyrics.
   It then aligns the supplied text against vocals and full mix. Small English
   Whisper provides a third alignment view.
4. Lyric onset agreement requires all three valid onsets within 0.35 seconds,
   a transcribed first word within 0.5 seconds, sufficient text agreement and
   valid first-word duration/probability. These are heuristic thresholds, not
   calibrated confidence percentages. Correlated errors remain possible.
5. The draft clears stale bar/beat coordinates so they cannot override corrected
   timestamps in playback. Large disagreements and out-of-section results do
   not become timed cues. All original lyric rows and chord events are retained.
6. Independent import checks verify audio fingerprints, complete item coverage,
   ordering, bounds and playback coordinates before a separate draft is offered.

The published score's D.S./To Coda reading has a seven-bar final chorus. That
documented chart correction is guarded by its source and section layout; it is
not presented as an audio measurement. A fade length inferred from tempo is
labelled estimated, including uncertainty over its last partial bar.

The workflow never claims every timing is verified. Lyric word endings, first
downbeat, exact chord voicings and the final partial fade bar are outside the
current agreement checks.

## Runtime and recovery

The web/recording Python environment is unchanged. CPU libraries live in a
separate `/opt/xr18-studio/song-audio-venv`. The Pi starts the worker at low
priority, with three inference threads. It waits for an idle recorder and pauses
its process group during recording/rendering. It does not alter mixer routing,
levels, audio hardware or the native engine.
Each analysis stage runs in a separate process, releasing its native-library
memory before the next stage loads its models.

Jobs live under `/var/lib/xr18-studio/song-local-jobs`. Stage outputs and alignment
passages are cached. Audio and dependency fingerprints invalidate stale caches.
A repeat of the same sourced chart can reuse a completed job's measurements after
checking the public reference again. A checked draft retains a link to its original
chart input, so measured timestamps are not fed back as supposed independent score
evidence on the next run.
A web-service or Pi restart resumes the existing pending job from completed
stages and separation chunks. Only an interrupted, unfinished chunk is repeated.
Starting the same job ID twice is idempotent. Analysis stops with a recoverable
message if available system memory falls below 256 MiB.

The UI offers **Analyse on Pi · no API credit** only for a resolved profile and
existing sourced lyrics. A closed browser does not stop the worker. Results
include `reference-manifest.json`, `music-report.json`, `lyric-report.json`,
`quality-report.json`, `song-map.json` and `draft.json`. API secrets are never
passed to the worker or stored with the job.
The matching job can also be discovered from another browser, without carrying
over the first browser's local storage or unlocking the API key.

## Validation status

Implementation tests pass; the first full three-core Pi run is in progress.
Do not describe the release as end-to-end verified until that run, the installed
UI flow and a repeat using validated caches have completed.
