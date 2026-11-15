# XRSM-5 completion and accepted limitations

On 15 November 2026 the owner requested closure, accepting the last two activities as producing strong, although imperfect, results. This is product acceptance of the deployed improvements; it is not a claim that every lyric, chord or bar has been independently verified.

## Delivered

- Fixed-arrangement timing repair, persistent review candidates, Listen, individual Accept/Defer, selective application, stale revision protection and durable Undo. See [timing repair](xrsm-5-timing-repair.md) and [deployed review validation](xrsm-5-research-v2.md).
- Normal research now uses contextual lyric repair while retaining source rows, conservative chord reconciliation with explicit unknown/root-fifth intervals, bounded independent beat checks and updated caches. Unsupported endings and extrapolated bars remain marked as estimates.
- Studio release: `studio-20261114-timing-repair-v22`. Recognition worker: `/opt/xr18-studio/cloud-analysis`, with seven deployed file hashes matching the local accuracy update. Worker rollback backup: `/opt/xr18-studio/cloud-analysis-backup-accuracy-v4-20261115`.

## Evidence and limitations

The final focused recognition suite recorded 46 passing tests. Earlier v22 validation recorded 33 relevant Python tests passing (12 environment-specific skips), 19 frontend timeline tests, TypeScript and production build success. Automated coverage includes selective application and Undo. The live browser test exercised listening and review choices, restored those choices, and did not click Apply. A complete live Apply/reload/Undo exercise is not claimed.

The normal deployed workflow analysed Silence Is Talking by Reverend and the Makers, recording job `cfd60c00-c429-4867-907b-679781b61c2a`. It retained all 34 source lyric rows and accepted 21 onsets; 13 remain unresolved. Its 180-bar navigation grid comprises 163 measured model intervals and 17 extrapolated tail bars. The independent bar check was unavailable. The chart contains 23 events, with approximately 29.7 seconds unknown and 186.7 seconds classified only as root/fifth. These are model outputs, not independent musical ground truth. Playback validation passed, all-timings verification did not, and the job correctly remained incomplete. No saved song was replaced.

No One Knows still has a disputed line 23 onset; lines 12 and 24 are onset estimates with unsupported endings. Some chord qualities and bar intervals remain uncertain. Whisky retains uncertain chord passages and lyrics outside edited section bounds. These limitations are accepted as nonblocking for closing XRSM-5; closure does not remove their review flags or convert them into verified results.

Local detailed evidence remains under `artifacts/xrsm-5/v2/` and `artifacts/recognition-fix/` (excluded from Git). The source snapshot includes the current application and earlier accumulated changes at the owner's request. It does not establish fresh full-suite or hardware verification of every historical change.

Issue: https://kelvinkroll.atlassian.net/browse/XRSM-5
