# Afterhours and Daylight Console in XR18 Studio

Both appearances use the same React application. Afterhours opens with a midnight navigation rail, cyan controls, channel-colored fader caps and violet stage cues. Daylight Console uses ivory panels, ink-blue controls, navy caps and a horizontal workspace bar on wide screens. The meter wells stay dark in both. Gain, time and bar position use tabular digits.

Use the appearance button in the desktop header to compare the same mix or take. On a phone, open the screen menu and choose **Appearance**. Setup and the standalone Shared Showtime header also offer the choice. The preference belongs to the browser and synchronizes across its open studio tabs. When browser storage is unavailable, the choice still works for the open page.

## Code review and implementation

| Area reviewed | Finding and treatment |
| --- | --- |
| Application shell and routing | The hash router owns seven workspaces, the compatibility redirect from `#/mix`, and the persistent transport. Daylight repositions the existing navigation with CSS. The links, selected screen, browser history, keyboard menu and transport remain on the original components. |
| Record and Soundcheck | Input selection, overwrite guards, recording finalisation, playback source review and Return Live depend on recorder state. Appearance changes write only to the browser. The existing meter thresholds, peak holds, horizontal phone meters and warning text keep their signal meaning. |
| Room Control | Group and input strips already support numeric entry, nudges, touch faders, reorder, Off/Restore and an independent output master. The new bridge uses the existing WebSocket input feed, comprising inputs 1–16 and linked Aux 17/18. Each meter subscribes to its own numeric snapshot. The feed clears stale frames and rejects mismatched console identities or epochs. The bridge always describes input signal, including when viewing an Aux mix. |
| Library and Shows | Take selection, mobile drill-down, recovery, playlists, checklist editing and links into Soundcheck use existing views. Paper mode needed darker secondary text and section labels for these dense screens. |
| Songs, editor and Showtime | The editor loads a separate stylesheet. Hard-coded warning colors and waveform labels could become illegible on paper. The edit panels now inherit the palette, with a dedicated dark plotting surface. Local Showtime uses a portal and Shared Showtime starts outside the normal shell. Applying the palette to the document covers both and the practice view. |
| Setup and member devices | Setup sections, member profiles, QR pairing, backup and appliance operations continue to use their original command handlers. The local preference does not enter a device binding, exported song, saved mix, or recorder request. |

The main sources are [appearance state and controls](../../../frontend/src/Appearance.tsx), [theme materials and layouts](../../../frontend/src/appearance.css), [shared tokens](../../../frontend/src/tokens.css), [room meter subscription](../../../frontend/src/RoomMeter.tsx), and [timing editor styles](../../../frontend/src/timing-timeline.css).

## Running the full preview

The repository's desk simulator serves the built React files through the studio's aiohttp backend. It starts a native synthetic audio engine and a loopback OSC peer. On a Linux development machine with the project dependencies and native engine available, run the following from the repository root.

```sh
(cd frontend && npm ci && npm run build)
cmake -S . -B build
cmake --build build
PYTHONPATH=. python scripts/demo_desk.py --drive artifacts/xrsm-53/demo-drive --port 8153
```

Open `http://127.0.0.1:8153/#/room`. A new simulator drive includes **Desk demo / take-0001**. Choose that take in Library to open Soundcheck, or select the session and arm a new recording. The prepared preview also has six instrument groups, the song **Night Shift** and a show checklist. The independent [offline design workups](index.html) use in-memory data.

## Verification

The [appearance browser test](../../../tests/appearance-browser.mjs) visits every workspace through its actual navigation in both appearances at widths of 320, 768, 1150, 1440 and 2880 px. It checks horizontal containment, live meter data, Library and Setup subviews, Room destinations, saved mixes, member profiles, export and session dialogs, focus restoration, browser Back, the old Mix link, and the standalone Showtime return path. It also checks that switching from the header or phone menu keeps the master fader mounted, and that appearance still works when browser storage is blocked. The test accepts the repository simulator on loopback. Set `PLAYWRIGHT_MODULE` and `CHROMIUM_PATH` when using an externally installed Playwright and Chromium.

The frontend TypeScript and Vite build passed. All 92 JavaScript unit tests passed. The existing Songs, Showtime, stems and timing-editor browser suites also passed. The timing-editor suite exercised draft editing, persistence, keyboard and pointer editing, and fixture playback. Vite reported a main chunk over its default 500 kB warning threshold.

In the running simulator, a browser opened the seeded take from Library, reviewed the Soundcheck sources, started playback, paused and returned to live input routing. It then armed, disarmed and recorded a new take. Changing appearance during recording preserved the active transport. Stop and save completed and `take-0002` appeared in Library. Vocals gain nudges and Off/Restore, a show checklist filter and the local song Showtime entry were exercised on the same session.

The Python run had **894 passes and eight failures**. All eight also failed on the archived pre-theme revision `bb340c4` using the same Python environment and native binary. Two require missing historical research fixtures. Four reference-audio tests use mocks that reject the `source` argument. One expects HTTP 200 from a local-start endpoint that returns 410. One expects a cue peak that the native simulator reported as zero.

## Release and rollback

On 19 November 2026 the Studio Pi installed `studio-20261119-afterhours-daylight` using the built UI from [df49b9d](https://github.com/krollk/XR18-RecordingStudio/commit/df49b9d089c126de48c636b11aaafe00c55baa3d). The appliance updater rolled back to `studio-20261119-qr-pairing` and then reinstalled the theme. A song ran between switches. The final switch waited until transport was idle and live routing was already restored. No playback stop command was issued by the deployment.

All 10 served UI files matched the release manifest. The 97 files outside the UI, including the native engine, matched the QR-pairing release. The saved song library and protected timing metadata matched their snapshots. The engine and web services were active after installation.

A fresh browser session opened the Pi over trusted HTTPS. All seven workspaces opened through the actual navigation in Afterhours and Daylight Console at 1440 and 390 px. Room Control rendered 17 meter strips, the appearance survived a reload, and a separate Shared Showtime tab synchronized the preference. The live checks used browser viewports. Physical phone pairing, gain movement and audio quality were outside these checks.

For appliance rollback, open **Setup → System & recovery → Updates & rollback** when transport is idle with live routing restored. Choose **Roll back…** and confirm that the previous release is `studio-20261119-qr-pairing`. The updater exercised this path during deployment. No recorder data migration is involved.
