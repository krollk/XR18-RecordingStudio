# XRSM-23 — Song version history and chord keyboard flow

Press Enter in Chord Symbol to return keyboard focus to the waveform and keep the symbol in the timeline draft. The lane still saves only when accepted. Each successful lane save adds one minor revision; accepting both lanes adds one minor that names both. Leaving an edited song by Back to Songs, browser Back or another studio screen offers a major revision, even after all edits were saved. Closing the waveform or Song Details leaves the visit open. Pending waveform and alignment edits can be saved through their own controls before taking a major checkpoint. Closing without a major asks before discarding pending edits; existing minor revisions stay available.

Version history previews a checkpoint's BPM, section count, lane approvals and available reference data. A restore first records the current saved state as a recovery checkpoint, then makes the selected version current and records the restore. Reference timing goes into a new workspace for that song; other songs continue using their existing settings and the same retained recording. With missing or unverifiable audio, the user must explicitly confirm a song-only restore. Saving a major checkpoint without changing the song does not move the library Undo cursor.

On first use of Version history or on the next song save, the app archives distinct per-song snapshots from the old library journal (including surviving redo entries) and any protected journal copies. These are marked **Legacy**: the old journal did not capture beat maps, alignment or listener checks. A legacy preview lists only currently available compatible timing data. Later snapshots carry their own timing data. Restoring listener checks preserves the earlier sign-off; it does not perform a new musical check.

The song library journal commits the new library state and archive heads together. Immutable checkpoint files and deduplicated reference sidecars are written before those heads are published. An interrupted save can leave unreferenced files, but the app will not list them as revisions. The backup inventory includes the journal, `.song-versions`, retained reference audio, and private reference workspaces. To recover the archive after a drive failure, restore these together from the same verified backup. The backup UI's existing take-restore action restores individual recordings only. Rolling back the application leaves the songs and archive files on disk; older versions will not read a restored song's private timing workspace. Avoid song writes on the older application and keep the full backup until the version-aware release is active again.

## Lonely Boy

The protected copy of the Pi journal includes legacy entry `4dc19735` (167 BPM) with all eight chord lanes and all eight lyric lanes approved. On a disposable copy, saving 166 BPM and then saving 167 BPM again left zero repaired positions. Preview and restore of `4dc19735` brought back all sixteen approvals and 116 saved positions. A compatible beat map and saved alignment were available at the time of the check; no compatible checks by ear were available for that legacy preview. The retained recording's checksum was checked on the Pi; production audio was not copied or played. A second restore reselected the independent newer state from the automatic recovery checkpoint and matched its saved song fields.

The protected journal is on the Pi, separate from the live bounded undo list. Use **Lonely Boy → Version history → Legacy · 167 BPM · `4dc19735`** to preview it before deciding whether to restore it.

## Validation

- 100 Linux tests passed across song editing, revisions, waveform saves, reference storage, and journal durability. They cover BPM recovery, legacy import, history after Undo pruning, restart persistence, stale and interrupted writes, archive deduplication, missing audio, isolation between songs sharing one recording and backup inventory.
- Chromium checks use disposable fixtures. The waveform retains its draft on Enter and keeps the editor in place after saving. Songs uses one catalog request for the list and one song request for the first open. The close workflow covers saved and unsaved edits, cancelling, browser Back and another screen, and a failed checkpoint after the draft was saved.
- The React production build succeeds. Gzipping the previous and new built assets with the same tool showed about 18 KiB more common JavaScript for route blocking and about 2 KiB more in the Songs bundle. No Pi page timings or production playback claims are made for this change.

## Pi deployment and installed verification

Installed `studio-20261116-song-versions` from [2dbf06b](https://github.com/krollk/XR18-RecordingStudio/commit/2dbf06b5bb8355a3a08e3e1ad7aea5c1f68dcb01) using the guarded updater while the recorder was idle. The patch checksum matched, every served UI asset matched its release manifest, and the native engine binary was unchanged. The web, engine, and appliance socket were active, with the recorder idle and the engine online. The previous release, `studio-20261116-chord-focus`, is present and its manifest was verified as the rollback target. A rollback was not exercised.

In Chromium on the installed HTTPS build, pressing Enter while editing Chord Symbol returned focus to the waveform with a visible focus indicator, kept the typed symbol in the draft, and did not save. This passed both after selecting an existing placed chord and after adding a chord at the playhead on a disposable copy served by the installed Pi code.

In the live Songs page, `4dc19735` was listed and selectable under Lonely Boy at 167 BPM. Its preview showed eight chord approvals, eight lyric approvals, retained audio, and a compatible beat map and saved alignment. No restore was submitted. A private pre-deployment copy was retained. The live song library stayed byte-for-byte identical, and the Undo entries, cursor, revision, saved reference sidecars, timing review files and protected journal were unchanged. Opening Version history imported the archive and added its index to the existing journal, as designed.

## Lonely Boy live restore

On 16 November 2026 at 22:11 UTC, restored legacy checkpoint `4dc19735` at 167 BPM through the installed song history API. The active song and the saved copy agreed. All eight chord lanes and eight lyric lanes retained their approvals, and the song contained 116 repaired positions. The retained recording had a compatible beat map and saved alignment in the song's private reference workspace.

Version history recorded the restore as `0f826976`. The selectable recovery checkpoint `7d1439c1`, labelled **Before restore**, matched every field of the preceding saved song. The other saved songs matched their pre-restore records. The Pi finished idle.

## Lonely Boy playback verification

On 16 November 2026, played restored revision `0f826976` (source `4dc19735`) as a temporary rehearsal on the installed Pi. The exact retained recording played through to its natural end (193.661 seconds). Reference alignment was 167 BPM with a +0.429281 second offset. The saved lyric offset was 0 ms. The engine reported no additional underruns, and the Pi returned to idle.

The Chromium Lyrics view displayed all 89 restored chord cues and all 27 restored lyric cues. Across 1,620 samples against the reference playhead, the largest absolute difference between a cue's scheduled onset and the first matching browser sample was 158 ms for chords and 115 ms for lyrics. There were no mismatches more than 150 ms from a cue boundary. These measurements verify that the display follows the saved cue positions during playback. They do not independently assess the musical accuracy of the positions or measure acoustic latency.

The active saved song had already lost its repaired positions in the 22:14 UTC library save after the 22:11 restore. The recorded timing inputs had the same values across that save. Some numbers changed representation, such as `2.0` becoming `2`, and the installed timing signature treated them as different in all eight sections. Changing only the number representation on a disposable copy reproduced the loss of all 116 positions. Recovery checkpoint `2cf191db` matches the restored version. The temporary playback preserved the active library revision and song record.

## Timing preserved on browser save

The timing signature now gives equivalent JSON numbers the same representation. A normal Save can round-trip the entire library through the browser without clearing repaired positions just because whole beats were written without a decimal point. Valid older review signatures are recognised and carried forward when the save changes only number formatting. Genuine tempo and other timing changes still invalidate positions and keep a recovery checkpoint.

The restore-and-save regression reproduced the loss against the original implementation. The fixed implementation passed all 102 targeted Linux tests, including a save that changes a song's artist while preserving its restored lane positions and approvals, with both current and old review signatures.

On 16 November 2026, deployed `studio-20261116-song-save-fix` from [259c2e0](https://github.com/krollk/XR18-RecordingStudio/commit/259c2e0a64400c2a42627e88cfa7d85e3bea714f). The installed file and UI asset checksums passed. The engine binary and the pre-deployment library and version archive matched. `studio-20261116-song-versions` remains the verified rollback target.

Restored Lonely Boy from recovery checkpoint `2cf191db` at 167 BPM. The restore is `199cd2fb`, and the selectable **Before restore** checkpoint `da9345c7` matched the exact preceding song. Submitted **Save song** in Chromium on the installed Pi. The browser sent equivalent whole numbers without decimal points, and the server recognised the submission as unchanged. The save response and persisted song retained all 89 chord positions, 27 lyric positions, eight chord lane approvals and eight lyric lane approvals. The compatible reference beat map and saved alignment were available after the save.

## Live saved Lonely Boy playback after the fix

On 16 November 2026, used **Play song** in the installed Pi app and verified that the playback session loaded the live saved Lonely Boy from library revision `719eb894`, restore `199cd2fb`. The reference played through to its natural end at 167 BPM (193.661 seconds). The Pi reported zero additional audio underruns and returned to idle.

The Lyrics view displayed all 89 chord cues and 27 lyric cues. Across 1,644 reference-playhead samples, the maximum difference between the saved onset and the first matching browser sample was 149 ms for chords and 122 ms for lyrics. There were no mismatches more than 150 ms from a cue boundary. The live song and library revision matched before and after playback. This checks display timing against the saved reference cues. It does not independently verify musical alignment by ear.
