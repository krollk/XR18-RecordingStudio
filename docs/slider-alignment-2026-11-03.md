# Room slider alignment — 3 November 2026

Installed **studio-20261103-slider-alignment** at [XR18 Studio](http://192.168.1.63:8080/#/room), retaining **studio-20261103-input-gain** for rollback.

The screenshot showed the numeric readouts and ± buttons offset to the left of the fader rails. Metered strips also had narrower controls than the master. Each level-control area now spans the full strip width; its rail, readout, buttons and title share one centreline. Meters occupy a separate position beside the rail. Scale ticks retain their existing half-thumb vertical insets, and the native 44px hit area and 39px handle height are unchanged.

Only the existing shared styles in `frontend/src/style.css` and `frontend/src/ux.css` changed. Fader values, dB mapping, callback/gesture code, gain/phantom controls, backend and native engine are unchanged. Existing uncommitted work, including the input-gain release, was preserved.

## Verification

- Production TypeScript/Vite build, **370 Python/native tests**, **26 JavaScript tests** and **17 synthetic touch/step checks** passed.
- Simulator and installed checks each covered Room groups and inputs at **1536×864, 1536×740, 1024×768, 320×568 and 844×390**: ten layouts per environment. Readout/rail centreline error was **0px** throughout; all visible readouts had equal widths, and rail top positions/heights matched across strips and the master. No document-wide horizontal overflow was found. Laptop rails measured 329px at 1536×864 and 240px at 1536×740 after layout settled.
- The compact gain controls share the same centreline. Mic Gain and USB Trim dialog sliders had equal 160px heights and matching top/bottom positions at desktop and 320px sizes. The new gain controls were retained.
- A real mouse drag on the centred simulator rail moved Input 1 from −10.0 to −3.2 dB. Synthetic checks retained intentional-drag, swipe, cancellation, Off and exactly-once step/commit behaviour. No production level, gain, trim or phantom adjustment was used for verification.
- Long group names, disabled/Off strips, the Restore action, input Base rows and the output master were checked. At the shorter laptop size, scrolling the gain controls brought the full hardware block above the transport. Keyboard/dialog focus remained available. Installed browser warning/error logs were empty.
- The laptop dimensions are CSS-viewport equivalents for the user's 1920×1080 display at 125% scaling, including a shorter viewport for window chrome. Actual OS scaling and a physical touchscreen were not independently tested.

## Installation

The staged-runtime audit confirmed that **only browser assets differ** from the active input-gain release. Backend files and the ARM engine are identical; engine SHA-256 remains `3470d21f3529c83105fa670d39cfbb2f45096a982c9455efb364fc1a981329ae`. The new entry point received a distinct modification timestamp to invalidate the previous HTML cache tag. All served asset hashes match the tested package.

Protected backup: `/var/lib/xr18-appliance/slider-alignment-install-i7aa6h6e/state-before.tar.gz`. Activation used the existing idle-guarded updater. Independent before/after readbacks matched **all 261 captured scalars**: 126 room/master levels, 32 gain/phantom values, 16 USB trims, Main LR source and 86 routing values. Saved libraries across all seven destinations and the member library matched. Final recorder state was idle, with its engine online, live routing and zero reported audio overruns; all three services were active.

Temporary viewport overrides were reset and the owned local simulator/touch servers were stopped. Raw evidence and release helpers are in ignored `artifacts/slider-alignment-20261103/`.

Before:

![Offset rails and controls](assets/slider-alignment-2026-11-03/before-groups.jpg)

Installed:

![Centred Room faders and matched master](assets/slider-alignment-2026-11-03/installed-groups.jpg)

[Installed geometry](assets/slider-alignment-2026-11-03/installed-geometry.json) · [Mixer/asset verification](assets/slider-alignment-2026-11-03/verification.json) · [Staged scope](assets/slider-alignment-2026-11-03/staged-audit.json).
