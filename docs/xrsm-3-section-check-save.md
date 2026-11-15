# Save song: alignment and listener-check persistence

The reported Whiskey reset followed an Outro 1 change from 21 to 20 bars. The structure fingerprint changed, but the old and new timing maps had exactly the same 632 anchors. The old alignment remained on disk; the newly created map initially had no associated saved alignment. The user restored +0.6211278195488723 seconds at 133 BPM before this fix. No recovery write was made over that restored value.

Save song now preserves an existing map under the new structure key when every existing anchor still validates against the edited arrangement. It carries the saved offset/BPM only when the exact recording, complete anchor sequence and base BPM remain unchanged, and never overwrites an alignment already saved for the destination map. Incompatible edits do not cause inferred or reassigned anchors.

Listener checks now use a stable per-song record under the exact recording, with individual section fingerprints:

- Save without changes retains all checks.
- A structural change clears the changed section and every following section.
- A section-only non-structural edit clears that section, retaining other unchanged sections.
- Changed recording, alignment, or section timing requires rechecking the affected sections.

Existing whole-arrangement listener records are read compatibly and migrated before a save changes the structure key. Original legacy records are retained. Save song does not stop or restart an active playback snapshot.

Regression coverage includes unchanged Save song after checking all sections, preserving offset across identical-anchor structure-key changes, downstream invalidation, section-only edits and legacy-check migration. All 33 focused tests passed on the Pi. Evidence and deployment/rollback results are stored in `artifacts/xrsm-3/section-check-save/`.
