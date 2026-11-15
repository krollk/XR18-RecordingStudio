# Live levels and listening alignment

This update implements the agreed workflow: the reference recording keeps playing at its original speed and pitch while the arrangement's clicks and announcements move against it. It does not change section names, bar counts, original audio or original beat anchors.

During reference playback, the Reference, Click and Spoken cues switches and sliders remain active. Independent gains are applied by the audio thread with 5 ms smoothing, after disk buffering. Muting every track is allowed. Changes are queued in order; obsolete unsent slider changes are combined. Playback is not restarted or sought to apply levels.

Alignment controls offer Earlier/Later by one beat at the selected grid BPM, fine 10 ms nudges, and BPM adjustment. The first original mapped beat is the tempo-scaling pivot. Positive offset makes clicks/cues later; higher BPM compresses their timeline. Existing measured tempo variation is preserved proportionally: this is whole-map scaling, not replacement with a new constant-tempo transcription. Reference audio is neither shifted nor stretched. Speech keeps its natural playback speed and is omitted, with a warning, if it no longer fits its mapped bar or lies outside the audio.

**Save alignment** stores the whole-song offset and BPM separately from the arrangement and timing map. It is keyed by the audio/structure/anchor fingerprint and original song BPM. Saving checks the file revision to prevent overwriting another session's saved alignment. Changed source maps/BPM cause an explicit stale-alignment warning and load the original alignment. **Revert** reloads the stored alignment. Unsaved adjustments are discarded when playback stops. A saved listening adjustment does not mark the original map acoustically verified.

For Whiskey: enable Reference audio and the desired click/cue tracks, press Play song, balance their levels, and use Earlier/Later until the intended intro beat meets the riff. Adjust Grid BPM if the clicks progressively drift; then check a later section before saving. One global offset and tempo scale cannot correct every local timing-map uncertainty, so the existing section warnings remain relevant.

Validation: TypeScript/Vite build; 76 Linux tests including native audio mixing, exact cue placement, independent smoothed gains, offset/tempo transforms, cursor continuity, persistence/revision checks, buffering, pause/seek and ordinary-song regressions. Browser verification exercises live reference level changes, offset and BPM nudges, saving and restarting.

Browser results: while playing, reference level changed from 65% to 40%, offset moved to +10 ms, and grid BPM changed from 158 to 158.1. Save alignment persisted those values; stopping and starting restored them. A further +10 ms nudge was discarded by Revert, restoring the saved +10 ms offset without stopping the reference. The temporary demo was stopped and closed after verification.

Pi/XR18 physical loopback passed all 12 checks, including live muting and independent gain changes, +125 ms click/cue movement, 10% BPM scaling, uninterrupted recording cursor, saved alignment reload, pause/resume, navigation and restoration of routing. Captured waveform comparisons confirmed the expected gains and shifted click timeline while the reference stayed unchanged. Evidence: `artifacts/xrsm-3/reference-live/report.json` and `physical-analysis.json`.

Deployed `studio-20261114-reference-live`; tested rollback to `studio-20261114-reference-controls` and reactivation. Deployment preserved saved songs and existing maps and finished idle. The first deployment verification incorrectly required a review field on a missing map; its guard rolled back correctly. The corrected verification distinguishes absent fields and checks an existing staged release against the tested candidate before reuse.

Whiskey's saved arrangement now includes a one-bar Opening before Intro 1. That structure change correctly invalidated the earlier map. A separate unverified listening map assigns the same 600 measured beat times sequentially to the current saved bars. It preserves the old map, audio and saved arrangement. All revised section boundaries are explicitly unverified; previous section-specific corroboration is not transferred to them. The unmeasured tail stays audio-only. This is a starting point for listening alignment, not a new acoustic verification.

## Transport layout correction

The desktop practice grid assigned every `.song-play-actions` row to the same named area, and every status paragraph to another shared area. Reference navigation consequently covered Pause/Stop, while warnings overlapped the bar display. Reference playback now uses separate flowing rows. Its transport comes first, Play is replaced by Pause/Resume while active, and Stop also recognises the active reference run directly. Recording-only actions are hidden in reference mode.

Validation: TypeScript/Vite build passed. In the isolated browser app, Play, Pause, Resume and Stop were exercised; stopping restored enabled Play. Visual inspection confirmed the transport and status rows no longer overlap. No engine or saved-data changes are included.

## Persistent transport and missing-map listening

Added Pause/Resume to the fixed application footer beside Stop. It uses the active reference run ID and native paused state, and stays above the Showtime view. Browser verification exercised it while scrolled to alignment and in Showtime, including live level changes, nudge, save, restart, pause/resume and stop.

A missing map no longer leaves a silently disabled reference Play button. The explicit **Play with BPM grid** action creates an unverified listening grid from the current saved arrangement, starting at recording time zero. It follows section BPM/meter, stops anchors at the audio duration, preserves other maps and saved songs, and identifies every section as estimated. It does not claim acoustic analysis. The existing offset/BPM save flow works on this grid. The original missing-map rejection remains for API callers that do not explicitly request `use_bpm_grid`.

TypeScript/Vite build and 30 focused map/mix/alignment tests passed. The browser test began with no timing map, successfully started playback, saved +10 ms, restarted and exercised the fixed footer controls. Physical audio engine code is unchanged.

Deployed `studio-20261114-reference-persistent` with rollback/reactivation tested and saved songs/maps unchanged during deployment. The subsequent live Whiskey test used Play with BPM grid on the current 161-bar arrangement (Opening: 2 bars), creating its explicitly estimated map without editing the arrangement. Playback and Pause succeeded. After Resume, the Pi returned to idle with `Playback device stopped accepting audio`; the physical resume/stop sequence is not certified. A follow-up probe found another playback active and correctly refused to interrupt it. Hardware diagnosis is pending an idle test window; no new engine changes were made.

## Consistent On Stage layout and visible saved alignment

Restored the same two-column On Stage panel for reference and ordinary playback: section/bar/beat on the left, cue and tempo on the right, shared transport beneath. The button is always Play song; missing maps are explained below it rather than using a different play option. Record remains in its usual position while stopped (disabled in reference mode because simultaneous reference recording remains unsupported). Fixed footer Pause/Resume and Stop are retained.

Reference selection adds alignment controls below that common panel. Saved offset and BPM remain visible while stopped, and toggling reference off/on only hides/restores those controls. During an active reference run, toggling reference still mutes/unmutes that track without changing its alignment.

Investigation found saved Whiskey alignment present on disk and returned by the API; no deletion or failed save was reproduced. Isolated browser verification saved a one-beat offset (displayed +0.380 s at 158 BPM), toggled reference off/on both during playback and stopped, restarted playback, then reloaded the page and reopened the song. Every check retained the saved offset. TypeScript/Vite build passed. No backend persistence or engine changes were required. Deployment also compares saved_alignment before and after activation/rollback.

Reference lyric following was also corrected: SongLyrics now consumes the confirmed reference recording cursor and adjusted anchors rather than the ordinary song-clock feed. Fractional beats select timed lines/chords; positive/negative lyric offsets are evaluated against recording time; pauses freeze the cursor, seeks select the new line and unmeasured ranges do not invent highlighting. Native seek rounding snaps to the confirmed beat within 50 microseconds. Untimed lyrics remain visible without highlighting.

Validation: 21 lyric/position tests passed, covering fractional line boundaries, lyric offsets, adjusted anchors and quantized seeks. Browser reference playback highlighted First test phrase at bar 1 and Second test phrase at bar 2; paused seeks backward/forward selected the correct line, resume advanced it, and a one-beat Later nudge moved the highlight back with the grid. The transport was stopped after testing. This verifies the sync mechanism; it does not certify the accuracy of every retained song's lyric timestamps.

## Song library status icons

Added headphones (reference) and book (lyric sync) icons at the end of each desktop Status cell. Readiness labels distinguish missing reference, unavailable status, missing matching map, unverified timing, missing/untimed/partially timed lyrics. Active reference rows poll status to show playing, muted, paused or audio-only lyric waiting. Hover and keyboard focus expose text; screen readers get full labels. Amber denotes available but unverified timing, accent active playback, grey missing/unavailable. These are playback/readiness indicators, not certification of acoustic alignment.

TypeScript/Vite build passed. Browser inspection confirmed cluster placement and readiness labels, then reference playing and lyric waiting for an audio-only passage during active playback. Test playback was stopped.

Status icons are now keyboard-accessible buttons. Headphones selects the song, opens Playback with Reference selected and focuses the alignment area; book selects the song and opens Lyrics. Both stop row-click propagation and respect the existing unsaved-draft guard. Neither starts playback. Browser checks confirmed both destinations and idle transport; TypeScript/Vite build passed.
