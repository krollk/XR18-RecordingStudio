# XRSM-6 — Hands-free Showtime

Implemented and deployed 15 November 2026. The owner accepted the deployed lyric behaviour and fullscreen toggle on the Pi. XRSM-6 is Done.

Showtime requests browser fullscreen and falls back to the viewport when unavailable. Its dedicated stage view hides setup and editing. Current lyrics dominate the centre with nearby context, supporting chord changes, section/bar/beat indicators and song progress. Existing clock and reference-position helpers provide timing; no content or timing maps are rewritten.

Browse lyrics intentionally starts with following paused. Resume following returns to the current timed line. Untimed lyrics follow known sections without guessed line timings. Missing lyrics retain timing/chord guidance. Stale updates hold the last position with a warning. Large content loses surrounding context before the current lyric shrinks; exceptionally long content is flagged for explicit Browse access. Play/Stop and reference Pause/Resume reuse existing actions. Escape and Exit restore focus without stopping playback.

## Design references

- [OnSong performance tools](https://onsong.app/docs/features/performance/): timed teleprompter and timeline events.
- [Playback / ChartBuilder](https://helpcenter.multitracks.com/en/articles/4944485-playback-user-guide): automatic section following and highlighting.

These are product references, not an exhaustive ranking.

## Verification

- TypeScript and Vite production build passed. Existing React Router directive warnings remain.
- `node --test tests/lyric-timeline.test.mjs tests/song-clock.test.mjs tests/reference-position.test.mjs`: 30 passed. Coverage includes pickups, fractional changes, tempo/meter changes, offsets, stale clocks, count-in, completion, reference pause and seek.
- `node tests/showtime-browser.mjs`: local synthetic fixture checks at 1440×900, 1024×768, 768×1024 and 844×390. Checks progression, Browse/Resume, stale hold, Escape/focus restoration, untimed sections, oversized content and reachable controls. Set PLAYWRIGHT_MODULE to an installed Playwright module URL and CHROMIUM_PATH if using an existing Chromium binary.
- Screenshots in ignored `artifacts/xrsm-6/`; desktop and tablet screenshots inspected. This is fixture-based visual verification, not a real-song rehearsal or independent musical-accuracy check.

## Initial acceptance and release checks

At the initial handoff, real-song dense-chord testing on the rehearsal tablet, native fullscreen behaviour on target devices, touch and reduced-motion checks, and practical band readability checks were still pending. Existing uncertain musical timings remain uncertain.

At the initial handoff, the repository's static UI bundle was ready for deployment. Pi deployment, rollback and acceptance were still pending.

## Pi deployment — 15 November 2026

At the owner's request, installed `studio-20261115-showtime` through the idle-guarded appliance updater. The candidate copied the verified installed release and replaced only `studio/static/ui`; backend and audio-engine manifest hashes are unchanged. Implementation commit: `60ffd04`.

Update → rollback to `studio-20261114-timing-repair-v22` → reinstall passed. The previous release remains available. The saved song library and pending timing reviews matched before/after snapshots. Every served UI asset matched its release hash. The final service state was idle with the engine online.

An installed Chromium check opened Silence Is Talking, entered native fullscreen Showtime, verified the Exit control and exited with Escape. Playback was not started. The screenshot and deployment report are local in `artifacts/xrsm-6-deploy/`.

## Lyric display follow-up

During gaps between timed lines, Showtime keeps the lyric window visible and clears the highlight until the next onset. Before the first cue in a section, the lyric window acts as an unhighlighted preview. Sections with untimed lyrics put the timing note in the footer. The section lyrics themselves stay in the reading area without the extra browsing message.

Showtime starts in the browser window. The top-right button toggles native fullscreen on supported browsers. Escape from native fullscreen restores the window view. Escape in the window view or Exit Showtime closes the stage.

The production build, 30 lyric and clock tests, and the four-viewport browser fixture passed. The fixture covers the lyric preview, a gap before the next onset, highlighting at the onset, untimed footer placement, fullscreen and window switching, and a browser with native fullscreen disabled.

On 15 November 2026 the Pi was updated to `studio-20261115-showtime-r2` from the browser assets in [0764a9d](https://github.com/krollk/XR18-RecordingStudio/commit/0764a9db8ab5a3558a5994ae9f54bb0fdd3323ae). The guarded update, rollback to `studio-20261115-song-accessibility-r2` and reinstall passed. The served browser files matched the release hashes. The backend and engine hashes, saved song library and pending timing reviews matched the baseline. The Pi finished idle with the engine online.

Installed Chromium opened Showtime from Songs, confirmed it filled the browser window, entered native fullscreen, and returned to the window using both the toggle and Escape. Exit Showtime returned to the song workspace. This installed check covered the controls before the owner tested lyric playback.

## Owner acceptance and subsequent layout change

The owner tested the lyrics and fullscreen toggle on the Pi, confirmed both worked as expected, and requested closure of [XRSM-6](https://kelvinkroll.atlassian.net/browse/XRSM-6). Jira is Done. This records the owner's test of `studio-20261115-showtime-r2`.

The subsequent layout change shows all lyric rows for the section in their saved order. Timed and untimed rows use the same layout. A timed cue bolds its row in place and the bold clears during a gap. Text scales to fit the available space. Very long sections can scroll within the lyric area, which keeps the active row in view when following timing.

The build, 30 timing tests, and Chromium checks at four viewport sizes passed. The browser checks cover all rows in both timing modes, stable row positions at and between cues, overflow, and fullscreen.

On 15 November 2026 the Pi was updated to `studio-20261115-showtime-r3` from [884f637](https://github.com/krollk/XR18-RecordingStudio/commit/884f637694356571bc9bdaf05121391c3cce232b). The guarded update, rollback to `studio-20261115-showtime-r2` and reinstall passed. The served browser files matched their release hashes. The Pi finished idle with the engine online, and the backend, engine, saved songs and pending reviews matched the pre-update baseline.

Installed Chromium loaded the new lyric styles and passed Showtime entry, fullscreen switching and exit.

On 15 November 2026, the owner accepted the new layout after testing playback on the Pi running `studio-20261115-showtime-r3`. They confirmed that the full lyric section stayed visible and the active line turned bold in place. XRSM-6 remains Done. [Jira acceptance comment](https://kelvinkroll.atlassian.net/browse/XRSM-6?focusedCommentId=11600) · [Notion delivery record](https://app.notion.com/p/4195f174818181b9bd51e450ed4bb253).

## Chord display follow-up

Showtime uses the saved playback intervals to put chord badges above the matching lyric rows. This is line-level alignment. Sustained chords have one badge and the sounding chord is highlighted as the playback clock advances. Chords outside timed lyric rows appear separately. An instrumental section with chords shows its progression in order, labels timed changes by section bar and beat, and shows progress through the section. Untimed chord entries remain visible without becoming active. [XRSM-30](https://kelvinkroll.atlassian.net/browse/XRSM-30)

The production build, 32 timing tests and browser checks at four viewport sizes passed. The browser fixture covered a chord changing mid-line, fullscreen, instrumental progress, and an untimed chord.

On 17 November 2026 the Pi was updated to `studio-20261117-showtime-chords` from [0be1b3b](https://github.com/krollk/XR18-RecordingStudio/commit/0be1b3be3fa109f7188ff8ed31657249dacd0031). The guarded update, rollback to `studio-20261117-timeline-header` and reinstall passed. The served browser files matched their release hashes. The backend, engine, saved song library and pending timing reviews matched the pre-update baseline. The Pi finished idle with the engine online.

Installed Chromium opened Lonely Boy, loaded the chord display styles, and verified Showtime fullscreen and exit. The owner's playback test of the chords and instrumental progress is pending.

The layout refinement left-aligns lyrics and spaces chord badges along the line in proportion to the time before each change. The spacing is approximate because saved lyric timing describes the line as a whole. Sections with lyrics omit the separate chord list. Instrumental sections retain their progression and playback progress.

The production build, 32 timing tests and Chromium checks at four viewport sizes passed. The browser check verified the shared left edge, later chord placement without overlap, fullscreen and the instrumental list.

On 17 November 2026 the Pi was updated to `studio-20261117-showtime-chord-alignment` from [8867f52](https://github.com/krollk/XR18-RecordingStudio/commit/8867f529199dafcbd9b1c388f09d0ef2febbd315). Update, rollback to `studio-20261117-workbench-cache` and reinstall passed. The served browser files matched the release hashes, and the Pi finished idle with the engine online. The backend, engine, saved songs and pending reviews matched the pre-update baseline.

Installed Chromium tested the Pi-served UI in fullscreen with simulated playback. It verified the shared left edge, the gap before a later chord, the absence of a separate chord list during lyrics, and the instrumental chord list, active chord and progress. Live playback on the Pi is ready for the owner's test.

On 17 November 2026 the owner confirmed that the left-aligned chords looked right during Pi playback and that the separate chord list appeared only in instrumental sections.

At the owner's request, the chart now starts 20% across the viewport in windowed and fullscreen Showtime. The production build and Chromium checks at four viewport sizes passed.

On 17 November 2026 the Pi was updated to `studio-20261117-showtime-margin` from [25bc54f](https://github.com/krollk/XR18-RecordingStudio/commit/25bc54f4676198596cce022e947d5845157c88b2). The updater reported the release installed and the engine online. The seven served browser files matched the release hashes. The backend and engine manifest entries and saved song library matched the pre-update records. Song playback began after installation before the planned rollback test. The previous release, `studio-20261117-showtime-chord-alignment`, passed the file hash check and is available for rollback.

Chromium tested the Pi-served UI with simulated playback. The chart began at 256 CSS pixels in a 1280 pixel window and at 192 CSS pixels after resizing to 960 pixels, rounded to the nearest pixel. Fullscreen and the instrumental progression also began at 20% of the available width.

The owner asked to return to centered lyrics after reviewing the inset. Each lyric line is centered again and its chord badges use that line's width and saved timing for approximate placement. The build and Chromium checks passed at four viewport sizes, including fullscreen and lines with different widths.

On 17 November 2026 the Pi was updated to `studio-20261117-showtime-centered` from [462e048](https://github.com/krollk/XR18-RecordingStudio/commit/462e048101d4cb87cbecbcaebfdb0d295344f64b). Update, rollback to `studio-20261117-timeline-research-card` and reinstall passed. The served browser files matched the release hashes, and the Pi finished idle with the engine online. The backend, engine, saved songs and pending reviews matched the pre-update baseline.

Chromium used simulated playback against the Pi-served UI. It confirmed that lines of different lengths stayed centered at two window widths and in fullscreen, that later chords appeared farther along their lyric lines, and that the instrumental chord list and progress worked.

The owner approved the centered Showtime layout after it was deployed to the Pi. This is visual acceptance of the layout. [XRSM-30](https://kelvinkroll.atlassian.net/browse/XRSM-30)

## Word-aligned chord changes

Showtime, Browse lyrics and Practice can place a chord above the word being sung. Changes during a held word appear in order above that word. Changes in a vocal rest appear between words or lines. Playback still highlights the whole lyric line and switches chords on their saved beats. Lines with unavailable word evidence keep their line-level layout, including in older offline packs.

Whole-song and section research retain word spans in recording seconds when the text and timing checks pass. When a chart opens, Studio can also reuse earlier research for the same recording and lyric occurrence. It maps words through the playback beat grid, preserves manual marker edits and skips spans across unmapped audio. Opening a chart uses local evidence and makes no provider requests. Downloading an updated Practice pack includes the word positions for offline playback.

In a local Chromium replay using the Pi’s saved “Summer of 69” chart and its later research draft, the bar 11 change appeared before “Me” and the bar 12 A5 appeared between “school” and “Had”. The saved chart and draft kept their own chord symbols and beat positions. Desktop and phone checks covered wrapping and the highlight at each boundary. These checks establish display and clock behavior. Word boundaries are model estimates. [XRSM-86](https://kelvinkroll.atlassian.net/browse/XRSM-86)

### Device rollout on 28 November 2026

The Samsung SM-X526B received the Personal Mix dev build 0.2.10-dev (12) as an in-place update. The APK read back from the tablet matched the build SHA-256, `50f3eda8ebf9661e9845deed05d06a30c1df5715940f61ee72ccfa87a0e2f42d`. Showtime opened the paired Pi’s song picker. The tablet’s existing “Summer of 69” Practice download had no word timings on the two lines around bars 11–12 and needs a refresh from the updated Pi.

The saved Pi chart puts D5 at bar 11 beat 1.0504 (17.641 s) and A5 at bar 12 beat 4.9549 (21.031 s). The target gaps are before “Me” and between “school” and “Had”. The uploaded candidate for `studio-20261128-xrsm86-word-timing` matched the expected 117-file manifest, and its playback and web modules imported in the Pi service environment. At this check the active release was `studio-20261128-xrsm85-reviewable-chords`. Administrator authentication was pending for staging. Live Showtime and refreshed Practice playback still required verification.

The guarded updater subsequently activated `studio-20261128-xrsm86-word-timing`. All eight served UI files matched the release manifest, and the 19-song library matched its pre-update checksum. The previous XRSM-85 release remains available for rollback. On the Samsung tablet, the single-song Practice update succeeded. The downloaded pack revision changed from `06b09f30` to `f9261294`, with six timed words on the line beginning “Me” and eight on the line beginning “Had”.

Two Live band runs of the saved song showed D5 in the gap before “Me” and A5 after “school” and before “Had” in Pi-served Showtime. In the first run, the Pi clock samples on either side of each visible change bracketed the saved beat. On the second run, Shared Showtime on the Samsung showed D5 becoming active during bar 11 beat 1 and A5 just before bar 13. The Pi finished idle with its audio engine online and its prior routing restored.

Practice played the refreshed download on the tablet using its reference audio and stems. Both chord badges became active in the same gaps. The stored word spans place the end of “’69” at 16.76 s and the start of “Me” at 18.30 s, with D5 at 17.641 s. “School” ends at 20.58 s and “Had” starts at 21.46 s, with A5 at 21.031 s. These times describe the saved reference alignment. The playback checks verify how each display follows it.

On a second Practice pass, the tablet highlighted each chord after the first audio-position update past its saved onset, before the next update. The reference player reported positions about every 27 ms. For A5 the two reports around the saved onset were 21.027 s and 21.053 s. The whole-beat counter had just changed to bar 13 when the badge lit, with “Had” still to come.

### Practice beat counter and opening chord

Downloaded reference Practice now reads the audio render clock between playback reports. It uses that position for both the chord and the beat counter, and stops advancing when playback pauses or reaches the end of buffered audio. In a Chromium replay of the saved “Summer of 69” chart and beat map, A5 became active between “school” and “Had” while the counter still showed bar 12, beat 4. A regression also covers the pair of audio reports recorded on the tablet: the A5 onset at 21.031 s precedes the bar 13 downbeat at 21.050 s.

The opening D5 was already in the gap before the first lyric. Because that line has only a line-level onset, the chart also added the same event as a reminder above the line. The layout now checks whether the gap already shows that event. The first A5 and later returns to D5 keep their saved positions. The section editor and saved song data needed no changes. [XRSM-87](https://kelvinkroll.atlassian.net/browse/XRSM-87)

On 28 November 2026 the Samsung SM-X526B received the [XRSM-87 dev build](https://github.com/krollk/XR-18-Personal-Mixer/commit/f6c6ed846b175b28ae02f346cc9d2ce32a0002e5) in place. The installed APK matched the build SHA-256. During playback of the existing “Summer of 69” reference and stems, D5 lit at bar 11 beat 1 before “Me”. A5 lit between “school” and “Had” while the counter still showed bar 12 beat 4, about 11 ms before the visible counter advanced to bar 13 on that run. Practice and Browse each showed one opening D5 followed by A5 on the first lyric, and all eight saved changes remained in order.
## Compact playback layout (XRSM-89)

Showtime and mobile Practice use one continuous chart. Small chord symbols sit above their saved word or gap. Section names, bar ranges and a thin rule mark transitions. Follow keeps the current lyric near the top with the previous line and upcoming lyrics visible when space permits. Scroll to read ahead, then choose **Resume following** to return to the performance.

The header groups the source and transport state with the song title. The beat timer has its own space, with the section, bar, tempo and next section alongside it on wide screens. The arrangement strip uses the saved bar counts. Select a section to check its name, length and bar range. Practice also offers **Jump here** where the chosen audio or band chart has a mapped section start.

The production build and 95 JavaScript tests passed. Chromium checks covered Showtime, shared transport and Practice at phone and tablet sizes. Against the saved *Summer of 69* chart, Showtime and a Practice audio-clock replay showed one opening D5, D5 before “Me” at bar 11 beat 1 and A5 before “Had” at bar 12 beat 4. The first chorus lyric was already visible in the last bar of Verse 1.

The Pi runs `studio-20261128-xrsm89-compact-playback`. All eight HTTPS assets matched the release manifest. All 109 non-UI files, the 19-song library and the saved *Summer of 69* revision matched the previous release. Both services were active. The retained rollback target, `studio-20261128-xrsm86-word-timing`, passed its manifest check. The new release was activated through the guarded updater. During a muted live run, the Pi-served chart showed D5 before “Me” at 11:1 and A5 before “Had” at 12:4. Studio returned to idle after the check.

The Samsung SM-X526B received the dev APK in place (0.2.10-dev, version code 12, SHA-256 `9f361adc689ca21fade76d4d5ff96265e979a8f410210ceb0c6c5ffd77df89f5`). Its live Showtime followed the Pi with one 56 px beat timer. Previewing Chorus 1 left the live run in Verse 1. The tablet observer sampled every 60 ms and first saw the live A5 at 13:1. The separate offline Practice check captured the A5 before the downbeat at 12:4. Practice played the retained download, preserved the playhead on section preview, jumped to bar 19 on request and resumed following after manual scroll. These checks compare the displays with the saved chart.
### Samsung live Showtime at the bar 13 downbeat

A follow-up on the same installed Samsung build captured the transition in *Summer of 69*. The tablet followed two muted Live band runs on the Pi. On each run its live chart showed A5 in the gap after “school” and before “Had” while the header still showed bar 12, beat 4. A screen recording of the second run independently captured that combination at 8.192 s into the clip. The next recorded frame, at 8.212 s, showed bar 13, beat 1. The roughly 20 ms interval is between those recorded frames. The earlier 60 ms polling check was too coarse to resolve it.

The Pi returned to idle after both runs. Local review files are under `artifacts/xrsm-89/samsung-live-check/`: `run2.mp4` is the original recording, `run2-bar12-beat4-A5.png` is the extracted frame and `samsung-live-20x-slower.mp4` slows the change for inspection.

### Samsung Backing Track at the bar 13 downbeat

On 28 November 2026, the Samsung SM-X526B followed the Pi playing the saved *Summer of 69* backing track. The Pi’s recording clock advanced with the master track output muted. On the tablet recording, the frame at 8.125 s showed A5 highlighted after “school” and directly above “Had”, with Verse 1 still on bar 12 and beat 4 lit. The footer also showed A5. In the next recorded frame, at 8.136 s, the counter moved to bar 13, beat 1 and A5 stayed active. This checks visual alignment with the saved chart. The Pi returned to idle after the run.

The original recording (`run1.mp4`), extracted frame (`run1-bar12-beat4-A5.png`) and slow-motion excerpt (`samsung-backing-track-20x-slower.mp4`) are in the local `artifacts/xrsm-89/samsung-backing-track-check/` directory.

### XRSM-90 · Opening chart and lead-in

The [Studio player and Pi queue](https://github.com/krollk/XR18-RecordingStudio/commit/4d448fcf8a20d86afeecf8dd8c96f375819590f9) and [Android dev build](https://github.com/krollk/XR-18-Personal-Mixer/commit/2d7c1e5566bfdf4204c9f002f5cfe7ce3246045d) open the playback chart when a song is queued. A local tablet-size preview used the Pi’s saved *Dancing in the Dark* chart and four-bar count-in. It showed Intro 1, its opening B chord and the following verse before Play, then counted down to the first of the song’s 149 bars. The preview used a simulated transport.

The packaged Android player passed browser checks at 320 × 440, 636 × 920 and 1016 × 636. They covered track changes with delayed responses, viewer permissions, older Pis, and reusing a matching chart when starting playback. The Studio production build, 95 JavaScript tests and 1,047 Python tests passed. One cloud recovery test skipped because its optional audio-analysis dependency was unavailable. The dev APK built and passed Android lint and unit checks. Its SHA-256 is `c9ee8576e3575c466413a2ee4f13f2fe14a22ba08658a0ab743bafebced847e1`. Pi deployment, Samsung installation and a physical playback check are pending.

### XRSM-90 deployment and Samsung playback check, 28 November 2026

The Pi activated `studio-20261128-xrsm90-queued-showtime`. Both services came up, and the eight UI assets served over HTTPS matched the release. The saved 19-song library and audio engine kept their previous hashes. The verified rollback target is `studio-20261128-xrsm89-compact-playback`. The Samsung SM-X526B received the dev build in place and retained its pairing. The APK read back from the tablet matched the SHA-256 above.

Selecting **Backing Track** for *Dancing in the Dark* on the Samsung opened the chart directly. The tablet showed Intro 1 (bars 1–8), its B chord and the opening of Verse 1 while Play was still disabled. On this run the chart appeared 251 ms before Play enabled. The Pi acknowledged the song’s four-bar count-in. After Play, the tablet displayed every remaining click from 16 through 1, followed by **Bar 1 of 149** with beat **1** lit. The same chart stayed on screen. Stopping the test returned the Pi to idle. This was a visual playback check. The screen recording contains no mixer audio.

The local `artifacts/xrsm-90/samsung-live/` directory contains `opening-before-play.png`, the original queue and playback videos, and `take1-trace.json`. `dancing-showtime.mp4` joins the queue and playback excerpts, omitting the wait before pressing Play.
