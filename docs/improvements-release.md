# Studio improvements release

## Included

- Soundcheck section pads, active section indication, previous/next buttons, shortcuts 1–9 and [ / ], and Space for transport when focus is outside editing controls.
- Zoom and timeline pan, loop selection by dragging a waveform, draggable marker boundaries, millisecond time fields and fine nudges. Section editing can be collapsed.
- Recording time estimate after reserve, native peak hold and near-full-scale sample indicators, USB/console/drive status, Pi temperature and power status where supported.
- Optional 3/5/10/20 ms loop boundary and seek fades. Off is the default. Original files and relative channel timing are retained.
- Pre-playback review, recorded versus current console names, and selected live microphones. Aux inputs 17–18 stay paired. Live source assignments come from the verified saved routing; Return Live restores all saved input assignments.
- Deletion moves sessions/takes into `.xr18-trash` on the recording drive. Restore refuses existing destinations. Permanent deletion requires another confirmation; interrupted cleanup is retried on startup.
- Incomplete recording inspection and recovery into a new numbered take. Recovery copies only reliably described PCM data, aligns all tracks to the shortest usable length, and preserves the original and any earlier successful take.
- Search across sessions, take names, notes and tags; favourites; named ordered playlists. Opening a playlist item never starts audio. Renaming a folder updates playlist references; deleted entries show as unavailable until restored.
- Setup diagnostics, idle-only shutdown/eject and prepared local release installation/rollback. Rendering, downloads, active transport and unrestored soundcheck routing block maintenance.

## Preparing future updates

Build the UI locally and native engine on the Pi. From the release source directory:

```sh
sudo python3 deploy/manage-releases.py stage --source "$PWD" --id release-unique-name --label "Release description"
```

The administrator prepares root-owned release files and a checksum manifest. Choose the prepared release in Setup. The app verifies checksums, switches a single release pointer, restarts, and checks that the engine/web service become ready. Failed activation restores the previous release. A durable pending-update record allows recovery after an interrupted update. This is an offline release mechanism; it does not download packages or accept browser uploads.

The one-time migration command is `sudo python3 deploy/manage-releases.py install`. It preserves the previous installed release, service units and configuration. Initial activation uses `sudo python3 deploy/manage-releases.py activate RELEASE_ID` while idle and with live routing restored.

## Practical limits

- Recovery does not reconstruct an unknown or unusable WAV format header. Those attempts remain available for manual recovery. It does not infer uncheckpointed audio beyond a reliable data length.
- Trash uses drive capacity until permanently emptied. External Windows share changes are outside the app's transaction controls.
- Fades can change the attack of sounds around a boundary. They are optional; audible quality should be judged on the actual material.
- Names are a comparison aid, not proof of a physical microphone patch or matched analogue preamp gain.
- Eject stops sharing and briefly restarts the web service to release its private drive mount, then unmounts the drive. Wait for the reconnected app's success message before unplugging. After reconnecting an ejected drive, restart the Pi to mount it again.
- Shutdown and actual drive removal are not exercised during ordinary live verification. Long-duration recording qualification remains separate from short functional tests.

## Review and verification

Verification results are recorded in `verification.md` after deployment. Automated checks cover recording regressions, trash/restore conflicts, guarded purge, aligned recovery, playlist renames, live-input routing/resume/Return Live, transition mathematics, command cancellation and update rollback.

The review also addressed browser sockets delaying service shutdown, maintenance requests continuing after client disconnection, partial Trash cleanup, and the host mount namespace required for safe eject. The WebSocket shutdown hook follows the [aiohttp graceful shutdown guidance](https://docs.aiohttp.org/en/stable/web_advanced.html#graceful-shutdown). Recorder services retain their filesystem restrictions; only the narrowly scoped local maintenance helper performs the host unmount.

Prepared releases are immutable. Administrator diagnostics that import their modules must use `python -B` or set `PYTHONDONTWRITEBYTECODE=1` so they do not add bytecode files that invalidate the checksum manifest.

## Additional improvements, in suggested order

1. **Verified backup to a second drive or NAS.** Copy completed takes while idle, compare checksums, record the last verified backup, and offer a restore rehearsal. Trash protects against accidental deletion but remains on the same physical drive.
2. **Undo and edit conflict handling.** Version markers, notes and playlists so another connected browser cannot silently replace newer edits; add a visible undo history.
3. **A soundcheck checklist for each show.** Track which sections have been checked, save engineer notes per instrument, and resume the checklist at the next rehearsal. Keep progression explicit so it never starts unexpected playback.
4. **Measured audible transition testing.** Assess clicks and transient changes on real drum material and add low-level loopback capture measurements. Run the deferred two-hour recording acceptance test only when the user is ready.
5. **Large-library indexing and tablet refinement.** Page search results, cache take summaries by modification time, improve touch handle spacing and add per-user display preferences after testing on the actual tablets used.

These are follow-on proposals, not features included in this release.
