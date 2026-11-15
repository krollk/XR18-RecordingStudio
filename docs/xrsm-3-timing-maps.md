# Reference timing maps for the revised arrangements

Follow-up: [independent alignment review](xrsm-3-alignment-review.md) narrows the local phase warnings using a second beat/downbeat model and a focused Sympathy stem check. It preserves these anchors and the saved arrangements; the findings below describe the original screening pass.

Published on 14 November 2026 in `studio-20261114-reference-maps`. The four originals were rehashed, decoded and screened against independent spectral-onset measurements. Maps use the **current saved section order and bar counts**, as requested. The earlier source section plan does not override those revisions. Song records were unchanged by map publication.

These are **unverified, audio-screened estimates**, not verified scores. The original model's beat/downbeat candidates are retained rather than silently shifted onto arbitrary nearby transients. Independent onset checks test pulse plausibility; they cannot alone establish bar-one phase or whether a revised boundary is musically a verse or chorus. No full-song human listening verification is claimed.

| Reference | Published beat anchors | Last measured bar boundary |
| --- | ---: | ---: |
| Motorcycle Emptiness | 664 | 354.65 s |
| Sympathy for the Devil | 692 | 357.69 s |
| Whiskey In The Jar | 600 | 271.50 s |
| Hypersonic Missiles | 500 | 230.52 s |

The short lead-ins and endings beyond those boundaries play as audio only. No tail beats are extrapolated. A final isolated detected downbeat is not treated as evidence for an entire final bar. Bar/beat navigation offers only supplied anchors.

## Acoustic checks and limits

`scripts/xrsm3_build_timing_maps.py` decodes each hash-verified original to 12 kHz mono, computes positive log spectral flux using 512-sample windows and 10 ms hops, and selects local onset peaks. It measures each candidate beat/downbeat's distance to the nearest onset and repeats that comparison after quarter-, half- and three-quarter-beat shifts. The 60 ms support window is a declared screening tolerance, not a calibrated accuracy guarantee.

Approximately 62%, 81%, 79% and 62% of the raw candidate beats respectively lie within that screening window. These are **onset-support fractions, not percentages of musically correct beats**. Sympathy's half-beat-shifted control scores higher than its supplied beat phase, reflecting a material phase ambiguity in dense percussion. Its musical phase remains flagged rather than silently changed.

The per-section diagnostics flag weak/competing pulse evidence. All section identities and bar-one assignments remain unverified even when pulse support is stronger. The revised Whiskey arrangement places eight section boundaries away from their earlier timestamp metadata; Sympathy's revised outro is one measured bar earlier. Those differences are called out in the map's section notes. Saved bar counts are preserved.

## App behaviour

The Reference playback panel displays the overall review status, an expandable section-by-section uncertainty list, and audio-only ranges. During playback it displays the current section's caution. Imported maps remain `unverified` and require acknowledgement before starting. Structural edits still invalidate the map association. Unmapped spans clear the musical position rather than displaying a stale beat.

The new `reference-prepare` action validates and builds the cached reference/click WAV while idle, without starting audio or changing XR18 routing. This allows all four playback files to be prepared before use.

Validation reports and portable map JSON are saved under `artifacts/xrsm-3/timing-maps/<audio-sha256>/`. Each map includes recording and arrangement fingerprints. `validation-summary.json` records the method, section metrics, weak anchor times and audio-only ranges. The source analysis evidence is preserved alongside it.

## Verification and publication

- The Pi regression group passed 35 tests, including review persistence, rejection of click anchors inside declared unmapped spans, clearing stale position in gaps and silent cache preparation.
- TypeScript and the frontend production build passed.
- All four maps were imported through the application API and their default reference-plus-click playback WAVs were prepared at 48 kHz without sending audio to the XR18.
- Rollback to `studio-20261114-reference-playback` was exercised with the map files present, then `studio-20261114-reference-maps` was reinstalled. The final app state was idle and saved song records matched the initial snapshot exactly.
- Browser verification confirmed the installed section warnings, revised Whiskey boundary explanations, audio-only ranges and acknowledgement gate. Start reference playback became enabled after acknowledgement; the acknowledgement was then cleared without starting audio.
- Publication, rollback and prepared-file results are recorded in `artifacts/xrsm-3/timing-maps/installation-report.json`.

