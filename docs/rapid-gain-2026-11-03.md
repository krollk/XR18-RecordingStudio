# Rapid gain controls — 3 November 2026

Installed **studio-20261103-rapid-gain**, with **studio-20261103-gain-buttons** retained for rollback. Only the browser JavaScript bundle and its HTML entry point changed; CSS, backend, engine, public APIs and persisted data are unchanged.

The original one-second delayed-response reproduction sent ten native coordinate clicks in 434 ms. Mic Gain advanced from 24 to 24.5 dB instead of 29 dB: buttons disabled after the first click and ignored the others. The earlier scaling check used serialized presses and did not cover this case.

Gain buttons now accumulate against a synchronous local target and update the readout immediately. Adjacent unsent changes to the same control coalesce into an absolute value. A single ordered queue sends each request using the last confirmed console snapshot; old acknowledgements cannot rewind a newer local target. Mic and USB remain independent, including when channels share a physical preamp. Slider completion clears its local gesture immediately, so a late acknowledgement cannot clear a subsequent gesture.

Unchanged background reads preserve row references and produce no control-state update. Controls remain in place during reconnect/readback, disabled until verified. Fast saves are quiet; a slow burst gets one progress toast and one completion toast. Errors use a single persistent toast instead of repeated inline strip messages. Phantom power retains confirmation and is never shown as changed before readback.

An uncertain write cancels remaining queued edits, disables adjustment until a fresh read succeeds, and never retries a setter. The readout then reflects the actual console, which may have applied the uncertain request. Disconnect, changed source, identity and epoch invalidate pending intent.

## Verification

- Production TypeScript/Vite build, **34 JavaScript tests**, **370 Python/native tests** and **17 touch fixture checks** passed. Eight new queue tests cover rapid fine/coarse input, clamping and reversal, mixed Mic/USB and shared preamps, stale acknowledgements, unchanged polling, uncertain failures, disconnect and phantom confirmation.
- Native coordinate bursts exercised all eight buttons at **1536×864** and **1536×740** CSS pixels with one-second write responses. Across implementation checks, **190 successful rapid presses** produced the expected immediate targets and settled values. Writes coalesce, so a burst may produce fewer console requests than clicks. The final bundle also passed twenty consecutive USB fine presses, settling at +2.0 dB. Six repeated keyboard slider edits advanced Mic Gain by 3 dB; blur did not add another edit.
- Dialog, button and slider rectangles remained unchanged during the sampled successful bursts, confirmation and the final error/reconciliation flow: **0 CSS pixels of measured movement**. Buttons stayed available during ordinary gain saves. Both laptop dialogs fit without scrolling, and button targets remained at least 44×44 CSS pixels.
- A fixture applied a console write and deliberately lost its HTTP acknowledgement. The browser displayed one error toast, cancelled unsent edits, performed fresh readback and showed the actual applied gain. The request/OSC log contained one setter for that failed burst, with no replay. An earlier error check exposed repeated inline errors; the final bundle repeats the test with stable geometry and a single alert.
- Installed read-only checks at both laptop sizes confirmed the tested bundle, 44px targets, no dialog/page scrolling and focus restoration to the launcher. Browser warning/error logs were empty. All write acceptance used the loopback simulator; no production gain, trim or phantom setters were sent.

The browser reported device pixel ratio 1. These dimensions reproduce the effective layout of 1920×1080 at 125%, including a shorter viewport for browser chrome; physical Windows 125% rasterisation, real touch input and audio-level changes on the hardware were not exercised.

## Installation

The guarded updater activated the release while the recorder was idle with live routing. Served hashes match the tested assets. All **261 captured mixer/routing scalars**, seven destination libraries and member profiles matched afterward. Engine SHA-256 remains `3470d21f3529c83105fa670d39cfbb2f45096a982c9455efb364fc1a981329ae`; the engine is online, reports zero overruns, and all three appliance services are active.

Protected backup: `/var/lib/xr18-appliance/rapid-gain-install-ydslyfvt/state-before.tar.gz`. Reproduction, source patch, queue tests, simulator requests/OSC logs, geometry samples, screenshots and installation audits are retained under `artifacts/rapid-gain-20261103/`.

![Installed gain controls at the shorter scaled laptop viewport](assets/rapid-gain-installed-20261103.jpg)

![Single error toast after an uncertain simulated write](assets/rapid-gain-error-20261103.jpg)
