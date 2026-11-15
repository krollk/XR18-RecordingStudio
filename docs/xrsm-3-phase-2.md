# XRSM-3 phase 2 — reference playback implementation

Phase 3 subsequently fixed sample-boundary navigation, verified physical playback and deployed the integrated build with a tested rollback. See [phase-3 results](xrsm-3-phase-3.md). The phase-2 status below records the implementation handoff before that rollout.

Implemented in the working tree on 14 November 2026. The Pi production release has not been updated. Deploy the matching backend, frontend and native engine together during phase 3; the backend rejects a native engine without reference-position support.

## User behaviour

Songs → Playback now has a Reference playback panel. It reports retained/missing audio separately from missing/unverified timing. Retain exact reference finds the original by its saved SHA-256 in the service's analysis folders and copies it to the recording drive. Saving an analysed song while idle also attempts retention. A missing asset never causes another recording to be substituted or arrangement edits to be discarded.

Timing maps are explicitly imported as JSON, tied to both the exact recording and arrangement structure. Imported maps are always unverified, even if an input file claims otherwise. Playback requires acknowledgement of that status. Existing BPM fits and affine source-clock estimates are not silently turned into verified beat anchors. Songs without a compatible map show a missing-map explanation and cannot start this mode.

Choose whether to hear the reference and/or mapped click before starting. Pause/resume and section-relative bar/beat navigation share the native source-frame cursor. Navigation offers only explicitly mapped positions. End-of-file stops playback. Count-in, spoken cues, tempo nudges and practice-BPM bypass do not apply; there is no time stretching. Ordinary click practice remains separate and available after stopping reference playback.

Changes to section IDs/order, lengths, meters or pulse convention invalidate the map association. The playing run keeps its immutable map while edits are made; changes affect the next run. Missing maps do not alter saved song structure. Inputs cannot be armed for recording while reference playback owns the transport.

## Storage and transport

`studio/song_reference_store.py` stores immutable originals and manifests under the mounted recording root's `.song-references/<audio-sha256>/`. Map filenames contain a structure fingerprint. Bytes are checked before reuse, copied through a staging file, synced and atomically published. All stored originals/maps are retained conservatively, including those needed by old arrangements; automatic garbage collection is intentionally absent.

Playback preparation creates a cached stereo WAV from verified original bytes and ordered beat anchors, in bounded processing chunks. Reference and click are mixed into the same output samples. The cache key covers map, sample rate and audio/click choices. A content hash verifies derived-cache reuse; damaged derived files are rebuilt from the verified original. Preparation runs only while idle and holds transport ownership. Longer references may require preparation time; the API never automatically retries a timed-out start.

The existing native WAV read-ahead transport performs playback on USB 17/18. Reference mode adds an audible source-frame cursor using ALSA delay, request/application epochs, pending-position reporting, and output queue reset on pause/seek. Generic recorded playback keeps its previous behaviour. The service takes the existing verified Aux-return route and restoration path. Failed startup stops the engine and restores returns.

Backups now inventory original reference bytes, manifests and timing maps, excluding regenerable playback WAVs. Song-only backups no longer require an unrelated completed take. Existing JSON song export still contains metadata rather than audio: moving that JSON alone does not transfer a baseline. Portable audio bundles and a dedicated song/reference restore UI are not implemented in this phase. Originals can be recovered from the verified backup files; existing recording restore remains take-specific.

## Timing map format

The panel's advanced format disclosure exposes the exact fingerprints and current section IDs. Example shape (replace placeholders with the actual identities):

```json
{
  "audio_sha256": "<original audio fingerprint>",
  "structure_sha256": "<current arrangement fingerprint>",
  "anchors": [
    {"seconds": 0.42, "section_id": "intro", "bar": 1, "beat": 1},
    {"seconds": 0.99, "section_id": "intro", "bar": 1, "beat": 2}
  ]
}
```

Times must increase and fall within the recording. Musical positions must be ordered, unique and valid for the section's meter/pulse convention. At least two anchors are required. No clicks are generated for absent anchors, and no tail is extrapolated. Import does not acoustically validate musical positions. Phase-1 raw model outputs still need an explicit, reviewed section/bar/beat association before import; there is no automatic migration of ambiguous historical timing evidence.

## Verification

- Linux native compilation succeeded with warnings enabled.
- The initial Linux regression group passed 64 tests: reference storage/render/transport, existing Songs, recording startup/auto-stop and buffered playback.
- After the final changes, all 12 reference-focused tests passed, covering exact-byte retention after cache deletion, corrupt assets, wrong recording/structure, invalid anchors, backup inclusion, recording exclusion, stale runs, variable click placement, cache reuse, native paused-position stability and seek acknowledgement.
- TypeScript and the production frontend build passed. Existing React Router module-directive build warnings remain.
- Browser checks used `scripts/demo_reference.py`, a temporary synthetic full-app fixture with a loopback OSC console and the new native engine in simulation mode. Unverified-map acknowledgement gated start. Pause held the displayed position, a seek to Intro/bar 3/beat 1 displayed exactly 4.92 seconds, resume advanced and paused again, and Stop restored ordinary practice. Changing Intro from eight to nine bars immediately marked the timing map missing and disabled reference start.
- Windows test execution exposed the existing read-only-file fsync incompatibility in recording commit tests; the corresponding Linux suite passed. No unrelated storage change was made to hide that platform difference.

The integrated phase-2 code has not yet been tested on the physical XR18 or deployed. Phase-1 hardware results apply to the isolated prototype, not automatically to this new integration. Phase 3 must verify the integrated queue flushing and UI-to-audio timing on the Pi, test failure recovery and long runs, validate musical anchors, and package installation/rollback evidence.
