# XRSM-3: independent alignment review, 14 November 2026

The new analysis narrows the uncertainty in the retained reference maps. It does not justify moving the disputed anchors. Saved arrangements, section names, bar counts, ordering and beat timestamps remain unchanged. All four maps still carry the app's `unverified` status: agreement between algorithms is supporting evidence, not musical ground truth.

| Reference | Sections with corroborated pulse and bar phase | Remaining local uncertainty |
| --- | ---: | --- |
| Whiskey In The Jar | 8 | Intro 1; bar phase in Instrumental 2, Chorus 3 and Outro 1 |
| Sympathy for the Devil | 10 | Verse 2 and Chorus 2, concentrated around 92.9–116.3 seconds |
| Motorcycle Emptiness | 16 | No local phase dispute found by this check; section identity and audio-only edges remain unverified |
| Hypersonic Missiles | 6 | No local phase dispute found by this check; section identity and audio-only edges remain unverified |

## What was checked

Each retained original was checked against its saved SHA-256 before analysis. A separate beat/downbeat tracker, [Beat This!](https://github.com/CPJKU/beat_this), analysed the audio without receiving the saved arrangements. Each file was also analysed with approximately 7.13 seconds removed from the beginning, then its predictions were shifted back to the original timeline. That second run checks context sensitivity; it is not a third independent model.

The comparison uses a 60 ms tolerance. A section is labelled pulse-corroborated when at least 95% of eligible saved beats agree in each run. Bar-phase corroboration additionally requires at least 85% support for beat 1 and a margin of at least 25 percentage points over other beat positions. These are explicit screening thresholds, not calibrated accuracy estimates. The cropped run excludes its first three seconds from comparison and cannot verify the omitted intro.

Beat This! 1.1.0 ran locally on CPU with the `final0` checkpoint and `dbn=False`. The official checkpoint host was unavailable during this work. A [mirrored checkpoint](https://huggingface.co/AEmotionStudio/muscriptor-models/blob/main/NOTICE) was used, with SHA-256 `8c328b45f59d8dd3dff219253ff6a8d6482be57d0133a29140e2febbf8eb8331`. No reference audio was uploaded to a third-party analysis service.

## Why the disputed anchors were retained

Whiskey's pulse is strongly corroborated outside the intro. Some passages produce extra downbeat predictions, and its outro favours a different bar phase. Those results do not establish a safe correction to the saved bar numbering. Instrumental 2, Chorus 3 and Outro 1 therefore retain explicit bar-phase warnings. The older section-plan disagreements also remain documented; revised user bar counts were not replaced with that older plan.

For Sympathy, both full-mix runs favour an alternative phase roughly half a beat away from the current grid around 93–116 seconds. A separate classical beat tracker on the cached drum stem from the exact same reference instead favours the existing phase. The percussion has strong events at both candidate phases. The bass-stem result does not settle the disagreement. Applying a half-beat correction would conceal conflicting evidence, so Verse 2 and Chorus 2 remain flagged. No global half-beat shift or one-bar arrangement change was made.

Named musical sections are still the user's saved labels; algorithmic beat agreement does not verify their lyrical or structural identity. Unmapped lead-ins and endings remain audio-only. No full-song human listening validation is claimed.

## Publication and evidence

The publication script checks that current songs match the inspected snapshot, verifies that every existing anchor and structure hash is unchanged, and imports only revised review metadata. It preserves the inspected Hypersonic tempo edit from 131.148 to 131 BPM. Playback preparation is silent and does not activate mixer returns. Previous review maps are saved alongside the publication report for restoration; the script restores them on a publication failure.

Evidence is in `artifacts/xrsm-3/alignment-review/`: `refined-review-report.json`, the four `*-comparison.json` files, `sympathy-stem-check.json`, full/cropped tracker outputs and the four `*-reviewed-map.json` files. `publication-report.json` records completed preparation and the final saved-song equality check when publication finishes.

Publication completed successfully for all four references. The API returned the exact submitted review notes, retained every anchor, and reported unverified timing for each map. All four playback preparations passed. The final complete song snapshot matched the pre-publication snapshot, and the app finished idle, disarmed, with neither audio return active. The publication report and four previous-map backups were copied into the local evidence directory. No new physical XR18 playback test was performed in this review-only update.

Reproduction scripts: `scripts/xrsm3_independent_beats.py`, `xrsm3_compare_independent.py`, `xrsm3_check_sympathy_stems.py`, `xrsm3_refine_alignment_review.py`, and `xrsm3_publish_alignment_review.py`.
