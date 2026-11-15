# Mic Gain and USB Trim step buttons — 3 November 2026

Installed **studio-20261103-gain-buttons**, retaining **studio-20261103-gain-toast** for rollback.

The expanded **Gain & 48 V** controls now place positive fine/coarse buttons above each slider and negative buttons below it. USB Trim uses ±0.1/±1.0 dB; Mic Gain uses ±0.5/±1.0 dB because the hardware minimum is 0.5 dB, as specified in the [XR18 manual's block diagram, page 43](https://www.manualowl.com/m/Behringer/XR18/Manual/490796?page=43). The existing API already enforces those step sizes.

The user confirmed dialog-only placement to preserve the laptop layout. The full controls are available by opening an input's gain readout. Compact inline gain sliders keep their existing height.

Buttons send one explicit, guarded edit using the current input snapshot. They disable while saving, for unavailable inputs, and at the applicable end stop. Coarse moves clamp to the valid range. The existing readback, source checks, toast feedback and phantom confirmation remain in place. The expanded container is a div so its buttons are not nested inside an input label.

## Verification

- Production TypeScript/Vite build, 370 Python/native tests, 26 JavaScript tests and 17 touch/step fixture checks passed.
- All eight new buttons were exercised against an isolated console. Its raw write log confirmed exactly one correct write per click; an eight-button round trip restored both starting values and left every other gain/trim/phantom value unchanged.
- Keyboard activation, upper/lower limits and clamped coarse steps were also verified. The complete 18-write sequence matched the expected parameter addresses and values. Both fine/coarse controls disabled at −12/+60 dB for Mic Gain and −18/+18 dB for USB Trim. All eight buttons were observed disabled during an in-flight save.
- Five simulator layouts covered 1536×864, 1536×740, 1024×768, 320×568 and 844×390. Three installed read-only layouts repeated the two laptop sizes and 320px phone size. All eight targets were at least 44×44 CSS pixels, sliders retained 160px height and no horizontal dialog overflow was found. The complete dialog fit without vertical scrolling at both laptop sizes; phone and short-landscape views use the existing internal scroll area with a visible footer.
- Installed gain-dialog closure restored focus to its launcher. The compact Room view retained 251px rails, document height 864px at 1536×864 and no vertical overflow. Browser warning/error logs were empty.
- No live gain, USB Trim or phantom setters were sent. Production inspection used navigation and read-only settings checks; all write acceptance used the isolated simulator.

Manifest audits confirmed browser-assets-only changes. Served assets match the tested hashes; backend and engine are unchanged. All 261 captured mixer/routing scalars, saved libraries and member profiles matched after installation and browser checks. The final recorder state was idle with live routing, an online engine, zero reported overruns and all three services active.

Protected backup: `/var/lib/xr18-appliance/gain-buttons-install-vpfthqum/state-before.tar.gz`. Raw write logs, button results, layout audits, screenshots, the exact two-source-file patch and installation evidence are under `artifacts/gain-buttons-20261103/`. Physical laptop scaling and real touch hardware were not exercised.

## Targeted scaling and layout-stability check

A further check used the installed assets unchanged, at 1536×864 CSS pixels (1920×1080 divided by 125%) and the shorter 1536×740 viewport. The browser reported device pixel ratio 1, so this verifies the effective layout dimensions rather than physical 125% display rasterisation.

All eight buttons were pressed once at each size, with simulator write responses delayed by one second. Sixteen presses produced sixteen correct console writes. Four samples during each save verified that all eight buttons were disabled while awaiting confirmation. Across those 64 pending samples, the dialog, panels, button rows, sliders, underlying mixer strips and page scroll position matched the pre-press measurements exactly: **0 CSS pixels of measured movement**. Confirmed states and toast expiry also left the layout unchanged. Both input controls returned to their starting values after each eight-button round trip.

The installed dialog was inspected read-only at both sizes: all eight targets remained at least 44px, both dialogs fit without scrolling and closing restored focus. Served asset hashes matched the simulator's tested release; browser warning/error logs were empty. All 261 captured production mixer/routing scalars matched before and after inspection. No live gain buttons were pressed, no product code changes were needed, and no release was installed during this check. Evidence is under `artifacts/gain-button-scaling-20261103/`.

![Gain-button save with stable layout at the scaled laptop viewport](assets/gain-buttons-scaled-saving-20261103.jpg)

![Installed gain controls with fine and coarse buttons](assets/gain-buttons-installed-20261103.jpg)
