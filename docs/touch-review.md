# Touch control review — 25 October 2026

## Changes under review

- Shared input, group and master faders distinguish vertical adjustment from horizontal/diagonal browsing. Initial finger movement establishes intent; it does not jump the fader to the touched point. The existing scale, Off semantics and group calculations are retained.
- Browser horizontal panning and pinch zoom are permitted over faders. Touch taps and double taps do not change levels. Mouse double-click still resets to unity; keyboard and numeric input remain available.
- Only an edited control commits. A tap, cancelled swipe, subsequent blur or lost capture does not create an extra save/lease. Cancellation after a deliberate edit commits the last audible value once.
- On coarse-pointer devices, pan opens a separate editor. Hybrid-device touch taps on the desktop pan range open that editor; swiping over the range leaves pan unchanged. Mouse users keep the inline range.
- Disabled controls clear pending gesture bookkeeping to avoid applying an old edit after reconnection.

## Verification so far

- Production TypeScript/Vite build passed.
- 23 Node logic tests passed, including six gesture cases for jitter, diagonal/horizontal intent, relative travel, second fingers, bounds and Off.
- 12 synthetic browser-event tests passed using the real React components. These cover taps, swipe cancellation, diagonal movement, double taps, single commit, cancelled deliberate drags, multiple pointers, Off/restore, disabled controls and pan protection.
- Mouse drag changed the fixture fader and produced one commit at phone viewport size.
- All 200 existing Python/native regression tests passed in 51.73 seconds.

The isolated fixture is `frontend/touch-check.html`, built with `frontend/tests/touch-vite.config.ts`. It has no API or console connection and is excluded from the production bundle. It displays pointer type/trust, edit counts and bank scroll offset so native browser gestures can be distinguished from synthetic handler checks.

Native touch-emulation and production simulator checks remain pending. The Pi is still on `studio-20261025-r2`; no deployment is claimed by this report yet. Physical iOS/Android qualification and the deferred two-hour recording test are separate.
