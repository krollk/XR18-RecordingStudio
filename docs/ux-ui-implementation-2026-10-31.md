# UX and UI implementation — 31 October 2026

Implemented the application changes from the [UX/UI review](ux-ui-review-2026-10-31.md), including the shared visual system and phone/tablet workflows. The production UI bundle is rebuilt in `studio/static/ui`. Deployed to the Pi on **1 November 2026** as **studio-20261101-ux-ui**, retaining studio-20261031-group-ceiling for rollback. See the [installation verification](verification.md).

## Recommendation coverage

| Review item | Result |
| --- | --- |
| N1 — Navigation | Compact current-screen header and labelled screen menu at narrow widths **or** short heights. All seven workspaces are available. The desktop sidebar also scrolls independently. |
| T1 — Narrow Setup | Shrinkable grid tracks, bounded selects and wrapping appliance content replace intrinsic-width overflow. Tables and channel banks keep their intentional local scrolling. |
| D1 — Dialog errors | The shared dialog announces new request errors inside its scrolling body, scrolls them into view and retains the form. Technical diagnostics sit under Details. Requests are not replayed automatically. |
| D2 — Focus visibility | Header, scrolling body and footer have separate layout areas. Submit buttons remain associated with their form. The action area cannot cover focused fields. |
| D3 — Dialog semantics | Every shared dialog has a title association, native modal focus containment and opener focus restoration. Route changes focus the new workspace. Escape respects the owning form's close logic; nested Escape closes only the top dialog. |
| R1 — Record hierarchy | Compact destination and health summary, meter guidance before the inputs, phone checklist/meters and a selected-input filter with a route back to all inputs. |
| R2 — Input readability | Generous name/number selection labels, readable unselected names, ordinary state captions and intentional name editing in a dialog. Armed/recording selection locks remain. |
| R3 — Overwrite clarity | The replacement action names its exact take. The separate arm/start steps remain, with the armed target and frozen inputs visible. |
| S1 — Soundcheck workflow | Perform and Edit views separate compact passage selection/transport from sections, waveforms and precise timing tools. The existing state remains mounted when switching views. |
| S2 — Soundcheck context | Soundcheck is the workspace title; the take is context. Routing review points to Room Control for listening levels. |
| C1 — Room and Mix density | Playback and management tools are collapsible. Phone channel banks have focused editors, compact master readouts and full master controls. Numeric entry and pointer step buttons supplement dragging. |
| C2 — Level and recall meaning | Destination and effective level stay prominent. Base values remain labelled. Recall previews identify their destination, affected levels and preserved output master. |
| L1 — Library browsing | Phone Sessions → Takes → Details navigation, take cards, nearby opening actions and labelled management disclosures. Tablet layouts use two useful panes before expanding to three. |
| L2 — Library feedback | Catalog, Trash and recovery reads distinguish loading, refresh failure and confirmed empty results. Refresh retains previously loaded results. |
| L3 — Search/playlists | Explicit current-session/all-sessions scope, Open in Soundcheck labels, and a separate phone playlist context. Switching catalog contexts preserves search. |
| H1 — Shows | Compact selected-show control, progress and checklist first; edit/reorder/history move into Organize. Status and Open section remain the operating controls. |
| M1 — Export | Mix and Export views, separate Settings saved and Export needs updating/ready labels, visible generation/download workflow and a distinct browser preview. |
| M2 — Destination/identity | Main LR is the audible stereo destination; USB mapping remains secondary where relevant. Shared group colours and SVG instrument graphics keep identities consistent across desks. Stereo playback and mix audition are identified in the persistent header. |
| T2 — Readiness/maintenance | Setup readiness summary, relevant clock guidance beside recording, compact status diagnostics and explanations for unavailable appliance/transport actions. |
| PR1 — Member profiles | Phone Members → Mixes/Phones → Details steps with an explicit back path. Existing recall preview, Aux destination and master-preservation protections remain. |
| G1 — Shared state | Friendly operation labels, Saving take instead of premature incomplete status, retained destination while saving and visible connection/system attention. |
| Shared style | Charcoal/mint identity retained; shared spacing, larger useful text and common touch targets; consistent SVG instruments and group colours. Status uses text as well as colour. The fixed transport's measured height determines content clearance. |

The implementation changes presentation and client interaction. It does not change audio processing, group calculations, storage formats or public API contracts. The demo launcher now accepts an optional drive and port so acceptance work can use an isolated Linux test drive.

## Verification

- Production TypeScript/Vite build passed. Vite reports the existing React Router `use client` directive warning; the bundle builds successfully.
- All **284 Python/native tests passed** in the Linux environment.
- All **26 Node tests passed**, covering touch intent, group levels, live commands, preferences, room meters and time fields.
- The isolated touch fixture also builds with the new shared CSS. Its synthetic browser suite was **not rerun successfully**: the browser could not reach the separate fixture server. No synthetic-browser pass is claimed for this implementation.
- The initial implementation viewport matrix recorded **56 checks**: all seven workspaces plus System & recovery at 1440×1000, 768×1024, 1024×768, 390×844, 360×640, 844×390 and 320×640. None had whole-document horizontal overflow. [Measurements](assets/ux-implementation-2026-10-31/viewport-checks.json) include actual dimensions.
- Later phone checks exercised the final dialog, checklist and playback-label changes. A final full-matrix rerun was attempted, but the viewport tool stopped changing the actual 390×844 viewport. Those incorrectly sized attempts are excluded from the retained matrix; the 56-check file describes the earlier implementation pass, not a new final-bundle pass.
- **Deployment follow-up, 1 November:** the installed final bundle passed the full 56-check matrix, with actual dimensions verified on every check and no whole-page overflow. The Pi's real release labels were included at 320px. All seven compact-menu destinations were reached at 844×390. [Final installed measurements](assets/ux-implementation-2026-10-31/installed-responsive.json).
- At 390×500, keyboard navigation through the section editor kept the tested focused controls visible. Escape returned focus to Edit section Snare. [Focus measurements](assets/ux-implementation-2026-10-31/dialog-focus-checks.json).
- Final nested-dialog check: Escape from the pan editor left the channel editor open and focused its Pan button; a second Escape closed the channel editor and focused its channel-title button.
- Final disconnection check: after stopping the simulator, Library retained its loaded results, disabled mutation/open actions and showed Reconnecting in both status and transport. The restarted simulator had also returned System ready before the final shutdown. No browser console errors were reported in the final tab check.

Simulator workflow checks used synthetic audio, a loopback-only console and a separate Linux drive:

| Flow | Observed result |
| --- | --- |
| Record | Arm locked input selection; Start recorded; Stop showed Saving take with the destination retained; Library displayed a complete 18-track take. |
| Failure feedback | Renaming a take to an existing name left the rejected draft in the open dialog and displayed the error there. |
| Trash | The new simulator take moved to Trash and restored successfully. This supersedes the earlier review's unsuccessful Trash test on the Windows-mounted demo drive; it does not claim a Pi hardware test. |
| Mix | Numeric level change saved; Undo restored it. Group creation, ±0.1 dB steps, Off and Restore worked. Group level was returned to its starting value. |
| Export/playback | Preview generation reached Export ready with WAV/MP3 links. Rendered stereo reached Playing, Pause reached Paused, and Return Live restored live input context. The final header identified Stereo playback → Main LR. |
| Shows | Created a show from three sections, checked Snare and verified Hide checked. Organize exposes management controls. |
| Library | Phone browsing, explicit search scope, confirmed no-match state and returning from Playlists with the search retained; clearing the search restored both test takes. |
| Profiles | Created a simulator member with a long display name; phone navigation moved to its library and back to Members without page overflow. No external phone pairing or personal-mix upload was performed. |

No live mixer settings or recordings were changed by these acceptance flows. Updates, power, clock changes, backup restoration and physical routing were not exercised. The simulator, synthetic engine and fixture server were stopped after testing; the process check found none remaining.

## Screenshots

Final phone Room layout, with the destination and master above the channel bank:

![Phone Room controls](assets/ux-implementation-2026-10-31/phone-room-final.png)

Focused channel editor with numeric entry, step buttons and pan access:

![Focused channel editor](assets/ux-implementation-2026-10-31/phone-focused-channel.png)

Checklist operating view:

![Phone checklist](assets/ux-implementation-2026-10-31/phone-shows-final.png)

## Remaining qualification

Physical iOS Safari and Android Chrome phone/tablet tests remain: fader and diagonal swipes, virtual keyboards, pinch zoom, orientation changes and safe areas. Actual browser zoom, text enlargement, assistive technology and a comprehensive composed-background contrast audit are also outstanding. Real prepared-release labels were subsequently checked on the installed Pi at 320px. Browser viewport checks establish layout at the recorded dimensions, not physical-device or hardware reliability.

Raw local captures are in ignored `artifacts/ux-implementation`. Selected screenshots and the valid initial matrix are retained beside this report. Existing touch qualification guidance remains in [touch-review.md](touch-review.md).
