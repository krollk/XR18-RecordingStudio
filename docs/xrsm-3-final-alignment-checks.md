# Whiskey and Sympathy — current alignment checks

14 November 2026. Read-only review of the current saved grids. No saved arrangement, timing map, listening offset or BPM was changed. Both exact local audio copies match the SHA-256 identities returned by the app.

## What these checks establish

The current saved offsets/BPM were applied before comparing every mapped section against the existing full-mix beat/downbeat tracker and its cropped-context run. Fresh spectral-flux measurements were also taken directly from the exact decoded recordings. These detect acoustic transients, not musical beat numbers. Agreement supports timing; it does not certify section names, musical form or listening alignment. The two tracker contexts share a model and are not independent votes.

No full-song human listening review is claimed. All maps remain unverified in the app. The reports and excerpts below flag unresolved passages without changing playback settings.

## Whiskey In The Jar

Saved setting: +0.621128 seconds, 133 BPM. Decoded duration: approximately 284.828 seconds.

| Saved section | First–last in-file anchor (seconds) | Finding |
|---|---:|---|
| Opening | 0.62–7.39 | Beat/bar placement UNCERTAIN |
| Intro 1 | 7.84–21.82 | Beat/bar placement UNCERTAIN |
| Verse 1 | 22.28–50.70 | Beat/bar placement UNCERTAIN |
| Instrumental 1 | 51.15–65.13 | Beat/bar placement UNCERTAIN |
| Verse 2 | 65.58–94.00 | Pulse and bar-one corroborated by tracker evidence |
| Chorus 1 | 94.46–108.44 | Pulse and bar-one corroborated by tracker evidence |
| Instrumental 2 | 108.89–122.88 | Pulse corroborated; bar-one UNCERTAIN |
| Verse 3 | 123.33–151.75 | Pulse and bar-one corroborated by tracker evidence |
| Chorus 2 | 152.20–166.19 | Pulse and bar-one corroborated by tracker evidence |
| Instrumental 3 | 166.64–205.88 | Pulse and bar-one corroborated by tracker evidence |
| Verse 4 | 206.34–234.76 | Pulse and bar-one corroborated by tracker evidence |
| Chorus 3 | 235.21–249.19 | Pulse corroborated; bar-one UNCERTAIN |
| Outro 1 | 249.64–284.38 | Beat/bar placement UNCERTAIN |

These time ranges identify anchor coverage, not independently verified section boundaries.

Fresh transient measurements support many clicks in the early sections despite weaker model agreement. That disagreement remains unresolved: a transient can be a syncopation or subdivision. The opening is sparsely supported; the outro has both weaker pulse evidence and competing bar phase. No global offset/BPM correction is justified by this evidence.

The saved offset places Outro 1 bar 20 beat 3 at approximately 284.8317 s and beat 4 at 285.2828 s, beyond the decoded end at 284.8276 s. Beat 3 is only about 4 ms beyond the end; neither is an in-file audible anchor. They were not deleted or moved.

### Listening excerpts

Each excerpt contains the exact reference at 55% plus clicks from the unchanged saved grid at 20%. High clicks mark beat one. No spoken cues are included. These are review aids, not proof of alignment.

- [0–14.00 seconds](../artifacts/xrsm-3/alignment-final/whiskey-000s-current-grid.wav)
- [18–32.00 seconds](../artifacts/xrsm-3/alignment-final/whiskey-018s-current-grid.wav)
- [51–65.00 seconds](../artifacts/xrsm-3/alignment-final/whiskey-051s-current-grid.wav)
- [249–263.00 seconds](../artifacts/xrsm-3/alignment-final/whiskey-249s-current-grid.wav)
- [271–284.00 seconds](../artifacts/xrsm-3/alignment-final/whiskey-271s-current-grid.wav)

## Sympathy for the Devil

Saved setting: +0.000000 seconds, 116 BPM. Decoded duration: approximately 378.147 seconds.

| Saved section | First–last in-file anchor (seconds) | Finding |
|---|---:|---|
| Percussion intro | 0.42–20.74 | Pulse and bar-one corroborated by tracker evidence |
| Verse 1 | 21.25–55.66 | Pulse and bar-one corroborated by tracker evidence |
| Chorus 1 | 56.17–72.19 | Pulse and bar-one corroborated by tracker evidence |
| Verse 2 | 72.72–99.40 | Beat/bar placement UNCERTAIN |
| Chorus 2 | 99.94–115.83 | Beat/bar placement UNCERTAIN |
| Verse 3 | 116.26–150.82 | Pulse and bar-one corroborated by tracker evidence |
| Chorus 3 and solo cue | 151.34–167.33 | Pulse and bar-one corroborated by tracker evidence |
| Guitar solo | 167.85–202.55 | Pulse and bar-one corroborated by tracker evidence |
| Chorus 4 | 203.07–219.10 | Pulse and bar-one corroborated by tracker evidence |
| Verse 4 | 219.62–254.04 | Pulse and bar-one corroborated by tracker evidence |
| Final chorus | 254.57–268.54 | Pulse and bar-one corroborated by tracker evidence |
| Outro | 269.03–357.18 | Pulse and bar-one corroborated by tracker evidence |

These time ranges identify anchor coverage, not independently verified section boundaries.

The unresolved portion of Verse 2 and Chorus 2 remains approximately 93–116 seconds. Fresh full-mix transients occur near the current grid, while the existing full-mix beat tracker selects an alternative half-beat phase. The earlier separated-drum tracker favoured the current grid. Acoustic events on both phases do not establish which is the intended musical beat. A half-beat correction remains unjustified.

The last mapped anchor is at 357.18 s, leaving approximately 20.97 seconds to the decoded end. Existing review metadata marks the ending audio-only from 357.69 s. No new beat numbering or clicks have been inferred for that tail.

### Listening excerpts

Each excerpt contains the exact reference at 55% plus clicks from the unchanged saved grid at 20%. High clicks mark beat one. No spoken cues are included. These are review aids, not proof of alignment.

- [88–102.00 seconds](../artifacts/xrsm-3/alignment-final/sympathy-088s-current-grid.wav)
- [101–115.00 seconds](../artifacts/xrsm-3/alignment-final/sympathy-101s-current-grid.wav)
- [112–126.00 seconds](../artifacts/xrsm-3/alignment-final/sympathy-112s-current-grid.wav)
- [265–279.00 seconds](../artifacts/xrsm-3/alignment-final/sympathy-265s-current-grid.wav)

## Evidence and limits

Machine-readable results: `artifacts/xrsm-3/alignment-final/alignment-report.json`; current API snapshots in the same directory. Reproduction: `scripts/xrsm3_final_alignment_check.py`. No map review metadata was published, so existing app uncertainty labels remain intact. Full listening acceptance and resolution of the disputed beat/bar interpretations remain open.