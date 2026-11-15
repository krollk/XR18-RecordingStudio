# Premium studio-console refresh — 1 November 2026

Installed as **studio-20261101-premium-console** at [192.168.1.63:8080](http://192.168.1.63:8080/). Refresh an already open browser tab to load the new bundle. **studio-20261101-scenarios-record** remains available for rollback.

## Presentation changes

- Shared graphite surfaces, mint actions, restrained channel tints and a neutral output master. The existing channel identity mapping is retained.
- Offline Inter, including its licence, with tabular numeric readouts and consistent typography, panel corners, buttons and feedback.
- Refined navigation, transport, recording inputs, console strips, Soundcheck pads/timeline, Library, scenarios/scenes, member profiles, Shows, Export and Setup.
- Base readouts occupy their own mixer-footer row above Mute/Solo. All 18 simulator input strips were checked for non-overlapping footer controls.
- Preserved fader handle dimensions, scale geometry, numeric ranges, Off semantics, event handlers and touch intent. Meter changes remain immediate. Decorative transitions respect reduced-motion preferences.

The visual references were [Ableton Live](https://www.ableton.com/en/live/all-new-features/), [Logic Pro](https://www.apple.com/logic-pro/) and [CQ MixPad](https://www.allen-heath.com/hardware/cq/cq-mixpad/). Inter comes from the [official Inter project](https://rsms.me/inter/); no internet font or image requests are needed during normal use.

The React review covered the presentation-only changes to shared strip colours, footer classes and stylesheet imports. No hooks, transport callbacks, APIs, persisted types, storage formats or audio calculations changed in this pass. Existing working-tree changes from the usability and scene-library work were retained.

## Verification

| Check | Result |
| --- | --- |
| TypeScript and production Vite build | Passed; existing React Router module-directive warnings remain |
| Existing JavaScript suites | 26 passed |
| Linux Python/native suite | 288 passed |
| Isolated production-control touch fixture | All 12 synthetic checks passed |
| Simulator responsive matrix | 64 core checks, plus 8 populated scene/member-browser checks passed |
| Installed responsive matrix | 64 core checks, plus 4 scene/member-browser checks passed |
| Layout and sampled HTML text | No document overflow, undersized visible action targets, or sampled composed-text contrast failures in the retained matrices |
| Installed browser warnings/errors | None captured in the final check |

Every matrix entry records its actual viewport dimensions. Core checks cover all seven workspaces plus System & recovery at 1440×1000, 2200×1200, 768×1024, 1024×768, 390×844, 360×640, 844×390 and 320×640.

Simulator flows used synthetic audio, a loopback-only console and a separate Linux test drive:

- Created five input groups; changed a vocal group numerically to −8.5 dB; Off/Restore retained that level.
- Created a scenario and saved, previewed and applied a scene. The output master stayed at −10 dB.
- Armed, started and stopped a new recording; Library showed a complete 18-track take of approximately five seconds.
- Started Soundcheck, selected the Toms loop, used Pause/Resume, opened the timeline, and returned to live routing.
- Generated a stereo export; Export ready and both WAV/MP3 links appeared.
- Imported sections into a show and checked normal, Checked and Issue styling. Tested a long member name down to 320px.
- A rejected duplicate-folder rename retained its draft and visible error at 390×500. The tested footer controls remained visible; Escape restored the opener.
- Stopping the simulator retained loaded library results, disabled unavailable actions and displayed Reconnecting. Restarting restored ready controls.

These are browser and simulator checks, not physical touchscreen or audio-quality qualification. Physical iOS/Android gestures, screen-reader testing and real browser zoom/text enlargement remain unverified. The in-app browser did not change its actual zoom in response to the zoom keyboard test. The text-contrast sampling does not constitute a complete accessibility audit.

## Installation and preservation

The staging source combined the active Pi service package and ARM engine with the verified browser assets. Its manifest comparison confirmed that only `studio/static/ui/` files changed. Staged Python imports and release integrity checks passed.

The user authenticated the staging command after finishing playback and returning to live routing. Activation then used the existing idle-guarded updater. The protected state/configuration backup is `/var/lib/xr18-appliance/premium-console-install-j_r2_wo_/state-before.tar.gz` on the Pi.

Post-installation readback matched **all 126 captured level parameters**, the complete routing snapshot, saved scenes/scenarios across all seven destinations, and the member library. All five served UI assets matched the tested local SHA-256 hashes. Both recorder services are active; the audio engine checksum is unchanged, transport is idle and zero audio overruns were reported. The service restart cleared its loaded-take cache; the browser's selected session/take remains available. No production recording, playback, level adjustment or scene recall was used for verification.

## Screenshots and evidence

Before, from the previously installed app:

![Previous installed mixer](assets/premium-console-2026-11-01/before-room-desktop.jpg)

After, from the installed refresh:

![Installed premium mixer](assets/premium-console-2026-11-01/installed-desktop-room.jpg)

![Installed phone mixer](assets/premium-console-2026-11-01/installed-phone-room.jpg)

Retained evidence: [simulator matrix](assets/premium-console-2026-11-01/responsive.json), [scene/member matrix](assets/premium-console-2026-11-01/extra-responsive.json), [installed matrix](assets/premium-console-2026-11-01/installed-responsive.json), [installed scene/member checks](assets/premium-console-2026-11-01/installed-extra-responsive.json), [touch results](assets/premium-console-2026-11-01/touch-results.txt), and [deployment readback](assets/premium-console-2026-11-01/verification.json). Raw local captures and release scripts are in ignored `artifacts/premium-refresh`.
