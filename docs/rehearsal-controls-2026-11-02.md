# Rehearsal mixer controls — 2 November 2026

Installed as **studio-20261102-rehearsal-controls** at [192.168.1.63:8080](http://192.168.1.63:8080/#/room). **studio-20261101-mixer-alignment** is retained for rollback. Refresh an already open browser tab to load the new assets.

## Changes

- Room Control has one compact desktop toolbar. The embedded Soundcheck panel is removed; Soundcheck remains in the main navigation. Member-number and Highest labels no longer take up strip space. The output destination is selected in the toolbar.
- A group title opens its input bank directly. The filtered input controls stay in the toolbar, so drilling into a group does not add another row above the rails on a wide laptop.
- Every fader has **+0.1 / +1.0 dB** above its rail and **−0.1 / −1.0 dB** below it. Each click commits once. Numeric entry, keyboard control, Off handling, fader scales, handle size and touch-intent rules remain available.
- Rails use the available height without the former 250px ceiling and never shrink below **240px**. Smaller screens can scroll vertically; horizontal swipes still leave levels alone. Base and action rows remain aligned with the output master.
- Opening a Room input title exposes its mic preamp gain and 48V state. A linked input strip shows each physical preamp separately. Line inputs 17/18 have no mic preamp controls. Hardware settings are shared by all mixes and raw recordings; scenes and group adjustments do not save or recall them.
- Gain uses the XR18's −12 to +60 dB range in 0.5 dB steps. The physical input is resolved from the channel's current analogue source, rather than assumed to match its channel number. Switching 48V requires a separate confirmation naming the physical input. The protocol range is supported by the [manufacturer's manual](https://cdn-media.empowertribe.com/ffe0de45e14541f797928d639a8933b2/M_BE_0605-AAA_X-AIR_EN.pdf); OSC addressing and conversion were checked against the [X AIR API implementation](https://raw.githubusercontent.com/onyx-and-iris/xair-api-python/dev/xair_api/headamp.py) and read-only responses from all 16 real preamps.

The new hardware endpoint checks console identity, connection epoch, source mapping and previously read gain/48V values before writing. USB-source channels and routing/maintenance transactions block edits. One explicit OSC write is followed by readback; uncertain writes are never replayed or automatically reversed. Phantom uses an OSC integer. A stale browser or another operator's change requires a fresh read.

## Verification

- Production TypeScript/Vite build passed, with the existing React Router module-directive warnings.
- **324 Python/native tests** and **26 JavaScript tests** passed. The new backend cases cover remapped inputs, range/step validation, integer phantom encoding, confirmation, stale settings, console replacement, routing changes, maintenance/USB transactions, malformed replies and failed readback without retry.
- **17 synthetic touch/step checks** passed, including all four new buttons, disabled controls, exactly one commit, horizontal/diagonal swipes, deliberate dragging, Off and pan touch intent.
- An **11-layout matrix** checked Room groups and Mix inputs across desktop, tablet, phone and short landscape, including 320px width. Visible tracks, readouts, step rows and footers align; rails retain at least 240px. Bottom actions can scroll above the transport. Additional Room input checks included seven retained-base editors and found no visible control smaller than 44px.
- At **1536×864 CSS pixels**, the full-screen equivalent of 1920×1080 at 125% scaling, the Room group rails increased from **177px to 329px**. At **1536×740**, allowing for window chrome, they remain 240px and the group footer clears the transport before scrolling. These are viewport equivalents, not a physical test of the user's Windows display scaling.
- A real mouse drag in the isolated simulator moved Input 1 from −9.1 to −1.2 dB. New +1.0/−0.1 controls committed the expected changes. Group access needed one click. Mic gain was changed to 25.5 dB, and 48V was enabled and disabled with confirmed readback, in the simulator only.
- Mic gain and 48V confirmation were inspected at desktop and 320px phone sizes. All seven workspaces loaded without document overflow or visible alerts. No browser warnings/errors were captured in the final simulator check.
- **Seven installed layout checks** passed for Room groups and inputs at laptop, tablet, phone and short landscape sizes. Rails, readouts, step rows and footers align. The 1536×740 group layout retains a 240px rail and 15px between its footer controls and the transport before scrolling. Installed mic settings were read successfully; the 48V confirmation was opened and cancelled. No production gain, phantom or level edits were used for verification.
- Disconnecting the simulator closed the input dialog and removed hardware controls. After restart, opening the input read a fresh 24 dB gain and enabled controls again. No hardware edit was replayed.
- Physical touchscreen feel, actual laptop display scaling, real preamp gain changes and phantom voltage switching remain unverified. Production acceptance must not toggle connected microphones just to test the UI.

## Installation

The two existing backend files matched the active Pi baseline exactly before editing. The release overlays only the browser assets and `studio/preamp.py`, `studio/service.py` and `studio/room_transport.py` onto the active Pi package. The native ARM engine is retained. Staged Python imports and the exact release-diff audit passed. Existing uncommitted work was preserved.

Activation used the existing idle-guarded updater. The protected state/configuration backup is `/var/lib/xr18-appliance/rehearsal-controls-install-s5_buog_/state-before.tar.gz` on the Pi.

Independent post-installation readback matched **all 158 controls**: all 126 room/master levels plus 16 mic gains and 16 phantom switches. Routing, saved scenes/scenarios for all seven destinations and the member library are identical. All five served browser assets match the tested SHA-256 hashes. The engine hash is unchanged; web, engine and appliance services are active, transport is idle and zero audio overruns were reported. The service's loaded-take cache is empty; the browser's session/take selection remains available.

## Screenshots

Before, at 1536×864:

![Previous laptop mixer](assets/rehearsal-controls-2026-11-02/before-laptop.jpg)

Installed Pi, at the same viewport:

![Larger installed rehearsal faders](assets/rehearsal-controls-2026-11-02/installed-laptop.jpg)

![Installed input hardware controls on a phone](assets/rehearsal-controls-2026-11-02/installed-input-hardware-phone.jpg)

Retained evidence: [installed readback](assets/rehearsal-controls-2026-11-02/verification.json), [release-scope audit](assets/rehearsal-controls-2026-11-02/staged-audit.json), [installed geometry](assets/rehearsal-controls-2026-11-02/installed-responsive.json), [simulator geometry](assets/rehearsal-controls-2026-11-02/responsive.json) and [touch/step checks](assets/rehearsal-controls-2026-11-02/touch-results.txt). Raw captures and release helpers are in ignored `artifacts/rehearsal-20261102`.
