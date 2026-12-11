# XRSM-98 — Song archive maintenance

The current song library and its Undo/Redo steps stay in place. Studio keeps each
song’s latest explicit Major and the history it still needs for timing recovery.
Songs without a Major and songs that are currently absent from the library keep
their existing checkpoint chains.

The report lists the proposed removals and allocated bytes under each part of the
song store. A candidate is a superseded checkpoint, timing data used exclusively
by superseded checkpoints, or an imported legacy journal copy. Original audio,
stem generations, workspaces and practice caches are inventoried and retained.
Their lifetimes require ownership checks beyond the version archive. XRSM-76
documents the separate process for reproducible practice audio.

## Review and backup

Run from a checkout of the reviewed maintenance commit on the Pi with the Studio
service account and its Python environment. With the recording drive mounted and
the backup destination configured, keep the report private. It contains song
titles and storage identifiers. The default command reads the live store directly
and leaves it untouched.

```sh
/opt/xr18-studio/.venv/bin/python -B -m studio.song_storage > song-storage-review.json
```

Review the exact candidate list and confirm the maintenance window with the
owner. A song that differs from its Major keeps its current saved edits. Check
any missing reference or stem assets shown by the report. If there is an
unresolved mirror or journal error, resolve it via the existing recovery
workflow before generating a fresh report.

Run backup preparation using the same checkout, user and reviewed report.
Preparation can run while Studio is up. Choose a quiet period so a change to
the library or evidence files does not invalidate the report during the copy.

```sh
/opt/xr18-studio/.venv/bin/python -B -m studio.song_storage --prepare song-storage-review.json
```

Preparation uses Studio’s configured separate drive or NAS. It verifies copies
of the song library, history, media, workspaces and song evidence with SHA-256.
Allow room for the archive and a temporary second copy on that destination. The
temporary copy is compacted using the reviewed list, then each Major is previewed
and restored with the same rules Studio uses. Existing missing audio uses the
same song-only restore path. The backup itself retains the original state.

## Apply and recover

Check Studio is idle and disarmed before stopping its web and engine services.
Run the apply command as the Studio service account. A change to the reviewed
inventory or backup invalidates the run. The command checks the shorter chains
before removing anything and records the allocated bytes removed and drive free
space before and after.

```sh
/opt/xr18-studio/.venv/bin/python -B -m studio.song_storage --apply song-storage-review.json
```

Keep the services stopped if apply fails or is interrupted. An ordinary apply
error attempts an immediate rollback. If recovery is still needed, run the
following against the same report and backup before bringing Studio back.
Studio storage records the interrupted review so a new maintenance run cannot
replace it before recovery.

```sh
/opt/xr18-studio/.venv/bin/python -B -m studio.song_storage --rollback song-storage-review.json
```

Keep the verified archive. If Studio has since accepted song writes, restore
the backup’s `files` tree to a disposable location to inspect an older version
without replacing current work.

After restarting the services, verify Songs, Version history, reference playback
and Practice. Record comparable browser samples before and after for Version
history, first song open and saved edits. Use matched copies for save benchmarks
to avoid altering real songs. Version history is the expected speed gain.
Regular saves still rewrite the bounded Undo/Redo journal.

## Fixture verification

Ubuntu checks covered song and reference storage, timing recovery, archived
shared sidecars, a Major beyond the timing lookback, stale inventories, and both
automatic and manual rollback after an interrupted removal. The disposable
restore used synthetic recording bytes. The live inventory was pending SSH
access at the end of fixture verification.

## Pi inventory on 1 December 2026

The Pi ran the inventory against the installed
`studio-20261201-xrsm97-member-menu` release. The temporary maintenance
overlay used the installed song version module, whose source matched
`fd16b3f`, and its existing 32-entry timing lookback. The Studio account
could read the song library. An older research folder required administrator
access for the full inventory.

Review `e7ebb9f5` found 19 current songs and 418 checkpoints. It would
retain 363 checkpoints and reclaim 20,639,744 allocated bytes across 64
files. The candidates cover 55 superseded checkpoints, seven exclusive
sidecars and two imported legacy journal copies. Seventeen songs have a
Major. Reptilia and Motorcycle Emptiness keep their full chains. Eight
current songs differ from their Major and remain active under their current
saved edits. The report flagged no missing assets for the current songs or
their retained Majors.

The two largest inventoried categories were stems (15,934,124,032 allocated
bytes) and reference derivatives (5,936,373,760 allocated bytes). The
proposed removals are confined to the version archive. Studio reported the
configured separate backup destination available.

On disposable Pi copies, the installed history reader took about 4–90 ms
less per song across the nine affected songs. The comparison used medians
of 21 alternating, warmed samples per song and variant. Lonely Boy went
from about 180 ms to 90 ms, with 28 checkpoints reduced to 15. The test
measured history parsing and summaries on the Pi. Browser opening, saving,
playback and Practice timing remain unmeasured. The production backup and
cleanup are pending approval of the reviewed list and an idle window.
