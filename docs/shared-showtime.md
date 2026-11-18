# Shared Showtime and practice packs

[XRSM-41](https://kelvinkroll.atlassian.net/browse/XRSM-41)

Open **Songs → Shared Showtime** or go to `/showtime` on the Pi's HTTPS address. In the Android dev app, use **Settings → Open Showtime** with an enabled Studio pairing and its HTTPS address. Pair browsers on the shared screen using a code from **Room Control → Member profiles → Paired phones**.

The Pi owns song playback. A viewer joins the active song at its current position or waits for a song to start. **Exit Showtime** closes the viewer and leaves the song playing. Reopening follows the current run. If updates become stale or the chart changes, the display holds its last confirmed position while it resynchronises.

In **Paired phones**, enable **Can control Showtime** for each device that operates playback. **Mobile Showtime defaults** stores separate Live band and Reference count-in, audio levels and routing on the Pi. Controllers can start saved songs, stop, jump to or restart sections, adjust levels, nudge Live band BPM and pause or resume Reference. Mobile can also display song recordings in progress.

## Offline practice

Open **Practice packs** while connected and download the songs you want on that device. Packs store the chart, timing, prepared cue audio and retained reference audio where available. The browser or Android WebView stores verified assets with their song revision and refreshes the download while Studio is reachable. The last complete copy remains usable if an update fails.

Live band practice generates clicks and plays prepared cues against the chart. Reference practice follows the cached recording and available beat anchors. Browser storage can be cleared by the operating system, so check downloaded songs before going offline.

## API and timing

The existing personal mix capabilities response advertises `showtime: 1`. Paired clients use `/api/showtime/v1/` to read the catalog, current run and frozen chart, clock samples, event stream and practice assets. Commands carry the run ID, service instance, transport revision and a request ID. Audio asset responses are limited to hashes listed by a saved song pack. The engineer interface manages device access and mobile presets.

The Pi publishes timing from its native audible-frame estimates. The Live band engine includes upcoming beat anchors, and Reference uses the adjusted recording map. The Android stage runs in WebView and the iPad path is the HTTPS browser screen. Both use browser frame scheduling. Starts and jumps use the existing Studio transport timing. The planned 300 ms advance scheduling and native Android frame presentation integration are pending.

The under-10 ms visible beat requirement remains open. Acceptance requires simultaneous observation of physical display transitions and XR18 output on a common clock. Qualify the actual tablets and intended WLAN with up to ten viewers.

## Installed candidate

On 18 November 2026, installed `studio-20261118-shared-showtime-r2` as a test candidate. The build applies the Showtime changes to the previously installed release source. The guarded updater passed install, rollback and reinstall for both iterations. The song library and packaged research worker matched the pre-install snapshots. The previous production release `studio-20261117-resumable-research` is still available.

The installed r2 Chromium check passed late join, Exit Showtime while the Pi kept playing, reentry and mid-song reconnection. It reloaded a downloaded pack with network access disabled and started both Live band and Reference practice. Paired control of both playback modes passed on the installed Pi, with ten simultaneous authenticated streams and zero reported native audio overruns. These used one test host. The under-10 ms requirement needs physical screen and audio measurements across the performance devices.

The production web build, four-viewport browser regression, 32 JavaScript timing tests, focused Linux Python regression and Android dev build and unit-test tasks passed. Some Linux tests were skipped by their fixture requirements. The dev APK installed on the connected Samsung tablet. Its locked display prevented in-app playback verification. iPad Safari has no fresh device result.
