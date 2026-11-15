# XR18 Studio UX and UI review

Reviewed 31 October 2026. Priority: fast, clear operation, with every feature usable on desktop, tablet and phone.

The application has a good foundation: a coherent dark theme, familiar mixer controls, a persistent transport, and a clear way back to live inputs. I would keep that identity. The biggest improvement would come from giving the current task more space and reducing the amount of navigation, explanation and management UI above it. On phones, the application often fits the width but still makes the operator scroll before they can work.

There are also confirmed defects to address first: navigation becomes inaccessible on a landscape phone, System & recovery overflows narrow screens, and dialogs can hide errors and keyboard focus.

This is a review, not a redesign implementation. Application code and the installed release were not changed.

## Evidence and coverage

The running Pi interface was inspected without changing its recordings, routing, levels, sharing, clock, power or update settings. Its System screen reported `studio-20261031-group-ceiling`. The loaded asset names matched the repository's built UI: `index-DcR-NEuz.js` and `index-jIGPXVnw.css`. This identifies the assets inspected; it is not an independent byte-for-byte deployment verification. Local source was inspected at commit `74764a299abf986854ff9c3a9d38ec86a9113347`.

All seven workspaces were inspected at desktop 1440×1000, tablet portrait 768×1024, tablet landscape 1024×768, phone 390×844, small phone 360×640, landscape phone 844×390, and narrow reflow 320×640. Measurements cover those 49 workspace/viewport combinations plus System & recovery at each size: **56 recorded checks**. These are browser viewport checks with desktop pointer behaviour, not physical touchscreen tests or actual browser zoom tests.

| Area | Additional views inspected |
| --- | --- |
| Record | Idle, armed and recording states; meters and input selection; simulated save and Library result |
| Soundcheck | Populated sections and waveforms, custom loop controls, channel matching/live microphone table, section editor, routing review, simulated playing and paused states |
| Room Control | Groups, inputs, saved mixes, Main destination, member library, saved personal mix details and paired-phone list |
| Library | Sessions/takes, selected take and notes, catalog/search/playlists, populated Trash, empty incomplete-recording recovery view, deletion confirmation |
| Shows | Empty live checklist; simulator checklist with imported sections, checked status and filtering; show creation dialog |
| Mix & Export | Inputs, groups, master, expanded export controls, saved mix and outdated preview states |
| Setup | All three sections, including connection, audio check, storage, backup settings, date/time, release selection, power and editing recovery |

Active recording and playback checks used the existing demo script with synthetic audio and a loopback-only simulated console. Recording produced a complete simulator take; looping playback continued into Room Control; Pause, Resume and Return Live were exercised. A simulator-only show imported three sections and correctly hid the checked item. The simulator's Move to Trash operation returned `[Errno 22] Invalid argument`; its cause was not established, and successful deletion/restore is **not** claimed.

Backup restore, incomplete-audio recovery completion, personal mix recall/pairing completion, updates, shutdown, clock changes and sharing changes were not executed. Their available interfaces and relevant source were reviewed. Physical iOS/Android gestures, virtual keyboards, screen-reader operation, text enlargement and hardware reliability still need separate qualification.

Evidence labels below mean: **Observed** = visible browser behaviour or measured geometry; **Source** = implementation inspection; **Recommendation** = design judgement. Priorities are review judgements: **P1** blocks access or hides important feedback; **P2** slows or confuses common work; **P3** improves consistency and finish.

## Application-wide recommendations

| Priority | Recommendation | Why it matters |
| --- | --- | --- |
| P1 | Make navigation work with both narrow widths and short heights. Use a compact current-workspace header and an explicit screen menu on phones and short landscape windows. | Width-only adaptation currently leaves destinations outside the visible sidebar. Every feature needs a reachable route. |
| P1 | Give every dialog its own error area, accessible name and reliable focus handling. Reserve space for its fixed actions when scrolling focused fields. | A failed action can look unresponsive, and keyboard users can lose sight of the control they are operating. |
| P2 | Put the operational controls first. Make playback details, history, group creation and maintenance tools secondary to the current task. | Phone Room and Mix faders begin below the opening viewport. This is a workflow problem even when there is no horizontal overflow. |
| P2 | Use one shared context and transport language: session/take, transport state, playback mode and destination. | The application has several related but separate concepts: selected audio, active audio, live routing, multitrack soundcheck, stereo audition and browser preview. Consistent wording reduces the need to remember their differences. |
| P2 | Adapt workflows as well as columns. Use sequential selection/detail views for Library and member profiles on phones; a compact show selector above the checklist; a focused channel editor for mixing. | Stacking the full desktop interface creates very long pages. Every function can remain available without showing every panel at once. |
| P2 | Increase the size of important labels and touch targets. Keep numeric entry and non-drag alternatives. | Record status labels are styled at 7px and channel-name fields at 11px; input checkboxes measure 17×17 CSS px. Those choices make quick identification and selection harder. Small targets alone do not establish a WCAG failure because spacing exceptions may apply. |
| P2 | Show meaningful progress and distinguish loading, saving, empty, failed and unavailable states. | Brief empty/incomplete messages and raw command names can make normal waiting look like failure. Disabled controls should have a nearby reason and next step. |
| P3 | Standardize colour meaning, instrument graphics, spacing and secondary toolbars. | Coloured channel headers, emoji instruments, shaded fader caps and line icons currently use different visual languages. A small shared design system would make the app feel more deliberate. |

### Recommended visual direction

Keep the charcoal background and restrained mint accent. Use mint for the main action and selected controls, amber for routing cautions and recovery, and red for recording state or destructive confirmation. Always pair colour with text or an icon. Keep channel colours separate from operational status; make a group's identity consistent wherever that group appears.

Use one sans-serif family for the interface and a monospace face for time and level values. Proposed design defaults are 16px body/form text on phones, 14px desktop body text, and 12px or larger for useful supporting labels. These are usability recommendations, not WCAG-prescribed font sizes. Reserve tiny uppercase text for nonessential decoration. Increase readability by removing decoration before reducing type or control size.

Use a shared spacing scale, such as 8/12/16/24px, and one treatment for panels, tabs, button groups and dialog actions. Reduce repeated uppercase introductory labels and large empty panels. Keep the familiar vertical fader interaction, but simplify its surrounding chrome and replace the mixed instrument emoji/symbol set with consistent graphics and readable names.

For touch, target 44×44 CSS px for frequent actions and icon hit areas. The visible icon or checkbox can remain smaller. This is a proposed product target; WCAG 2.2 AA's minimum target-size criterion uses 24×24 CSS px with specified exceptions. See [W3C target-size guidance](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum).

## Confirmed defects

### N1 — Landscape navigation hides destinations — P1

**Observed:** At 844×390 the desktop-style sidebar remains fixed. Mix & Export starts at y=410 and Setup at y=466, both below the viewport. The sidebar's content is taller than its container and its vertical overflow is `visible`, not scrollable. Attempting to scroll over it moved the page without revealing those links. Direct URLs were used to finish inspecting those screens.

**Correction:** Switch to the compact navigation when height is constrained as well as when width is narrow. Keep all seven screens in the screen menu. Independently ensure that a sidebar's navigation can scroll within the available height, with its branding and connection footer unable to push destinations out of reach.

**Acceptance:** At 844×390 and when a desktop window is shortened, every destination is reachable through visible navigation without changing orientation or entering a URL.

![Landscape phone navigation clips lower destinations](assets/ux-review-2026-10-31/phone-landscape-navigation-clipped.png)

### T1 — System and recovery causes whole-page horizontal overflow — P1

**Observed:** At a requested 390px viewport the document's usable width was 375px and its scroll width was 408px. At 360px and 320px the usable widths were 345px and 305px, while scroll width remained 408px. The appliance content and prepared-release selector extend beyond their panel. Other primary workspace views in the recorded matrix did not produce whole-document horizontal overflow.

**Source:** The narrow appliance grid changes to `1fr`. The release selector and its inner container both measured 373px wide despite the smaller outer panel, pointing to intrinsic-width sizing.

**Correction:** Make the grid and its children shrink within their container, bound the select to the available width, and wrap long supporting text and release identifiers. Do not hide the overflow globally: that would conceal information rather than make it usable.

**Acceptance:** All Setup sections fit the document width at 320, 360 and 390px with real release labels. Intentional table or waveform scrolling must remain inside its own region. [W3C reflow guidance](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html) explains the narrow-width requirement and exceptions for genuinely two-dimensional content.

![System and recovery overflows the phone panel](assets/ux-review-2026-10-31/phone-setup-system.png)

### D1 — Failed dialog actions can hide their error — P1

**Observed in the simulator:** Move to Trash failed with `[Errno 22] Invalid argument`. The confirmation stayed open with no inline failure explanation. The error appeared in the page-level alert behind the native modal. After closing the dialog, the alert was also above the current scroll position; scrolling to the top revealed it. This confirms a feedback problem; it does not establish the cause of the simulator's storage error or a failure on the Pi.

**Source:** The shared application alert is outside the Library dialog. The section editor already has a useful pattern: it retains its form and supplies an inline save-error message.

**Correction:** Put failures inside the active dialog, preserve the draft and provide a clear next step. Show a plain-language message and keep the raw diagnostic under Details. After an uncertain operation, refresh the item's state before offering a retry; do not automatically replay it.

**Acceptance:** A rejected request produces visible, announced feedback inside the open dialog. The user can tell whether to retry, reload or cancel without closing the dialog to discover what happened.

![Failed action leaves the dialog without a visible error](assets/ux-review-2026-10-31/sim-phone-dialog-error-hidden.png)

![The simulator error becomes visible after closing and scrolling up](assets/ux-review-2026-10-31/sim-phone-error-revealed.png)

### D2 — Sticky dialog actions cover keyboard focus — P1

**Observed in the simulator:** At 390×500, tabbing through Edit section focused Set end at playhead at y=452–487. The sticky action area occupied y=428–487, covering that control. This short viewport is a constrained-height test, not an actual virtual-keyboard test.

**Correction:** Give the scrolling form enough scroll padding/margin to account for both sticky header and actions, or use a separate scrolling body between them. Keep the whole focused control and its focus ring visible.

**Acceptance:** Tab and Shift+Tab through every field and button at 390×500 and short landscape sizes. No focused control disappears beneath fixed content. See [W3C focus-not-obscured guidance](https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-minimum.html).

![Focused section action is covered by the sticky footer](assets/ux-review-2026-10-31/sim-short-dialog-focus-obscured.png)

### D3 — Dialog naming and focus return are inconsistent — P2

**Observed and Source:** The Library Trash confirmation appears in the accessibility tree as an unnamed `dialog`, although its heading is visible. The Library's separate dialog component lacks the accessible naming used by the shared Modal. Closing Edit section with Escape left focus on the page body in the simulator instead of its opening Edit button.

**Correction:** Consolidate dialog behaviour, associate each title with its dialog, and return focus to the opening control when it still exists. Use a sensible nearby fallback when the opener has been removed. Apply the same rule to rename, delete, history, backup and profile dialogs.

## Screen-specific usability findings

The following are improvements to observed layouts and interactions. They are not claims that the underlying audio or storage behaviour is incorrect.

| ID / priority | Screen and evidence | Impact | Recommended correction |
| --- | --- | --- | --- |
| R1 / P2 | **Record — phone/tablet.** At 390×844 the first input strip starts around y=731, with the idle transport starting at y=773. Its name and meter are below the opening view. The explanation that meters activate when armed is after the entire input bank. | An operator can see Arm without seeing the inputs or understanding why meters are blank. | Compact the destination and health summary. Put “Arm to check input meters” next to Arm. Offer a compact input checklist/meter list on phones, with a selected-input filter and a clear route to all 18 inputs. |
| R2 / P2 | **Record — all sizes.** Input selection uses 17px checkboxes; unselected strips dim their names along with the rest of the strip; 7px status captions and 11px name fields carry useful information. | Choosing and identifying channels takes more effort, especially at arm's length. | Make the number/name selection header a generous target, keeping name editing a separate intentional action. Keep names readable when unselected and state selection in ordinary text. Preserve the existing selection locks while armed/recording. |
| R3 / P2 | **Record — all sizes.** The overwrite target is small supporting text while Arm new and Arm overwrite sit together. The existing separate Start overwrite step is a useful safeguard. | The destination needs more attention than the visual hierarchy gives it. | Include the target in the overwrite action or an adjacent explicit summary. Keep the two-stage arm/start flow and make the armed destination prominent. No extra routine confirmation is needed for Arm new. |
| S1 / P2 | **Soundcheck — phone/tablet.** Seven named sections plus Whole take occupy a large pad grid above the timeline. At small-phone size even the section choices are below the opening view. | Switching passages and editing timing require too much vertical travel. | Introduce clearly labelled Perform and Edit views. Perform shows compact section choices, previous/next and transport; Edit prioritizes waveform and precise time fields. Keep every section and editing function available in both device classes. |
| S2 / P2 | **Soundcheck — all sizes.** The large heading is the take name; the workspace name is reduced to an uppercase eyebrow. The routing review directs listening-level changes to X AIR although Room Control is available. | Orientation and the next useful action are less consistent than on the other screens. | Keep Soundcheck visible as the workspace title, with session/take as its context. Link to Room Control from routing guidance while retaining accurate advice about original-track playback levels. |
| C1 / P2 | **Room Control — phone/tablet.** First faders start around y=970 on the 390×844 phone. In tablet landscape they start at y=636 and extend 270px, while the transport begins at y=690. | The main purpose of this screen is largely below the first view. | Use a compact, collapsible playback panel during mixing. Make control height respond to available height. On phones, provide a readable channel bank and a focused full-control channel editor; keep destination and master level visible in a compact header. Preserve current fader scale and group behaviour. |
| C2 / P2 | **Room Control — groups/inputs and saved mixes.** Live settings, retained base values and group effects are explained in small secondary text. Saved mixes and personal member mixes use different destinations and preservation rules. | Users must infer which value they are changing and what a recall will affect. | Keep the effective level primary, explain Base on demand, and label the current destination consistently. Every recall preview should prominently identify destination, affected controls and the preserved master. |
| L1 / P2 | **Library — phone/tablet.** Three desktop panes become vertically stacked. At 390×844 the selected take panel starts around y=1004. The session title wraps beside management buttons; the delete icon can end up on an orphan row. | Browsing and opening a take require scrolling between related selections and actions. | Use a phone sequence: session picker → takes → take details, with an explicit back path. Put Open in Soundcheck and Mix actions close to the selected take. Move rename/delete into a labelled management menu; use take cards on phones instead of a horizontally scrolling table. |
| L2 / P2 | **Library catalog/Trash — observed and Source.** Before data arrives, Find can display No matching recordings and Trash can display zero/empty even though the loaded result contains recordings or Trash items. The initial catalog is an empty array without a distinct loading state. | Brief or failed reads can look like missing recordings. | Render loading explicitly; display an empty/no-match state only after a successful response. Retain existing results during refresh and explain a failed read without presenting emptiness as authoritative. |
| L3 / P2 | **Library/catalog — all sizes.** Find session, Search takes and Search all sessions are split across views. Catalog Open does not name its destination. Playlists share a long catalog view. | Search scope and the result of an action require extra interpretation. | Keep session/take browsing, but expose a consistent search with an explicit current-session/all-sessions scope. Label catalog actions Open in Soundcheck. Give playlists a clearly selected editing context on small screens. |
| H1 / P2 | **Shows — phone.** The show list, management controls, description and history appear before the checklist. A populated simulator checklist uses large cards with status, edit, reorder and open controls on each row. | The operator reaches administration before the work they came to check. | Use a compact show selector and progress summary above the checklist. Keep status and Open section prominent; put edit/reorder tools in an explicit Organize mode. Keep the distinction that checking an item does not start audio. |
| M1 / P2 | **Mix & Export — all sizes.** Export is inside a collapsed disclosure. Mix saved can be visible at the same time as an Outdated preview badge. The faders share Room Control's vertical-space problem. | A central task is easy to overlook, and two valid statuses can sound contradictory. | Provide clear Mix and Export views. Use separate labels such as Settings saved and Export needs updating; put Generate preview and subsequent downloads in a visible export workflow. Keep console audition distinct from browser preview and exports. |
| M2 / P2 | **Mix & Export — all sizes.** The context describes Main LR while the master strip describes USB 17–18. Inputs in the same group can have different colour identities across desks. | Technical routing and audible destination are not expressed consistently. | Use one destination description, with USB mapping as secondary detail. Keep group identity consistent across groups, inputs and related views without depending on colour alone. |
| T2 / P2 | **Setup — all sizes.** Routine readiness, advanced release administration, recovery and power actions have similar visual weight. Clock guidance is several steps away from Record. | Important preparation competes with occasional maintenance. | Surface a concise readiness summary near Record, including clock attention only when relevant. Keep Setup's sections, but distinguish checks, configuration, maintenance and power. Explain why unavailable actions are disabled. |
| PR1 / P2 | **Member profiles — phone.** Member list, saved mixes/paired phones and selected mix details all stack. Recall destination appears in the lower detail panel. | Recall context is far from the initial selection. | Reuse the Library selection/detail pattern with a clear back path. Keep the chosen member, mix and Aux destination together in recall preview. Preserve the existing explicit preview and master-preservation behaviour. |
| G1 / P2 | **Shared state feedback — all sizes.** Busy labels expose command terms such as stop, shows and return live. Immediately after simulated Stop, Library briefly showed the pending take as incomplete before it became complete. | Normal finalization can look like a failed recording, while unrelated controls dim without a clear explanation. | Use human-readable states such as Saving take… and Restoring live inputs…. Distinguish a finalizing take from an interrupted/incomplete one. Keep the active destination visible while processing. |

Desktop Library has the clearest existing selection hierarchy and is a useful starting point for shared browsing patterns:

![Desktop Library selection and details](assets/ux-review-2026-10-31/desktop-library.png)

The phone Room screen shows why fitting the width is only part of responsive usability:

![Phone Room screen with the channel bank below the opening view](assets/ux-review-2026-10-31/phone-room.png)

## Phone and tablet design specification

Keep full functionality on every device. Make the presentation follow the task and available space.

| Area | Phone default | Tablet default |
| --- | --- | --- |
| Navigation | Current workspace plus a labelled screen menu. All seven destinations remain directly available in that menu; avoid relying on a horizontally scrolling row. | Show the full labelled navigation when space permits; use the same compact menu for short or constrained windows. |
| Transport and status | One compact persistent transport with state, active take, time and relevant actions. Keep Return Live reachable and display actionable connection/routing problems. Put expanded diagnostics behind Status. | Retain the same control language. Expand context when there is room without duplicating large playback panels. |
| Recording | Compact readiness and destination, then input list/meters. Make selecting inputs practical before arming; show the exact armed target and frozen inputs afterward. | Use a denser meter grid while keeping names readable and selection targets generous. |
| Mixing | Compact playback by default, horizontal channel browsing, a focused channel editor, and a compact master readout that opens full master controls. Avoid requiring a precise drag to perform an essential action. | Keep several full strips and a separate master visible. Adjust strip chrome and fader-well height for landscape windows. |
| Soundcheck | Perform/Edit views with compact section selection and direct time-entry alternatives. Keep play/pause and Return Live available while editing. | Let sections and timeline share space when useful; avoid making the pad grid dominate the entire working height. |
| Library and profiles | Sequential selection/detail navigation with preserved search and selection when going back. | Use two panes when they fit; add a third only when each pane remains useful. Do not switch to a long single column simply because the viewport crosses one global breakpoint. |
| Shows | Selected-show summary, progress and checklist first; management in Organize mode. | Keep a compact show selector alongside the checklist when it fits. |
| Dialogs | Constrained header + scrolling body + action area, with focus-aware scrolling and inline errors. Keep all controls available at short heights. | Use the same structure; distribute fields into columns only when their labels and touch controls still fit comfortably. |

Numeric fader entry, section time fields and reorder buttons are useful existing alternatives to dragging. Preserve them and make them easier to discover. Keyboard access alone does not replace a non-drag pointer option; [W3C dragging guidance](https://www.w3.org/WAI/WCAG22/Understanding/dragging-movements.html) explicitly discusses that distinction.

Check text and control contrast against their actual composed backgrounds, including dimmed channel strips. No comprehensive contrast pass/fail result is claimed here. The relevant text benchmark is [W3C contrast guidance](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html); inactive controls have different treatment from useful supporting text.

## Improvement roadmap and verification

| Stage | Work | Exit criteria |
| --- | --- | --- |
| 1 — Restore access and feedback | N1, T1, D1 and D2, followed by D3. Fix navigation, narrow Setup width, modal errors, focus visibility and focus return. | All destinations are reachable in short landscape; no whole-page overflow in Setup; rejected modal actions explain the result in place; every focused dialog control stays visible and focus returns to a useful place. |
| 2 — Make common tasks faster | Compact Record/Room/Mix hierarchy; Soundcheck Perform/Edit; phone Library/profile detail navigation; checklist-first Shows; clearer saved/export/finalizing states. | On representative phones/tablets an operator can identify the destination, reach the main task and see the active transport without repeatedly moving between distant panels. Every existing function remains reachable. |
| 3 — Apply the shared visual system | Typography, spacing, target areas, instrument graphics, colour meaning, consistent toolbars and supporting copy. | Shared components look and behave consistently, useful text remains readable, and control density never comes at the expense of access. |

For implementation acceptance, repeat the recorded viewport matrix with populated and empty data, long names and long release labels. Include idle, armed, recording, finalizing, playing, paused, failed and disconnected states. Test keyboard navigation and focus in both page content and dialogs, including rejected actions while a dialog is open. Test text enlargement and actual browser zoom separately from the 320px viewport check.

Then qualify on physical iOS Safari and Android Chrome, using both a phone and tablet where available: horizontal and diagonal swipes over faders, deliberate vertical adjustment, pinch zoom, orientation changes, virtual keyboards, numeric entry, long dialogs and safe areas. Viewport screenshots cannot establish those behaviours. Keep hardware recording/routing qualification separate from this UI acceptance work.

The existing protection around transport, explicit overwrite preparation, saved routing, recall previews and revision conflicts should remain intact through the redesign. There is no reason for these presentation changes to alter audio processing, fader calculations, recording/storage contracts or public APIs.

## Review artifacts

- Selected screenshots, [viewport measurements](assets/ux-review-2026-10-31/viewport-checks.json), [dialog focus measurements](assets/ux-review-2026-10-31/dialog-focus-checks.json) and [simulator observations](assets/ux-review-2026-10-31/simulator-observations.json) are stored with this review.
- The complete local screenshot gallery is `artifacts/ux-review-20261031/index.html`, beside its raw snapshots. That directory is ignored by Git; selected evidence under `docs/assets/` is retained with the report. Gallery links and image files were checked locally. Its interactive filters were not browser-verified because browser policy blocks local file URLs.
- Relevant implementation evidence: [application shell and Library dialog](../frontend/src/App.tsx), [shared Modal](../frontend/src/Modal.tsx), [layout styles](../frontend/src/style.css), and [catalog loading](../frontend/src/LibraryTools.tsx).

No application changes were made, so no application build or regression suite was required for this documentation-only result. The browser and simulator checks above are the validation performed; they are not a full accessibility certification or hardware reliability test.
