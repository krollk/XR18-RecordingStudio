# Room input sizing — 3 November 2026

The input bank had been reserving space for the faders and Base row, but not the inline Mic Gain/USB Trim and 48 V controls underneath. Those panels extended the input strip borders beyond Main LR and behind the transport.

The mixer now measures the natural height of those panels, reserves the same tools row in every strip (including Main LR), and subtracts that row from the available fader height. Linked inputs reserve space for both hardware panels. Room gain actions sit side by side with interaction targets of at least 44 × 44 CSS pixels.

When at least 480 CSS pixels of mixer space are available, the whole mixer scrolls vertically inside a frame above the persistent transport. The input bank and master move together. Faders retain their 240px minimum height. Smaller phone/landscape layouts use the existing page scroll and transport padding. The frame supports keyboard scrolling and has an accessible region label.

## Verification

- TypeScript/Vite production build passed. Existing React Router directive warnings remain.
- 370 Python/native tests, 26 JavaScript tests and 17 touch/step checks passed.
- Eighteen captured simulator cases covered Inputs/Groups at 1920×1080, 1536×1143, 1536×864, 1536×740, 1024×768, 320×568 and 844×390, plus linked inputs, filtered inputs and bottom-of-scroll states. Not every mode was repeated at every size.
- Complete strip border heights, fader heights and footer rows matched across the bank and master. Fader/readout centreline error was 0px. Contained frames had at least 16px transport clearance. Bottom gain actions were reachable above transport after scrolling; no document width overflow was found.
- Linked panels measured 354px; filtering to a single-input group recalculated the shared row to 173px. A representative full gain dialog retained separate Mic Gain, USB Trim and 48 V controls.
- Native mouse dragging changed the isolated simulator fader from −10.0 to −4.4 dB and the numeric field restored −10.0 dB. The +0.1 step changed −10.0 to −9.9 dB and the reverse step restored it. Browser warning/error logs were empty.
- React review: the effect cleans up both observers, the resize listener and its scheduled animation frame. Layout changes use element refs and CSS properties; no audio state or API contracts changed. Natural content is observed separately from the shared fixed-height row to avoid a measurement loop.

Artifacts, raw geometry, the geometry audit, touch output and the exact four-source-file patch are in `artifacts/input-sizing-20261103/`.

## Installation

Installed **studio-20261103-input-sizing** through the application's idle-guarded updater, retaining **studio-20261103-slider-alignment** for rollback. A fresh baseline captured 261 mixer/routing scalars, all seven destination libraries and one member profile immediately before activation.

The release-manifest audit confirmed that only files under `studio/static/ui/` changed. The active backend and engine were preserved; the engine SHA-256 remains `3470d21f3529c83105fa670d39cfbb2f45096a982c9455efb364fc1a981329ae`. Protected backup: `/var/lib/xr18-appliance/input-sizing-install-uic0cs32/state-before.tar.gz`.

All 261 captured mixer/routing scalars and saved libraries matched after activation and again after browser checks. Every served browser asset hash matches the tested package. The final recorder state was idle, with live routing, an online engine, no recorder/storage/engine errors and zero reported overruns. The web, engine and appliance services were all active.

Eleven installed geometry cases covered the tall Groups view, Inputs at all seven tested sizes, and bottom-of-scroll laptop, phone and landscape states. Full input/master strip heights and fader heights matched, axes remained centred and contained frames cleared transport by at least 16px. The phone's compact master layout was retained. The gain dialog showed both gains and 48 V, and closing it restored focus to its launcher. Browser warning/error logs were empty. The browser initially retained the previous cached app shell; a reload selected `index-BLWpe2RP.js`, after which all installed checks used the new assets.

## Screenshots and limits

User's before image:

![Input controls extend below the transport](assets/input-sizing-before-20261103.png)

Simulator after, at 1536×1143 CSS pixels. The gain panels fit within matching input/master strip borders above the transport:

![Matching input and Main LR sizing in the isolated simulator](assets/input-sizing-simulator-20261103.jpg)

Installed Room Inputs at the same size:

![Installed inputs and Main LR have matching complete strip heights](assets/input-sizing-installed-20261103.jpg)

Installed 1536×864 view after scrolling inside the mixer to the lower controls:

![Installed lower gain actions clear the transport](assets/input-sizing-laptop-bottom-20261103.jpg)

Browser viewport testing reproduces the effective CSS dimensions of 1920×1080 at 125% scaling. Physical laptop display scaling and real touch hardware were not exercised. This visual change was tested with synthetic audio and a fake console; production playback, recording, gains, phantom power and faders were not operated.
