# XRSM-6 — Hands-free Showtime

Implemented 15 November 2026. Not deployed; rehearsal acceptance remains pending.

Showtime requests browser fullscreen and falls back to the viewport when unavailable. Its dedicated stage view hides setup and editing. Current lyrics dominate the centre with nearby context, supporting chord changes, section/bar/beat indicators and song progress. Existing clock and reference-position helpers provide timing; no content or timing maps are rewritten.

Browse lyrics intentionally starts with following paused. Resume following returns to the current timed line. Untimed lyrics follow known sections without guessed line timings. Missing lyrics retain timing/chord guidance. Stale updates hold the last position with a warning. Large content loses surrounding context before the current lyric shrinks; exceptionally long content is flagged for explicit Browse access. Play/Stop and reference Pause/Resume reuse existing actions. Escape and Exit restore focus without stopping playback.

## Design references

- [OnSong performance tools](https://onsong.app/docs/features/performance/): timed teleprompter and timeline events.
- [Playback / ChartBuilder](https://helpcenter.multitracks.com/en/articles/4944485-playback-user-guide): automatic section following and highlighting.

These are product references, not an exhaustive ranking.

## Verification

- TypeScript and Vite production build passed. Existing React Router directive warnings remain.
- `node --test tests/lyric-timeline.test.mjs tests/song-clock.test.mjs tests/reference-position.test.mjs`: 30 passed. Coverage includes pickups, fractional changes, tempo/meter changes, offsets, stale clocks, count-in, completion, reference pause and seek.
- `node tests/showtime-browser.mjs`: local synthetic fixture checks at 1440×900, 1024×768, 768×1024 and 844×390. Checks progression, Browse/Resume, stale hold, Escape/focus restoration, untimed sections, oversized content and reachable controls. Set PLAYWRIGHT_MODULE to an installed Playwright module URL and CHROMIUM_PATH if using an existing Chromium binary.
- Screenshots in ignored `artifacts/xrsm-6/`; desktop and tablet screenshots inspected. This is fixture-based visual verification, not a real-song rehearsal or independent musical-accuracy check.

## Remaining acceptance and release work

Real-song dense-chord testing on the rehearsal tablet, native fullscreen behaviour on target devices, touch and reduced-motion checks, and practical band readability acceptance remain pending. No device deployment or hardware playback validation was performed. Existing uncertain musical timings remain uncertain.

The build updates the repository's tracked static UI bundle. A future authorised release should retain the previously installed release and verify rollback to it. No deployment rollback has been exercised for this change. Jira remains In Progress until remaining acceptance is completed or explicitly waived by the owner.
