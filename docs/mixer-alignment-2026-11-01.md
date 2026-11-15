# Mixer alignment — 1 November 2026

Installed as **studio-20261101-mixer-alignment** at [192.168.1.63:8080](http://192.168.1.63:8080/#/room). **studio-20261101-premium-console** remains the rollback release.

The Room Control and Mix & Export banks now use matching header, context, level and footer rows. Wrapped descriptions and All Off groups no longer shift their faders. The output master follows the same rows, including when the input bank has a horizontal scrollbar. Its extra tablet adjustment button no longer adds a row; the title opens the full controls.

Base readouts and Edit base share a reserved row above Mute/Solo. Group actions share one row, with a two-line Open inputs label where needed. Action targets remain at least 44px tall. Channel names have a fixed two-line title area and a full-name tooltip.

The desk measures the space above the persistent transport and sizes all rails together. Short desktop layouts omit inline pictures and group/pan details; those remain in the channel-title dialog. The rail retains a minimum usable height, so small or short screens can still require vertical scrolling. The page has enough clearance to bring every bottom action above the transport. Scrolling does not resize rails during a gesture.

The shared `MixingDesk` component observes layout changes, updates one CSS custom property only when its value changes, and cleans up its observer, resize listener and animation frame. It adds no audio state. Fader callbacks, handle dimensions, scales, touch intent, numeric limits, public APIs and storage formats are unchanged. Earlier uncommitted work was preserved.

## Verification

- TypeScript/Vite production build passed, with the existing React Router module-directive warnings.
- All **26 JavaScript tests**, **288 Python/native tests** and **12 synthetic touch checks** passed.
- A final **14-layout simulator matrix** covered Room groups and Mix inputs at 1440×1000, 1440×900, 1024×768, 768×1024, 390×844, 320×640 and 844×390. Rendered rails, readouts and footer positions match across channel strips and the visible master. Bottom actions clear the transport after scrolling where required. No document overflow or action-height failures were found.
- Additional desktop checks covered Room inputs and Mix groups, including retained-base controls and long group names. The focused channel retained its controls. No browser warnings/errors were captured in the final checks.
- **Five installed layout checks** covered Room groups and inputs at desktop size, then inputs at tablet, 320px phone and short landscape sizes. Rail, readout and footer alignment passed; bottom controls can scroll clear of the transport.
- Physical touchscreen gestures, real browser zoom/text enlargement and audio-quality qualification were not repeated for this layout change. The touch fixture uses synthetic events.

## Installation

The user authenticated the protected staging step. Manifest comparison confirmed that only `studio/static/ui/` assets differ from the active premium release. The existing guarded updater activated the release while idle; preparation created a protected state/configuration backup.

Post-installation readback matched **all 126 captured mixer levels**, routing, scenes/scenarios across **seven destinations**, and the member library. All **five** served UI assets match the tested SHA-256 hashes. The ARM engine hash is unchanged. The web, engine and appliance services are active, the transport is idle and zero audio overruns were reported. Production checks used navigation and read operations only.

## Screenshots and evidence

Before:

![Mixer before alignment](assets/mixer-alignment-2026-11-01/before.jpg)

Installed:

![Aligned installed group bank](assets/mixer-alignment-2026-11-01/installed-room-groups-1440.jpg)

![Aligned installed input bank](assets/mixer-alignment-2026-11-01/installed-room-inputs-1440.jpg)

Retained evidence: [simulator geometry](assets/mixer-alignment-2026-11-01/final-layout-checks.json), [installed geometry](assets/mixer-alignment-2026-11-01/installed-layout-checks.json), [touch results](assets/mixer-alignment-2026-11-01/touch-results.txt), [UI-only staging audit](assets/mixer-alignment-2026-11-01/staged-audit.json) and [installation readback](assets/mixer-alignment-2026-11-01/verification.json). Raw captures and release helpers are in ignored `artifacts/mixer-alignment`.
