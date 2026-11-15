# Final combined checks and isolated recovery — 14 November 2026

Installed release: `studio-20261114-library-check-status`. Production arrangements, saved alignment and listener approvals were not edited. Final comparison of all 27 inventoried song/reference files matched their pre-recovery hashes. Final transport idle, engine online.

## Playback

Whiskey and Sympathy each passed four-bar count-in, pause/resume during count-in, entry into the first section, four early/middle/backward/late seek cycles, live reference/click/voice option changes, reference toggles and unsaved nudge/revert. No xruns were reported. The real-song runs used effectively silent gains: these validate transport/control behaviour, not audible balance or musical alignment.

Browser checks on the installed release opened each song's Lyrics and alignment through the library icons without restarting its reference run. Whiskey's paused seek to Verse 1 followed by Resume highlighted its first timed line; cursor progress continued and the fixed Pause/Stop controls remained visible while scrolled. Untimed lyrics remained flagged. Sympathy remained in the same reference run across icon navigation and page reload. This is not a complete lyrical timing review or a fresh full-duration waveform capture.

After stopping the test run, the web service was restarted. Saved songs, alignment, verification state and anchors reloaded identically for Whiskey and Sympathy. All inventoried source file hashes still matched. No Save song or Save alignment write was made to production data during these checks.

## Recovery

The actual deployed `Backups.inventory` selected 27 song/reference files. `Backups.copy_file` copied and independently hashed every file into a test snapshot, then copied them into a separate restored recording tree. The restored files matched the snapshot, all four original audio hashes matched their identities, and the deployed reference-store code reloaded the same maps, offsets/BPM and listener approvals without access to a source cache.

For each restored reference only, temporarily renaming its audio caused missing-asset status and an explicit 404 on retain; no other recording was substituted. Returning the same audio restored retained status. Production files were untouched.

This is an actual file-copy/manual recovery rehearsal, not a test of a configured external backup destination or the app's recording-take restore button. Backup settings remain unconfigured. The test snapshot is on the Pi system card, so it is not disaster-recovery protection. A separate drive/NAS and a create/verify/recovery rehearsal on that destination are still required for operational backup acceptance.

Manual reference recovery procedure: stop playback and the web service; preserve the current library; validate every snapshot file against its recorded SHA-256; restore `.songs.json`, applicable history and the complete `.song-references/<audio hash>/` folders together into an isolated recording tree first; check reference identities, maps, alignments and verification state with the app; only then plan a production recovery. Derived PCM can be regenerated. Do not replace a newer live library with this test snapshot.

## Listener approval still outstanding

Whiskey: 13/13 sections approved by the user, retained unchanged. No repeat approval requested for unchanged sections. Acoustic analysis uncertainties remain distinct from that listener acceptance. Its lyrics are only partly timed (20/32 lines shown by the UI).

Sympathy: 0/12 sections approved. Listen through and check sections, with particular attention to the disputed approximately 93–116 seconds in Verse 2/Chorus 2 and the audio-only ending. Motorcycle Emptiness: 0/16; Hypersonic Missiles: 0/6. These counts came from the restored live-data snapshot, not inferred approvals.

Evidence: `artifacts/xrsm-3/final-acceptance/real-song-transport-report.json`, `recovery-report.json`, `restart-preservation-report.json`. Reproduction: `scripts/xrsm3_final_transport_check.py`, `scripts/xrsm3_recovery_check.py`. Browser observations are recorded above; no saved screenshot artifact is claimed.
