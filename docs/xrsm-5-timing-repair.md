# Timing repair after arrangement edits

In Songs → Lyrics, open **Research missing or out-of-sync timings**. Save arrangement edits first, stop playback, choose a section, and select **Research timings**. The exact retained reference recording and its current reference beat map are required. Configure ElevenLabs in Settings → Song lookup. This version requires included free credits with overages disabled.

Research sends the selected section's lyric text and two short recording excerpts to ElevenLabs. It proposes line timings from agreement between the two windows. Text, section IDs, section order, lengths, chords and lyric placement remain fixed. A pickup may begin within the preceding bar; later onsets outside the section remain unresolved. Missing beat coverage is not interpolated across gaps.

Review the proposed recording times using reference playback before choosing **Accept timing repair**. Estimates are not a listening verification. Rejecting or cancelling does not change the song. Accepting saves timing positions and review annotations only; unresolved entries stop highlighting and show their explanation. Library **Undo** restores the previous song version, including its previous timings. The existing durable song history survives a restart. A changed song-library revision, reference map or listening alignment prevents an old candidate from being applied.

The browser remembers the research ID so reopening the song can recover its review. A service restart during research marks it interrupted; it does not silently restart cloud requests. Failed analysis does not produce an applicable candidate. Cancellation can stop local work but cannot recall a request already received by the provider.

## Scope and limits

- Research runs one lyric-bearing section at a time. Its window includes three seconds before the section and sixteen seconds after its last anchor, capped at the recording length. Windows longer than 150 seconds are rejected. Material moved much farther from the reference section may remain unresolved.
- Paired forced alignment is an estimate, not independent evidence that a repeated phrase is the correct occurrence. Repeated lines retain separate indices and are presented for review.
- Chords are remapped from existing source timestamps. This implementation does not perform new acoustic chord recognition or establish new chord durations. Unsupported chord onsets are explicitly unresolved.
- Reference beat maps remain unverified unless checked separately. A wrong reference map can produce wrong musical positions despite a plausible lyric timestamp.
- New coordinates are relative to the edited section, taking precedence over obsolete imported section boundaries. Lyric text edits clear them; manually editing a chord clears that chord's repair coordinates.
- Deployed on 14 November 2026 as `studio-20261114-timing-repair`. Fresh Whisky research and in-app review/recovery checks passed. Independent listening verification remains outstanding; no repair candidate was accepted during deployment.

## Validation and recovery

Automated checks cover fixed structure/text, moved lyric playback, repeated lines, pickups, missing anchors, unresolved material, cancellation, failed research, stale song/map rejection, durable undo and existing reference/lyric-offset behaviour. The local production build passes.

The saved Whisky snapshot is in `artifacts/xrsm-5/baseline.json`. Regression against its earlier same-recording timing evidence proposes four Verse 3 lines and the first four Chorus 2 lines; Chorus 2 lines five and six remain unresolved. See `existing-evidence-validation.json`. This is not fresh acoustic verification.

Fresh ElevenLabs validation then proposed Verse 3 lines 1–3 at approximately 123.37, 130.81 and 137.59 seconds. Line 4 failed the word-duration checks (collapsed and excessive-duration word spans), so no repaired onset is proposed. Chorus 2 lines 1–4 were proposed at approximately 151.54, 156.32, 159.90 and 162.38 seconds. Lines 5–6 were located at approximately 169.20 and 172.76 seconds but fall outside the edited section and remain unresolved. The script asserted that the saved library was unchanged. The user supplied the successful Pi console output in this chat. These are paired-model estimates; no independent listening sign-off is claimed.

Final automated coverage: 7 timing-repair tests plus 21 existing lyric-offset/reference regression tests passed; 19 frontend timeline tests passed; TypeScript and the production build passed. The timing-repair suite includes a mocked full start → research → candidate flow and rejection after a concurrent edit.

`scripts/xrsm5_validate.py` runs fresh paired-window validation on the Pi without writing the song library and asserts the library is unchanged afterward. Its output is `/var/lib/xr18-studio/xrsm5-validation/validation.json`; credentials remain in memory. The launcher uses the installed app Python environment and writes as the app service account.

Before deployment, preserve the current release and song library/history. Roll back software using the appliance release mechanism. Undo accepted repairs before using a release that predates `repair_position`: older releases ignore this field and may display the old imported timing coordinates. Do not overwrite the revised arrangement with a pre-edit song snapshot.

## Pi deployment and app verification — 14 November 2026

The candidate used the installed XRSM-4 release as its base. Only `studio/songs.py`, the new `studio/timing_repair.py`, and rebuilt frontend assets changed; the native engine and unrelated backend modules were preserved.

Deployment, rollback to `studio-20261114-section-bpm-bypass`, and restoration of XRSM-5 completed. The first rollback attempt exposed seven unlisted Python bytecode files generated by the earlier sudo validation imports. Every manifest-listed file still matched its hash. Those generated files were preserved outside the old release, restoring manifest verification. The readiness polling was also corrected to tolerate a temporarily missing appliance job during service startup. Neither correction changed song data.

Chrome loaded the deployed app. Research was started from the Lyrics panel for Verse 3 and Chorus 2, and both jobs reached ready with reviewable proposals and explicit unresolved reasons. Verse 3 retained three proposed lyrics and one unresolved lyric. Chorus 2 retained four proposed lyrics and two outside-section lyrics; unsupported chord timestamps were separately flagged. Accept/Reject controls were visible, and neither was used. Both candidates survived page refresh and the rollback/re-deployment service restarts. Selecting a section restores its own candidate in this browser.

The full saved library, its revision, and reference-map responses were unchanged. The recorder ended idle with the engine online. Backups of `.songs.json` and its durable history are on the Pi under `/home/xradmin/xrsm-5-deploy/`. Evidence: `artifacts/xrsm-5/deployment-report.json`, `deployment-library-before.json`, and `post-research-check.json`. The successful recovery procedure is `scripts/xrsm5_finish_deploy.py`.

Candidates remain tied to the library revision used for research. Accepting one changes that revision, so another candidate must be researched again before it can be accepted. This protects newer edits from an older proposal.
