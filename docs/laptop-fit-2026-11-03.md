# Room Inputs fit at laptop scaling — 3 November 2026

Installed **studio-20261103-laptop-fit-final**. Room Inputs fit at 1536×864 CSS pixels, the full-screen equivalent of a 1920×1080 display at 125% scaling. The user chose to keep the mic-gain sliders visible and accept shorter faders.

The gain readout now opens the existing Mic Gain/USB Trim dialog, with the confirmed 48 V control beside it and the inline gain slider below. This replaces a separate Both gains button and duplicate input/source caption. Linked pairs use two labelled gain panels side by side in a wider strip. Record and Soundcheck retain their existing gain layout.

Base readouts use a smaller row; the row expands when Edit base needs a 44px target. Fader spacing is tighter, and Room Inputs use the remaining measured height rather than forcing 240px rails into a window that cannot accommodate them. Main LR keeps matching rows. Desktop workspace padding no longer reserves transport space a second time, removing page overflow and focus-restoration scroll shifts. Phone and very short window layouts keep the existing scrolling fallback. Horizontal banking remains available for channels outside the visible bank.

## Verification

- Production TypeScript/Vite build passed. The existing React Router directive warnings remain.
- 370 Python/native tests, 26 JavaScript tests and 17 touch/step checks passed.
- Eleven initial simulator geometry cases covered single inputs, Off groups and linked pairs across desktop, tablet, 320px phone and short landscape sizes. The compact controls kept targets at least 44×44 CSS pixels.
- The final page-padding correction passed five strict geometry cases: linked simulator inputs at 1536×864 and 1536×740, and installed inputs at 1536×864, 1536×740 and 1920×1080. Requested dimensions were checked against the actual browser viewport.
- In those final cases, both mixer and document scroll heights equalled their client heights. All controls were visible without vertical scrolling, fader/readout centreline error was 0px, and complete strip borders and fader heights matched across inputs and Main LR. Transport clearance was just over 17px.
- With an Off group and its Edit base action present, rails measured 251px at 1536×864, 127px at 1536×740 and 467px at 1920×1080. Without that extra action, the simulator used 267px rails at 1536×864. Remaining space is assigned to the rails automatically.
- Simulator acceptance checked mic gain +24.0 → +24.5 → +24.0 dB, phantom confirmation and cancellation, full gain dialog access, restored keyboard focus, native upward fader dragging −10.0 → −5.2 dB, and numeric restoration to −10.0 dB. No production audio controls were operated.
- Installed dialog closure restored focus to the gain readout with document scroll remaining 0px. Browser warning/error logs were empty.
- React review retained existing gain draft/commit handlers and confirmation guards. The interactive gain readout uses a div container rather than nesting a button inside an input label. Existing gain layout remains the default outside Room strips.

## Installation record

The guarded updater first installed the compact controls as **studio-20261103-laptop-fit**, then installed the final page-padding correction as **studio-20261103-laptop-fit-final**. The previous release is retained for rollback. Both manifest audits confirmed browser-assets-only changes; the engine hash remains `3470d21f3529c83105fa670d39cfbb2f45096a982c9455efb364fc1a981329ae`.

All 261 captured mixer/routing scalars, the saved libraries for seven destinations, and member profiles matched before/after both updates and after the final browser checks. Served asset hashes match the tested package. The final state was idle with an online engine, live routing, zero reported overruns and all three services active.

Protected backups:

- `/var/lib/xr18-appliance/laptop-fit-install-c0gnj9kk/state-before.tar.gz`
- `/var/lib/xr18-appliance/laptop-fit-final-install-2zo0_dps/state-before.tar.gz`

Evidence is under `artifacts/laptop-fit-20261103/` and `artifacts/laptop-fit-final-20261103/`, including geometry, an audit script, manifests, settings comparisons and touch output. The browser tests reproduce CSS viewport dimensions; the physical laptop and real touch hardware were not exercised. Browser chrome can reduce the available height, so the shorter 1536×740 viewport was checked too.

Before, at 1536×864:

![Previous controls extend beyond the mixer frame](assets/laptop-fit-before-20261103.jpg)

Installed, at 1536×864, with mic gain visible and no vertical scrolling:

![Installed compact gain controls and adaptive faders](assets/laptop-fit-installed-20261103.jpg)

Installed, at 1536×740:

![Shorter laptop window still fits all input controls](assets/laptop-fit-short-installed-20261103.jpg)
