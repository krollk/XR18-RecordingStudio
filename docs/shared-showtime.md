# Shared Showtime and practice packs

[XRSM-41](https://kelvinkroll.atlassian.net/browse/XRSM-41)

Open **Songs → Shared Showtime** or go to `/showtime` on the Pi's HTTPS address. In the Android dev app, **Showtime** sits beside **Mix**, **MORE ME** and **Mixes**. A paired device opens the stage directly. On an unpaired Android device, **Connect Showtime** opens the camera. Scan the QR from **Room Control → Member profiles → Paired phones → Pair a phone** to connect and open the stage automatically. **Enter manually** uses the address and six-digit code from the same dialog. **Settings → Open Showtime** remains available. The browser screen pairs using the six-digit code.

The Pi owns song playback. A viewer joins the active song at its current position or waits for a song to start. **Exit Showtime** closes the viewer and leaves the song playing. Reopening follows the current run. If updates become stale or the chart changes, the display holds its last confirmed position while it resynchronises.

In **Paired phones**, enable **Can control Showtime** for each device that operates playback. **Mobile Showtime defaults** stores separate Live band and Reference count-in, audio levels and routing on the Pi. Controllers can start saved songs, stop, jump to or restart sections, adjust levels, nudge Live band BPM and pause or resume Reference. Mobile can also display song recordings in progress.

Paired devices get a saved-song picker with search and title or artist sorting.
**Lyrics** opens the full arrangement for manual scrolling. Repeats expand in
performance order, with headings through instrumental sections.
**Live band** and **Backing Track** open a shared, silent standby with the prepared
chart. A device with **Can control Showtime** can press **Play** or **Clear**.
Other paired devices see **Waiting for controller**. Backing Track uses the
retained timing map. The connection indicator beside the
door icon stays green during normal startup and while connected. It turns red
if the Pi state stream fails or goes stale. Clock synchronisation still drives
the chart position. The Pi checks the current revision and the device's
permission before starting a song.

## Phone Showtime

The Android phone embeds the paired stage with the phone layout. It opens with search above a title-sorted song list that scrolls on its own. Select a row, then use **Lyrics**, **Live band** or **Backing Track** at the bottom. Practice download management keeps its own layout.

The paired `GET /api/showtime/v1/catalog` response retains its existing song fields and may include `audio_availability` on each song:

| Value | Existing file-audio icon | Meaning |
| --- | --- | --- |
| `none` | Red | Studio knows there is no retained reference. |
| `reference` | Amber | Studio has a retained reference and no compatible, complete stem generation. |
| `reference_and_stems` | Green | Studio has the retained reference and compatible stem files for that recording. |
| Omitted | Neutral | Studio could not determine the status, or the server predates this field. |

The file-audio icon has a spoken description on the song option. Catalog status uses song source metadata, retained file metadata, and the source-bound stem manifest. Studio continues to verify audio when opening playback or assembling a Practice pack. Showing a reference in the catalog does not establish that the song has a playable timing map.

The Studio production build, the Chromium Showtime regression, and 65 focused Ubuntu tests passed. Three optional tests were skipped. Chromium used a 360 × 640 viewport with enlarged text and exercised the native-bridge callback in a fixture.

On 21 November 2026, the guarded updater installed `studio-20261121-phone-showtime` from [eab184d](https://github.com/krollk/XR18-RecordingStudio/commit/eab184d3f7b6820617a6dec9490fd27532642b75). The candidate was rebuilt on the latest installed Songs release after the Pi advanced during staging. The updater completed with Live routing restored, playback idle, the audio engine online, and web, engine and appliance services active. The 117-file installed manifest and all 18 served UI files matched the candidate. The unchanged engine and 114-file `studio-20261121-song-audio-icons` rollback manifest verified. Previous hashed browser assets remain available for cached clients. No rollback was exercised.

Trusted HTTPS loaded the phone, default and Practice entry points with the new bundle. A temporary paired viewer fetched 14 live catalog entries: one `none`, three `reference` and ten `reference_and_stems`. Unpaired access returned HTTP 401. The verification profile was removed. Neither playback mode was started on the Pi during this release check. Physical Android acceptance belongs to the Personal Mixer rollout.

### Samsung phone check

On 21 November 2026, XR Personal Mix 0.2.8-dev was installed on the connected Samsung SM-S942B. The installed APK contained the amber launcher accent. The phone stayed in portrait after a landscape request. At 130% text, Practice kept search, Sync, the scrolling song list and the bottom action reachable. A retained pack played with the Practice WebView offline and returned to the picker.

Paired Showtime opened the live Pi at `/showtime?layout=phone` and received all three audio availability values across 14 songs. The picker kept Signal and Exit together on the title row, with the two playback actions side by side. A long-title playback fixture verified the active header and native Exit on the same phone. Practice downloads opened in the management layout. The Pi stayed idle during the device checks. This run measured layout and navigation, with live XR18 playback and multi-viewer synchronization still open.

### Showtime inside Personal Mixer

Android bundles the embedded Showtime view and connects it to the paired Pi using the existing Showtime API. The app keeps its output and Settings header and its navigation tabs visible. The Studio connection signal sits beside Settings. The embedded pane keeps Showtime's blue palette and its own playback actions, with centred labels. Use the app tabs or Android Back to leave Showtime. The Pi continues the current song.

Long-press a row to add or remove a favourite. Favourites appear first, with the current sort order inside each group. The two pickers save independent favourite lists on the device. A keyboard can use Shift+F10 on a focused song row.

## Offline practice

While connected, open **Songs → Practice downloads** in your browser or
**Settings → Manage practice downloads** in XR Personal Mix. Download the songs
you want on that device. On Android tablets, open **Practice** to play downloads. Packs store the chart, timing, prepared cue audio and retained reference audio where available. The browser or Android WebView stores verified assets with their song revision and refreshes the download while Studio is reachable. The last complete copy remains usable if an update fails.

Live band practice generates clicks and plays prepared cues against the chart. Reference practice plays click and downloaded announcements against the saved, adjusted beat map while the recording or stems play. Unmapped parts play audio without a guessed click. Section names are announced during the preceding bar when the bar is mapped and the recording has room for the clip. A custom cue takes precedence. **Mix** has local **Click** and **Announcements** levels and a **Reference** level when playing the recording. A level of zero mutes that source.

A pack with retained reference audio shows **Reference audio downloaded** and opens practice in Reference mode by default. Packs without a retained recording show **Reference audio unavailable** and default to Live band. Browser storage can be cleared by the operating system, so check downloaded songs before going offline.

[XRSM-45](https://kelvinkroll.atlassian.net/browse/XRSM-45) restored click and
speech in Reference practice. The stem player renders both against its existing
worklet playhead, so pauses, seeks and buffer stalls affect all audio together.
Older master-only packs use the same Web Audio start time for the recording
and the guides. Existing downloads and level settings are stored locally.

The UI-only Pi release `studio-20261119-practice-cues` passed rollback to
`studio-20261118-tablet-controls` and reinstallation. The existing
*Hypersonic Missiles* pack on the Samsung SM-X526B passed a forced offline
reload. Output samples independently confirmed an audible click and a
downloaded announcement at the mapped downbeat at 25.297 s, with one worklet
and the same epoch through live level changes. The saved library, all 516 beat
anchors, master alignment and stem generation matched before and after. The
production build, both Chromium regressions, four worklet tests and 21 focused
Python/native tests passed. The output check measured signal and clock position.

## Tablet playback controls

Practice and paired live Showtime use a bottom bar in portrait and landscape.
Lyrics are left aligned and scroll independently above it.
Previous and Next select adjacent playable sections. Practice keeps the playing
or paused state on a jump and Stop returns to the first audio frame. An opening
downbeat before the recording starts uses the first available frame in Practice.
Live Reference section jumps keep the Pi's two-bar lead-in. Live Band has Stop
and section navigation. Its BPM nudges and other secondary actions are in **More**.

Use the right-aligned instrument buttons to mute and unmute stems during
playback. On narrow screens they wrap onto a second row in the same bar. The
original recording plays when all five groups are enabled at full level. Any
mute or level change uses the synchronised stems. At least one group stays
enabled. **Mix** holds per-stem levels and the applicable live click, voice and
reference levels. Follow-only devices have the full lyrics width and can browse
or exit.

[XRSM-50](https://kelvinkroll.atlassian.net/browse/XRSM-50) shipped as the web-only
Pi release `studio-20261119-bottom-transport`. The guarded update, rollback to
`studio-20261119-playback-startup`, and reinstallation passed. The installer
verified the served files and the saved library and timing. Chromium checks
covered the Songs header, icon order and keyboard controls, and bottom placement
on desktop, tablet and phone layouts with long lyrics, instrumental sections
and Browse lyrics. The production build and four PCM worklet tests passed.

On the Samsung SM-X526B, Hypersonic Missiles reopened offline. The controls sat
at the bottom in portrait and landscape, and browsing lyrics kept the same
position for the bar. Stem changes and rotation kept one worklet and an advancing
playhead. Live Reference stayed on the same run and cursor through rotation and
kept the toolbar at the bottom during the two-bar section lead-in. Follow-only
access, reconnect, pause and resume, and live Band navigation passed. The saved
chart, 516 anchors, and master alignment matched before and after the checks.

[XRSM-48](https://kelvinkroll.atlassian.net/browse/XRSM-48) shipped as the UI-only
Pi release `studio-20261119-stem-icons`. The guarded updater verified the served
files, exercised rollback to `studio-20261119-stem-upload`, and restored the new
release. On the Samsung SM-X526B, Hypersonic Missiles reopened offline from the
existing download. Muting and restoring vocals, opening Mix and rotating the
screen kept one worklet and an advancing cursor. Landscape put all five buttons
to the right of Stop with at least 44 × 44 CSS pixels per target. The paired
live Reference run kept its cursor through the same controls and rotation.
Follow-only access, reconnect, section lead-in and live Band navigation passed.
The complete saved song library and the song's 516 anchors, alignment, reviewed
timing and stem generation matched before and after.

The production build, Songs, Showtime and Practice Chromium regressions, 23
focused Python/native tests and four PCM worklet tests passed. Phone layout was
checked in Chromium. Physical phone and iPad Safari were outside this run.

A follow-up used Chrome on the physical Samsung phone (SM-S942B) with the same
release and the downloaded Hypersonic Missiles pack. All five icons had
44 × 44 CSS pixel touch targets and were visible and tappable. They wrapped
into a right-aligned second row at 360 × 636 and sat to the right of Stop at
695 × 273. With Chrome offline before opening Practice, each instrument was
muted and restored in both orientations. The same worklet reported 104 cursor
positions, each 1,280 frames apart at 48 kHz, through the 20 taps and rotation.
The mix selected the expected streams, audio output stayed active, and Stop
rewound to frame zero. This qualifies the Chrome playback path. Reloading while
already offline returned `ERR_INTERNET_DISCONNECTED` under Chrome's test
network settings. The phone's installed Android app build predates Showtime.

[XRSM-44](https://kelvinkroll.atlassian.net/browse/XRSM-44) installed the UI-only
Pi release `studio-20261118-tablet-controls`. The guarded update, rollback to
`studio-20261118-practice-opus`, and reinstallation passed. The matching
Android dev app update keeps the Showtime WebView alive during rotation.
[Android WebView state guidance](https://developer.android.com/develop/adaptive-apps/cookbook/webview-state)

On the Samsung SM-X526B, *Hypersonic Missiles* passed physical portrait and
landscape layout, offline reload, Master-to-Stems switching and rotation on one
AudioWorklet, paused and running section jumps, and Stop. Live Reference passed
rotation on the same run and epoch, mix controls, pause/resume, two-bar lead-in,
reconnection, and Stop. A temporary follow-only pairing saw the lyrics and
received HTTP 403 for a control request. Live Band passed adjacent jumps and
Stop. The full saved song library, 516 anchors, and master alignment matched
before and after. Physical phone and iPad Safari checks were outside this
qualification.

The TypeScript production build, responsive Practice and standard Showtime
Chromium checks, three worklet tests, 21 focused Python/native tests, and Android
dev build, unit test and lint tasks passed.

## API and timing

The existing personal mix capabilities response advertises `showtime: 1`. Paired clients use `/api/showtime/v1/` to read the catalog, current run and frozen chart, clock samples, event stream and practice assets. Commands carry the run ID, service instance, transport revision and a request ID. Audio asset responses are limited to hashes listed by a saved song pack. The engineer interface manages device access and mobile presets.

Paired clients read the standalone chart at `GET /api/showtime/v1/catalog/{song_id}/chart`.
The state stream carries `ready` with the standby ID, mode, song ID and chart
revisions. The same ID reads the frozen chart at `GET /api/showtime/v1/chart/{id}`.
`prepare` requires an idle transport and creates no run. `play` and `clear_ready`
target the current standby ID and follow the paired command permission,
deduplication and revision checks. Play revalidates the source before starting.

The Pi publishes timing from its native audible-frame estimates. Live band
uses upcoming scheduled engine beats. Backing Track uses the adjusted recording
map and the Pi's audible position. The reading window keeps the current and next
lyric lines together across bars, sections and instrumental breaks. The cue
holds when paused or when timing is stale or unavailable. On Android tablets
running API 33 or newer, the bundled stage sends future beat deadlines to a native
view that uses Android's expected frame presentation time. Browser and older
Android views use browser frame scheduling. Starts and jumps use the existing
Studio transport timing.

The under-10 ms visible beat requirement remains open. Acceptance requires simultaneous observation of physical display transitions and XR18 output on a common clock. Qualify the actual tablets and intended WLAN with up to ten viewers.
Check the first count-in pulse in both modes, because the existing start
sequence can begin emitting audio before the first beat forecast reaches a
newly opened stage. Include changes in Android presentation cadence during
device qualification.

### Chord cues in the reading window

Timed changes sit above each lyric line. Their spacing follows the musical time within the line, and the sounding chord stays highlighted when it carries across a lyric break. During an instrumental section, the reading window shows the chord progression with bar and beat labels alongside the next sung line. Manual Lyrics shows the chart without transport or live highlighting.

An Android client paired to the older Showtime API prepares standby locally and still waits for explicit Play. Lyrics reads the paired Practice manifest on that API. Shared standby and its frozen preview are available from the new API.

The reading window includes upcoming lyric lines that have no confirmed
onset. It shows those lines in chart order, including at section boundaries,
while the current-line highlight follows the timed chart. The paused Summer
of 69 chart exposed this distinction because the Chorus 3 opening line has
no timing marker. The browser regression exercises that transition shape.

The 28 November 2026 candidate passed the 12 paired Showtime HTTP tests,
24 JavaScript clock and lyric tests, and the Studio production build.
Chromium fixtures cover explicit Play, viewer permissions, wrapping and
upcoming lyrics. These runs use simulated playback and display deadlines.

## Installed candidate

On 18 November 2026, installed `studio-20261118-shared-showtime-r2` as a test candidate. The build applies the Showtime changes to the previously installed release source. The guarded updater passed install, rollback and reinstall for both iterations. The song library and packaged research worker matched the pre-install snapshots. The previous production release `studio-20261117-resumable-research` is still available.

The installed r2 Chromium check passed late join, Exit Showtime while the Pi kept playing, reentry and mid-song reconnection. It reloaded a downloaded pack with network access disabled and started both Live band and Reference practice. Paired control of both playback modes passed on the installed Pi, with ten simultaneous authenticated streams and zero reported native audio overruns. These used one test host. The under-10 ms requirement needs physical screen and audio measurements across the performance devices.

The production web build, four-viewport browser regression, 32 JavaScript timing tests, focused Linux Python regression and Android dev build and unit-test tasks passed. Some Linux tests were skipped by their fixture requirements. The dev APK installed on the connected Samsung tablet. Its locked display prevented in-app playback verification. iPad Safari has no fresh device result.

## Samsung pairing and playback follow-up

Later on 18 November 2026, the connected SM-X526B was tested on Dexie's unlocked Android profile. The dev app now bundles the verified public Pi CA, scoped to `xr18-soundengineer.local`, `192.168.1.63` and `192.168.0.163`. Native HTTPS and WebView retain hostname validation. This avoids Dexie's blocked system certificate installation. The EE WLAN uses `https://192.168.1.63:8443`; the recording WLAN uses `https://192.168.0.163:8443`. This provisioned CA covers this Pi; other installations need their own trusted certificate provisioning. No private key is bundled.

The stage applies Android system-bar and display-cutout insets so its buttons stay above the tablet taskbar. A native ready handshake supplies the saved pairing after the web screen installs its listeners, including on reload. Clock probes record receipt before JSON body parsing. A fresh clock sample can follow the Pi even when its network round trip exceeds the previous 20 ms cutoff; the stage reports **network timing unverified** in that case. Missing or stale timing still holds the last confirmed position and resynchronises. A small round trip alone does not qualify physical display timing.

The Pi now runs `studio-20261118-shared-showtime-r5`. Its guarded update, rollback to r4 and reinstall passed. Served assets, the saved library and the bundled research worker matched the deployment checks. The original production release remains available for rollback. The web changes were applied to that installed source baseline, preserving its research worker.

Fresh Samsung checks passed the main-menu shortcut, unpaired wizard, code pairing with automatic stage launch, and replacement of the old tablet binding. Live band beat changes, 150→180 BPM, 4/4→3/4, section changes, exit without stopping and rejoining the same run passed. Stage buttons were within the WebView and hit-testable above the Android taskbar. Native audio reported zero overruns and the Pi finished idle with the saved song library unchanged.

The retained **Whiskey In The Jar** reference advanced through beats at 133 BPM on the tablet. With WebView network access disabled, its downloaded pack survived reload and defaulted to Reference mode. The decoded recording had nonzero samples and a running Web Audio context after Play, with advancing practice timing. This verifies the playback path, not independent musical accuracy or listening acceptance. Live Showtime audio stays on the Pi; offline practice audio plays on the device.

The final production web build, seven song-clock tests, four-viewport Showtime browser regression, Android dev assembly, Android unit-test task and shared engine JVM tests passed. Android lint passed with zero errors and 23 warnings after making each trust domain explicitly exclude subdomains. The installed APK matched SHA-256 `2a5c87d56ff36f22b4b55a1f2dc601df1a09280235bc5dd6f5063d1c3723cae5`. The under-10 ms physical screen/audio gate, intended-WLAN device qualification, 300 ms transport scheduling, native frame integration and iPad Safari test remain open under XRSM-41.

[Android implementation and device record](https://github.com/krollk/XR-18-Personal-Mixer/commit/4b7cff07e386b8334e8f014100bc8359f0dd00fc). Local device reports and screenshots are retained under ignored `artifacts/xrsm-41/`; pairing credentials and recordings are excluded from Git.

## Live-stage transport follow-up — 19 November 2026

The production UI build, JavaScript unit tests, four-viewport Showtime test and
offline Practice browser test passed. A browser fixture kept the Pi state stream
fresh while the clock endpoint returned an error. Reference start, pause, resume
and stop reached the fixture with the expected run and revision. A stale stream
disabled transport until updates returned. Viewer permissions and the separate
practice download page passed. The fixture issued no commands to physical hardware.

## Showtime song picker and tablet navigation — 20 November 2026

The production web build, 83 JavaScript unit tests, four-viewport stage test and
shared Showtime browser regression passed. The fixture covered sorting, search,
retained selection, a scrollable list, both start buttons, role enforcement,
stale connection and the separate practice download page.

The Pi serves `studio-20261120-showtime-picker` from `0eaaadd`. The guarded updater
installed it, rolled back to `studio-20261119-chord-countdown-r2`, and reinstalled it.
Both services were healthy. Ten served UI files matched the staged checksums.
The other 97 release files, saved song library and 836 protected timing files
matched the baseline.

On the Samsung SM-X526B, the left rail, connection icon and door-and-arrow exit
passed in portrait and landscape. The tablet started and stopped Hypersonic Missiles
in Live band and Reference with effectively muted levels. Reference paused and
resumed. The original presets matched byte-for-byte after the test and Studio
returned to idle. All nine Practice downloads remained visible. Audible mix
quality and physical screen-to-audio timing were outside the check.

## Showtime clipping and connection indicator — 20 November 2026

The Samsung WebView reported a 636 CSS-pixel viewport while the previous page's
viewport units collapsed the rendered pane to 42 CSS pixels. The picker now sizes
from the measured WebView height and scrolls the list inside the visible pane.
The connection icon stays green during normal startup and while current state
arrives. It turns red on failed or stale state updates and returns to green when
the state stream recovers.

The production build and shared Showtime browser tests passed on the integrated
Song lookup baseline. The focused regression covered startup, stale state, a
rejected stream request, recovery and hit testing at three viewport sizes. The
stage browser regression and 83 JavaScript unit tests also passed for this change.

The Pi serves `studio-20261120-showtime-viewport` from `9d7b86a`. The guarded updater
installed it, rolled back to `studio-20261120-song-lookup-r2`, and reinstalled it.
All ten served UI files matched. The other 97 files, the saved library, and 836
protected timing files matched the baseline.

Physical Samsung screenshots and hit tests confirmed the whole picker in portrait
and landscape. A simulated interruption in the tablet's state request showed red
and recovery restored green. The physical check left the Pi idle.
