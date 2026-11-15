# XRSM-4 studio deployment and verification

Deployed on 14 November 2026 as `studio-20261114-section-bpm-bypass` at https://xr18-soundengineer.local:8443.

The candidate was copied from installed `studio-20261114-library-check-status`, retaining its native engine and all unrelated backend modules. Only the two XRSM-4 Python modules and the rebuilt frontend were overlaid. Installed-module comparisons showed only the intended bypass changes.

Update, rollback to `studio-20261114-library-check-status`, and reactivation passed. The first rollback attempt found extra generated Python bytecode in the old release. No original file was missing or had a changed checksum. The extra cache files were quarantined under `/home/xradmin/xrsm-4/rollback-bytecode`, restoring manifest validity without changing release contents listed in the manifest.

## Physical XR18 checks

The installed app drove the real XR18 USB device. The unsaved synthetic arrangement used 180 BPM default, 120 and 240 BPM overrides, one missing override, a 4/4–3/4–4/4 meter sequence, count-in and a custom cue. Speaker and monitor destinations were muted during digital loopback. Stereo return captures exclude live microphone channels.

- Bypass: every observed section used 180 BPM, including the opening override and count-in.
- Live nudge: a temporary +1 BPM change applied at a bar boundary and carried through subsequent sections.
- Restoration/restart: normal playback restored 120/240/180 BPM and reset the temporary offset.
- The three click captures each provided 26 inter-click intervals; every interval matched its expected tempo within the test's 2 ms tolerance.
- Meter changes and the custom cue remained in the reported musical timeline.
- Spoken-cue preview generated nonzero audio through the physical USB loopback with bypass enabled.
- All four runs reported zero xruns. Reference/bypass combinations were rejected by both preparation and reference-start APIs.
- Aux and USB routing were restored and read back. Saved songs and reference JSON files remained unchanged. The app ended idle without an error.

## Browser checks

Chrome loaded the deployed HTTPS app. The bypass was selectable with reference audio off, persisted after reload, and was disabled during playback. A silent Whiskey playback run showed the playhead progressing from Intro 1 into Verse 1 and the chord display advancing. Selecting reference audio after stopping cleared and disabled bypass. Original browser playback preferences were restored.

Lyric/chord timing across overridden tempos is covered by the implementation's frontend regression tests. The browser check does not establish the musical accuracy of existing real-song lyric or chord annotations, and the muted loopback is not a human listening sign-off.

Evidence: `artifacts/xrsm-4/deployment-report.json`, `hardware-report.json`, `routing-before.json`, and `bypass.wav`, `nudge.wav`, `restored.wav`, `preview.wav`. Reproduction scripts: `scripts/xrsm4_deploy.py` and `scripts/xrsm4_verify_hardware.py`. Existing implementation verification: 42 Python/native tests, 31 frontend tests, TypeScript compilation and production build passed.
