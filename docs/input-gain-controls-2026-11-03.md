# Input gain and phantom controls — 3 November 2026

Installed as **studio-20261103-input-gain** on [XR18 Studio](http://192.168.1.63:8080/#/record).
The previous **studio-20261102-main-lr-export** release remains available for rollback.

Each input has its own gain control in Record and the Room Control input bank.
Soundcheck also has an **Input gain & 48 V** section. The inline slider follows
the channel's source selection on the XR18: Mic Gain for analog/recording and
USB Trim for USB playback. **Both gains…** opens that input's independent
Mic Gain and USB Trim sliders. Opening another input never retargets an existing
edit. Stereo-linked strips retain separate controls for both channels.

Mic Gain uses −12 to +60 dB in 0.5 dB steps; USB Trim uses −18 to +18 dB in
0.1 dB steps. Mic Gain and 48 V follow the Analog Input selected in X-Air-Edit.
USB Trim belongs to the channel and its selected USB return. Both gains remain
independently adjustable in either source mode. Channels selecting the same
physical socket share its preamp gain and phantom power, as on the mixer.
Sources without a mic preamp retain USB Trim but disable Mic Gain and 48 V.

Both sliders initialize from the current mixer settings. A shared provider reads
the 16 inputs together, polls every 2.5 seconds while visible, and makes no
initialization or reconnection writes. Slider release or keyboard completion
sends one explicit parameter change; it is not connected to room group levels,
saved scenes or recording selection. Phantom changes in either direction need
confirmation naming the channel and physical socket.

The existing `input-settings` API gains `action: get-all` and `action: usb-trim`.
Snapshots now include the analog source, USB return and USB trim. Edits use the
existing console identity, connection epoch, mixer I/O locks, fresh source/state
checks and readback verification. No setter is retried or automatically undone
after an uncertain result. The native recording/playback engine is unchanged.

## Verification and installation

- The production TypeScript/Vite build passed. The existing React Router
  module-directive warnings remain informational.
- All **370 Python/native regressions** and **26 JavaScript tests** passed locally.
- **99 focused preamp, HTTP and Room Control tests passed on the Pi**, using fake
  consoles in an isolated source copy and test dependency directory.
- The simulator confirmed independent Mic Gain/USB Trim edits, source-dependent
  inline controls, initialization and the physical-input phantom confirmation.
- Protected staging verified that only `studio/preamp.py` and browser assets
  changed. The existing guarded updater activated the release while the recorder
  was idle in recording routing. Configuration/state backup:
  `/var/lib/xr18-appliance/input-gain-install-kw3mepur/state-before.tar.gz`.
- All installed release file hashes match. All **261 captured mixer scalars**
  match the pre-activation read: 126 room levels/masters, 32 gain/phantom values,
  16 USB trims, Main LR source and 86 routing values. All 16 API input snapshots
  match raw mixer readbacks.
- Ten post-installation samples showed the engine and console online, 16 input
  settings available and zero reported audio overruns. Engine, web and appliance
  services are active. These were idle/read-only hardware checks; no physical
  gain, trim or phantom setter was sent and no recording was started.
- The normal browser URL loads the new asset bundle, with no captured browser
  warnings/errors. Its entry-point timestamp was corrected to invalidate the
  previous HTML cache tag; file contents and release hashes were unchanged.

The read-before-write checks cannot eliminate a race with another OSC controller;
UDP has no atomic compare-and-swap. Readback confirms a reported phantom setting,
not a measurement of voltage at the connector.

![Installed gain controls](assets/input-gain-2026-11-03/installed.jpg)

[Installed verification](assets/input-gain-2026-11-03/verification.json) ·
[Staging and backup](assets/input-gain-2026-11-03/staged.json).
The package and raw before/after evidence are retained in ignored
`artifacts/input-gain-20261103/`. Existing uncommitted Studio work was preserved.
