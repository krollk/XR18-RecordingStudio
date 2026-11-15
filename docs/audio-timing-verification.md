# Automatic reference-audio verification

Current implementation work: see [Pi CPU fallback](pi-audio-verification.md) for
the autonomous Pi workflow and its validation status. The measurements below
describe the earlier PC prototype, not the Pi's current performance.

A working local prototype is in `scripts/verify_song_audio.py`. It retrieves an official album reference, measures vocal onsets without receiving the saved lyric timestamps, and writes a comparison report. It does not edit the song library or run inside the Pi's recorder process. This is a tested PC worker, not yet a button in the Studio UI.

## Caroline trial — 2026-11-11

The reference was [Universal Music's Caroline upload on the official Status Quo channel](https://www.youtube.com/watch?v=69YERtGeX6A). Its metadata identifies the track, artist, **Hello**, a 2005 release date, and the 1973 recording copyright. The band's [album discography](https://www.statusquo.co.uk/73-77) establishes Hello as the original 1973 album. This supports selecting the original album performance in a later reissue; it does **not** prove identical mastering to a particular original vinyl pressing.

The audio was retrieved automatically without the earlier supplied MP3, a login, browser cookies, an API key or an audio upload. The test used the online-sourced lyrics already present in the autonomous Caroline draft. Existing lyric times were withheld from transcription, passage detection and alignment.

The final comparison covered all **33 lyric rows**. **22 onsets** passed the conservative agreement rules; **11** remained flagged for review. Among the 22 corroborated estimates, the saved cues were approximately **1.3 seconds early at the median**. This is evidence of a timing discrepancy, not a guarantee of exact syllable boundaries or a reason to shift every cue by one constant amount. The local models can make correlated errors and their probability scores are not calibrated confidence levels.

The decoded reference is approximately 259.41 seconds. An independent ffmpeg silence check (`silencedetect=noise=-45dB:d=0.2`) found approximately 2.53 seconds of trailing silence beginning around 256.89 seconds. Catalogue duration alone therefore would have rejected or mischaracterised a plausible album reference. Tail silence does not explain the earlier lyric cues.

The last complete analysis took approximately **30 seconds** on this PC's RTX 3080, with dependencies, model downloads and separated vocals already cached. That is one measured run, not a general benchmark. Verification used **zero paid API calls**. The Pi has not been benchmarked for this workload.

The final JSON is `artifacts/song-audio-verification-20261111/full-run-report.json`; the readable line-by-line report is `artifacts/song-audio-verification-20261111/report.md`. The Pi's saved draft and original songs were not changed. Section boundaries, exact downbeats, the bar grid and lyric endings remain unverified by this prototype.

## What the worker does

1. Receives the recording URL, album and official channel ID from song research. It checks title, artist, album, channel, live status and a bounded duration tolerance before downloading. These checks establish metadata consistency, not an audio fingerprint match to a physical release.
2. Retrieves a bounded audio-only reference with [yt-dlp](https://github.com/yt-dlp/yt-dlp), records its SHA-256 and source metadata, and separates vocals locally with [Demucs](https://github.com/adefossez/demucs).
3. Transcribes the vocals without a lyric prompt. It matches the transcription to the sourced text in order and discovers vocal passages around instrumental gaps. Words stretched across more than five seconds are excluded as unreliable passage anchors.
4. Uses [stable-ts](https://github.com/jianfch/stable-ts) to align plain lyric text inside those audio-derived passages: Whisper medium.en on vocals, medium.en on the full mix, and small.en on vocals. Spoken ` 'n' ` is normalised to `and` for analysis; the saved lyric text is unchanged.
5. Compares each onset with the original cue only after inference. Corroboration requires three valid ordered onsets within 0.35 seconds, a matching transcribed first word within 0.5 seconds, at least 60% transcription text agreement, and a first-word model probability of at least 0.15. These are conservative experimental gates, not validated error bounds. Missing words, zero-duration words and disagreements stay flagged.
6. Caches inference by audio hash, lyric text hash, workflow, model/package versions and device. Changing cue times alone does not rerun inference. Reports contain line numbers and measurements; the song library is never overwritten.

Initial full-song forced alignment failed badly on instrumental passages. The prototype deliberately retains those failed experiment outputs separately. Passage detection improved the result, and the gate tests cover the long-word failure observed in the live run. Fifteen focused tests passed for wrong recordings, invalid source URLs, missing lines, repeat ordering, independent measurements and failed alignment.

## Running it

Use an isolated Python environment on the PC, install `scripts/requirements-song-audio.txt`, and make `ffmpeg` available. The live test environment is `/home/kelvin/xr18-audio-verification/venv` in Ubuntu WSL. Model files are cached under the WSL user's home directory.

From the repository root in WSL, with that environment active:

```bash
python scripts/verify_song_audio.py \
  artifacts/song-research-20261110/caroline-autonomous-song.json \
  --url 'https://www.youtube.com/watch?v=69YERtGeX6A' \
  --album Hello \
  --channel-id UC2oCil_CLZt9xh3FE73H8rg \
  --output artifacts/song-audio-verification-20261111/repeatable
```

For a different song, the research step must resolve the original album reference first, unless an optional version was requested. This prototype does not autonomously resolve arbitrary album identities or official channels from title and artist alone. It currently handles English lyrics and references up to 15 minutes. It is not an official YouTube Music API integration: availability can change, and a failed retrieval must leave the song unverified. The test succeeded with yt-dlp's default public extraction; no authentication workaround was used.

For the Pi application, the practical next integration is a queued verification job on this PC, with a compact report returned to the Pi and cached per recording. The Pi can keep recording while the worker does the heavier analysis. A PC-offline job should stay pending. A separate musical beat/downbeat analysis is still needed before treating arrangement and click timings as verified.
