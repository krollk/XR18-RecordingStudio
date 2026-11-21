# Songs enhancements from rehearsal — 13 November 2026

Captured 14 November 2026. These are planned enhancements, not implemented behaviour. Jira is the source of truth for current implementation status; this document preserves the initial requirements.

## Tracking and reusable enhancement pattern

Use one XRSM Story per user-visible enhancement. Include the user story, observed problem, intended behaviour, phased implementation checklist, acceptance criteria, dependencies, unresolved decisions, and verification/release evidence. Resolve discovery decisions before dependent implementation. Use the `enhancement` label plus the feature label; these initial stories also use `enhancement-pattern-v1` and `rehearsal-2026-11-13`.

Track phases in each story: (1) investigate and design, (2) implement, (3) verify and release. Keep Jira status aligned with actual progress and add implementation links and test evidence before Done. Split phases into subtasks when work is scheduled if separate ownership or tracking is needed. Do not treat unchecked requirements as completed work.

## Stories

- [XRSM-1: Songs: announce sections one bar early and remove spoken counts](https://kelvinkroll.atlassian.net/browse/XRSM-1)
- [XRSM-2: Songs: align the audible announcement onset with the downbeat](https://kelvinkroll.atlassian.net/browse/XRSM-2)
- [XRSM-3: Songs: retain reference audio and synchronise editing playback with click](https://kelvinkroll.atlassian.net/browse/XRSM-3)
- [XRSM-4: Songs: bypass section BPM overrides for constant-tempo practice](https://kelvinkroll.atlassian.net/browse/XRSM-4)
- [XRSM-5: Songs: repair lyric and chord timing while preserving edited structure](https://kelvinkroll.atlassian.net/browse/XRSM-5)
- [XRSM-6: Songs: make lyrics central and dominant in Showtime](https://kelvinkroll.atlassian.net/browse/XRSM-6)

XRSM-3 blocks XRSM-5 through its retained reference and timing-map foundations. XRSM-1 and XRSM-2 are related for final cue verification; XRSM-3 and XRSM-4 share tempo-mode rules. Showtime can proceed independently.

## XRSM-1: Songs: announce sections one bar early and remove spoken counts

Jira: [XRSM-1](https://kelvinkroll.atlassian.net/browse/XRSM-1)

### User story

As a performer, I want a section name on beat one of the preceding bar, with no spoken numbers, so I receive a clear cue without distracting counting.

### Rehearsal problem

At rehearsal on 13 November 2026, section names were announced two bars before the next section, followed by unwanted spoken beat counts.

### Intended behaviour

- Announce the next section on beat one of the immediately preceding bar.
- Remove all automatic spoken beat numbers, including the opening count-in; keep the audible click and configured count-in length.
- Keep custom section labels and custom cue priority. Count-in Off must not add an extra bar just to announce the opening section.

### Phased implementation

- [ ] Phase 1: Confirm existing combined/two-bar scheduling, preview behaviour and persisted browser options; document migration to the new default.
- [ ] Phase 2: Implement one-bar section-name scheduling across preparation, native playback and preview. Remove automatic spoken count generation/playback; migrate existing saved announcement-style choices consistently.
- [ ] Phase 3: Verify boundary cases and physical playback, update Songs documentation, and record deployed version plus rollback procedure.

### Acceptance criteria

- [ ] With a following section, its name starts at beat one of the preceding bar, never two bars early.
- [ ] No automatic 1, 2, 3, 4 or other beat-number speech occurs during playback, previews or opening count-in.
- [ ] Count-in length and audible click are unchanged. Test Off, one-bar and longer count-ins, one-bar/repeated sections, tempo/meter changes and custom cues.
- [ ] Overlong labels are reported and safely omitted rather than spilling into the next section.
- [ ] Existing browser preferences cannot silently restore the old two-bar/count behaviour.

### Dependencies

Related to the announcement-onset story: scheduling placement and audible onset must be verified together. Can be developed independently of reference audio.

### Technical context and decisions to resolve

Current evidence: frontend/src/Songs.tsx defaults to two-bar; studio/songs.py and engine/song_timeline.h implement announcement styles. No decision to remove user-authored custom cues.

### Definition of done and release evidence

- Complete each phase checklist and record remaining decisions before dependent implementation.
- Attach relevant automated/manual verification evidence and document any limitations.
- Link the implementation change and updated user documentation; record deployed version and rollback/recovery checks before marking Done.

Source: rehearsal on 13 November 2026; captured 14 November 2026. Requirements agreed with the project owner. This is planned work, not a claim of implemented behaviour.

Enhancement pattern v1: user story → observed problem → intended behaviour → phased implementation → acceptance criteria → dependencies → decisions → verification/release evidence.

## XRSM-2: Songs: align the audible announcement onset with the downbeat

Jira: [XRSM-2](https://kelvinkroll.atlassian.net/browse/XRSM-2)

### User story

As a performer, I want the audible start of a section announcement aligned with the downbeat so the cue feels in time.

### Rehearsal problem

At rehearsal, the start of spoken announcements sounded slightly behind beat one. The cause has not been established.

### Intended behaviour

- Measure actual spoken onset against click output; distinguish scheduling error, leading silence and output-path delay.
- Correct the demonstrated cause without clipping initial consonants or shifting the click, lyrics or section boundary.
- Use the same corrected onset behaviour in cue previews and normal playback.

### Phased implementation

- [ ] Phase 1: Reproduce with the current voice and representative labels. Capture click and voice output; compare planned sample start, first audible speech and actual downbeat. Record measurements and agree a measurable tolerance from the evidence before implementation.
- [ ] Phase 2: Apply the supported correction in speech preparation and/or the audio scheduler. Invalidate affected cached clips if preprocessing changes; retain speech-fit checks.
- [ ] Phase 3: Repeat waveform and listening checks on XR18 hardware at multiple tempos and meters. Record before/after measurements, regression results and rollback.

### Acceptance criteria

- [ ] Before/after evidence identifies the source of the delay; do not label a suspected cause as confirmed.
- [ ] Measured speech onset meets the tolerance established in phase 1 and listening checks confirm the reported lag is resolved.
- [ ] Initial speech sounds remain intact; labels still finish within their announcement bar or are reported as too long.
- [ ] Preview and playback behave consistently across restart, count-in and tempo changes.
- [ ] No new click drift, audio underruns or changes to mixer routing are introduced.

### Dependencies

Related to the one-bar announcement story. Final verification must use the new one-bar behaviour; diagnosis can start immediately.

### Technical context and decisions to resolve

Investigate generated-clip leading silence and native scheduling. Browser visual lag alone is not evidence of an audio onset defect. No arbitrary timing offset is prescribed before measurement.

### Definition of done and release evidence

- Complete each phase checklist and record remaining decisions before dependent implementation.
- Attach relevant automated/manual verification evidence and document any limitations.
- Link the implementation change and updated user documentation; record deployed version and rollback/recovery checks before marking Done.

Source: rehearsal on 13 November 2026; captured 14 November 2026. Requirements agreed with the project owner. This is planned work, not a claim of implemented behaviour.

Enhancement pattern v1: user story → observed problem → intended behaviour → phased implementation → acceptance criteria → dependencies → decisions → verification/release evidence.

## XRSM-3: Songs: retain reference audio and synchronise editing playback with click

Jira: [XRSM-3](https://kelvinkroll.atlassian.net/browse/XRSM-3)

### User story

As an arranger, I want the analysed recording retained and playable with a synchronised click and musical playhead so I can check and correct the arrangement by ear.

### Rehearsal problem

The recording downloaded for timing analysis is not available as a durable playback baseline for arrangement editing. The user needs to pause, resume and navigate while hearing reference audio and click together.

### Intended behaviour

- Retain the exact recording used for analysis, with source identity/fingerprint and its timing map, associated with the song.
- Provide optional reference playback plus click, pause/resume and navigation by musical position. Keep the playhead tied to beats/bars and the shared playback position.
- Reference mode follows the recording's tempo variation. Do not time-stretch audio to a chosen practice BPM.
- Clearly report missing reference audio or unusable timing maps; do not silently substitute another recording.

### Phased implementation

- [ ] Phase 1: Trace current download/cache lifecycle and timing-map quality. Specify retained asset ownership, storage/cleanup, export/backup handling and compatibility for older songs. Establish a shared audio-clock and source-to-bar/beat mapping design; validate feasibility on the Pi/XR18.
- [ ] Phase 2: Implement reference retention/reuse and optional synchronised transport. Add pause/resume and beat/bar navigation, keeping audio, click and playhead on the same position after seeks. Isolate this transport from active recording until recording interactions are explicitly designed and verified.
- [ ] Phase 3: Verify constant and varying-tempo references, repeated navigation, reopen/restart and unavailable assets. Measure synchronisation/drift, document supported controls and ship with rollback.

### Acceptance criteria

- [ ] Reopening an analysed song can reuse the retained exact reference without a fresh download when its asset is intact.
- [ ] Reference audio can be enabled or disabled; ordinary click-only practice remains available.
- [ ] Pause freezes transport; resume continues the same position; selecting a beat/bar moves audio, click and playhead together.
- [ ] Synchronisation survives repeated pause/resume and repositioning, and remains aligned across a full recording with tempo variation; record waveform/clock and listening evidence.
- [ ] No time stretching occurs. Default-BPM bypass is unavailable in reference mode with a clear explanation.
- [ ] Older songs and missing/invalid assets have a clear recovery path without lost arrangement edits.

### Dependencies

Provides retained recording identity and timing-map foundations required by timing repair. Coordinate mode rules with the section-BPM bypass story.

### Technical context and decisions to resolve

Existing per-section BPM estimates may not reproduce a recording's natural fluctuation. Treat timing-map fidelity as phase-1 work, not an already solved capability. Existing reference validation and fingerprinting are documented in docs/songs.md.

### Definition of done and release evidence

- Complete each phase checklist and record remaining decisions before dependent implementation.
- Attach relevant automated/manual verification evidence and document any limitations.
- Link the implementation change and updated user documentation; record deployed version and rollback/recovery checks before marking Done.

Source: rehearsal on 13 November 2026; captured 14 November 2026. Requirements agreed with the project owner. This is planned work, not a claim of implemented behaviour.

Enhancement pattern v1: user story → observed problem → intended behaviour → phased implementation → acceptance criteria → dependencies → decisions → verification/release evidence.

## XRSM-4: Songs: bypass section BPM overrides for constant-tempo practice

Jira: [XRSM-4](https://kelvinkroll.atlassian.net/browse/XRSM-4)

### User story

As a performer, I want to bypass section BPM overrides so the song uses its default BPM while the original section tempos remain available.

### Rehearsal problem

Section BPM values can make rehearsal adjustments awkward when the user wants to practice the whole arrangement at the song's default tempo without deleting those values.

### Intended behaviour

- Add a clearly labelled bypass option for click-only practice; every section uses the song default BPM when enabled.
- Preserve all section BPM values. Disabling bypass restores normal section-tempo behaviour.
- Keep section meter changes, structure and musical cue positions intact. Reference playback follows the recording and cannot use this bypass.

### Phased implementation

- [ ] Phase 1: Trace all effective-tempo consumers: preparation, native timeline, previews, lyric/chord display and live BPM offsets. Define option persistence and safe application at transport boundaries.
- [ ] Phase 2: Implement a single effective-tempo policy across playback and displays. Expose the bypass state and prevent incompatible reference-mode combinations. Do not rewrite saved section BPM fields.
- [ ] Phase 3: Test mixed overrides, missing overrides, meter changes, restart and restoration. Verify live tempo nudges use the same effective-tempo policy, then document and release.

### Acceptance criteria

- [ ] Enabled bypass uses the song default BPM for every section; disabled bypass restores each saved override where present.
- [ ] Saved song and section BPM values remain unchanged through repeated toggles.
- [ ] Click, section announcements, lyric/chord highlighting and playhead use the same effective musical timeline.
- [ ] Section meter changes remain effective. Invalid song default BPM gives an actionable validation error.
- [ ] Reference playback cannot silently run with default-BPM bypass.
- [ ] Any live BPM nudge remains temporary and applies consistently to the selected tempo mode.

### Dependencies

Coordinate with reference playback for mutually exclusive tempo modes. Independent of reference retention for click-only practice.

### Technical context and decisions to resolve

Implementation planning must choose persistence and whether changes require stopped transport; those product details were not settled during rehearsal capture. Current timing consumers include studio/songs.py, engine/song_timeline.h and frontend/src/lyric-timeline.ts.

### Definition of done and release evidence

- Complete each phase checklist and record remaining decisions before dependent implementation.
- Attach relevant automated/manual verification evidence and document any limitations.
- Link the implementation change and updated user documentation; record deployed version and rollback/recovery checks before marking Done.

Source: rehearsal on 13 November 2026; captured 14 November 2026. Requirements agreed with the project owner. This is planned work, not a claim of implemented behaviour.

Enhancement pattern v1: user story → observed problem → intended behaviour → phased implementation → acceptance criteria → dependencies → decisions → verification/release evidence.

## XRSM-5: Songs: repair lyric and chord timing while preserving edited structure

Jira: [XRSM-5](https://kelvinkroll.atlassian.net/browse/XRSM-5)

### User story

As an arranger, I want my edited arrangement used as the fixed baseline for timing repair so I can restore usable lyric and chord timing without rebuilding my changes.

### Rehearsal problem

Creating sections and moving lyrics between sections breaks lyric/chord timing. Reprocessing must not undo the user's arrangement corrections.

### Intended behaviour

- Use the user's current revised section order, bar lengths and lyric placement as fixed constraints.
- Reprocess against the retained reference recording to repair lyric and chord timing without changing section structure or silently moving lyric content.
- Flag material that cannot fit or be aligned; do not force a successful result by altering the arrangement.
- Show proposed repairs for review before saving. Preserve the previous version and support recovery.

### Phased implementation

- [ ] Phase 1: Snapshot the revised arrangement and source identity. Define fixed fields, timing fields eligible for repair, stale-result detection and confidence/unresolved-result presentation; validate representative edits against the retained reference.
- [ ] Phase 2: Implement constrained re-alignment and a reviewable candidate. Preserve stable section IDs and user text/placement; identify missing, ambiguous, repeated or out-of-reference passages instead of overwriting them.
- [ ] Phase 3: Apply only an explicitly accepted candidate using revision checks and durable undo. Test cancellation, failed/partial analysis, concurrent edits and recovery; document limitations and deployment rollback.

### Acceptance criteria

- [ ] Creating a section and moving lyrics, then repairing, leaves section order, lengths, IDs and lyric text/placement unchanged.
- [ ] Lyric and chord timings are rebuilt where evidence supports them and drive playback highlighting correctly.
- [ ] Passages that cannot align are visibly unresolved with an explanation; the app never changes section lengths to make them fit.
- [ ] Repeated lyrics/sections, pickups and chords across section boundaries are covered by test fixtures.
- [ ] Preview/review does not overwrite the song. Rejecting or cancelling preserves the current baseline; accepting is undoable.
- [ ] A result based on an older revision cannot overwrite newer edits. Missing reference audio and processing failure preserve all user work.

### Dependencies

Blocked by retained reference audio and timing-map foundations in the reference-playback story. Full transport UI is useful for review but retention/alignment foundations are the essential dependency.

### Technical context and decisions to resolve

The user explicitly chose fixed structure, not suggested structural corrections. Revised arrangements may differ from the original recording; unsupported correspondences must remain unresolved.

### Definition of done and release evidence

- Complete each phase checklist and record remaining decisions before dependent implementation.
- Attach relevant automated/manual verification evidence and document any limitations.
- Link the implementation change and updated user documentation; record deployed version and rollback/recovery checks before marking Done.

Source: rehearsal on 13 November 2026; captured 14 November 2026. Requirements agreed with the project owner. This is planned work, not a claim of implemented behaviour.

Enhancement pattern v1: user story → observed problem → intended behaviour → phased implementation → acceptance criteria → dependencies → decisions → verification/release evidence.

## XRSM-6: Songs: make lyrics central and dominant in Showtime

Jira: [XRSM-6](https://kelvinkroll.atlassian.net/browse/XRSM-6)

### User story

As a singer or performer, I want large, central lyrics with supporting chords so I can read the current line at a glance during performance.

### Rehearsal problem

During rehearsal, Showtime did not give lyrics enough prominence. Lyrics need to be larger than chords and occupy the centre of the screen.

### Intended behaviour

- Make lyrics the central and visually dominant content in Showtime; render chords smaller while keeping them readable.
- Keep the current line obvious and retain useful nearby lyric context.
- Preserve accessible transport controls, current-line following, manual scrolling and Resume auto-scroll.

### Phased implementation

- [ ] Phase 1: Review current Showtime layout on desktop and the rehearsal tablet. Prepare a lyric-first layout with explicit lyric/chord type hierarchy and space for essential transport.
- [ ] Phase 2: Implement responsive layout, long-line handling and empty/untimed lyric states. Preserve highlighting and scroll behaviour without whole-page jumps.
- [ ] Phase 3: Check real songs with dense chords and long lines on desktop/tablet, touch and keyboard operation, entry/exit from Showtime and reduced-motion behaviour. Record screenshots and rehearsal feedback before release.

### Acceptance criteria

- [ ] Lyrics occupy the central primary reading area and are visibly larger than chord text in desktop and tablet layouts.
- [ ] Current-line highlighting is clear and surrounding lyrics remain readable without clipping or overlap.
- [ ] Chord alignment remains understandable; smaller chords do not obscure lyric text.
- [ ] Manual scrolling pauses following and Resume auto-scroll restores it. Entering/leaving Showtime does not lose playback position.
- [ ] Transport and Exit Showtime remain reachable by touch and keyboard; long lines and missing timing/content degrade clearly.
- [ ] Capture desktop/tablet visual evidence and obtain a practical readability check during rehearsal.

### Dependencies

No blocking dependency on the other stories. Timing accuracy remains supplied by existing timing data or the separate repair story.

### Technical context and decisions to resolve

Keep the scope to Showtime presentation and usability; do not change lyric/chord source content or timing as part of the layout work.

### Definition of done and release evidence

- Complete each phase checklist and record remaining decisions before dependent implementation.
- Attach relevant automated/manual verification evidence and document any limitations.
- Link the implementation change and updated user documentation; record deployed version and rollback/recovery checks before marking Done.

Source: rehearsal on 13 November 2026; captured 14 November 2026. Requirements agreed with the project owner. This is planned work, not a claim of implemented behaviour.

Enhancement pattern v1: user story → observed problem → intended behaviour → phased implementation → acceptance criteria → dependencies → decisions → verification/release evidence.


