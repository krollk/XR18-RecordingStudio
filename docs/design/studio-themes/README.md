# XR18 Studio theme workups

Open [the interactive desk](index.html) in a browser. The theme selector keeps your place in the current workflow. [Afterhours](index.html?theme=afterhours) opens the late-night console and [Daylight Console](index.html?theme=daylight) opens the light one. The three preview files run together from disk. All actions use in-memory fixtures, including recording, playback, routing and saved mixes. Reloading starts a new rehearsal.

These workups began with a review of the React UI at `f934a3a`. Afterhours reflects the owner's subsequent choice of a fresh late-night studio. Both appearances now also run across the real React application, including Shared Showtime. The original design notes below describe the fixtures. [Production implementation and verification](production.md)

## Afterhours

Afterhours is a digital desk for a dim rehearsal room. The deepest navy is reserved for meter wells. Cyan identifies live levels and editable gains. Violet identifies the section musicians are playing and the next cue.

- **Desk.** A midnight-blue navigation rail surrounds indigo panels and matte fader caps. Instrument names and channel colors stay together at the head of each strip.
- **Signal.** An 18-column display shows the simulated post-fader levels and names the loudest input in the workup. The production Room Control bridge uses the console's input feed, with 16 mono inputs and a single linked Aux 17/18 reading. Stereo output requires a separate verified source.
- **Capture and performance.** The recording clock reads cyan against a recessed face. Recording actions keep their red treatment. A violet cue field keeps the current section, next section and bar together.
- **Typography.** Use bundled Inter for names and instructions and tabular digits for gain, time and bar position. Signals are driven by data. Reduced-motion mode freezes the workup's simulated meter movement.

## Daylight Console

The reference is a cream enamel desk with printed channel labels. An operator in a bright rehearsal space should be able to distinguish a control, a readout and an editable label even when the channel colors look faint.

- **Chassis.** A navy header anchors ivory work surfaces. A pale horizontal navigation rail frees the full width for channels. Group related operations with spacing, rules and headings.
- **Output.** Place two horizontal L/R bars in a dark navy window with a numerical dBFS readout on each row. The letters, values and lit lengths remain useful when red and green are hard to distinguish.
- **Channels.** Navy caps have a pale center line. Pale scribble strips carry dark names and a colored leading edge. A cooler block and the Output label distinguish the master from input groups.
- **Capture and cues.** Use a printed take header, elapsed clock and a grid of input checkboxes with horizontal level bars. In Songs, put the bar and active section on a paper-colored cue card with a blue edge. In Shows, ruled rows keep a checklist item's name next to its status.
- **Type and material.** Use the same offline font and numeric rhythm as Afterhours. Keep secondary text dark enough on paper. Sheet boundaries use visible fine rules. Shadows belong under movable caps.

## Rehearsal workflow

| Workspace | What to try | What the design must communicate |
| --- | --- | --- |
| Room Control | Raise Vocals, switch it Off and Restore. Switch output to Aux 1. Open Inputs, bank 13–18, then save and recall a mix for that destination. | The active destination, gain and Off state stay visible. Channel family, control selection and signal level each have a different visual treatment. |
| Record | Select inputs, arm a new take, record, then stop. Watch Finalising before the take becomes available. | Arming freezes the input selection. The transport state follows the operator between screens. The fixture creates a take in Library. |
| Library | Search for the take just recorded, select it and open Soundcheck. Clear the search or enter an unmatched name. | Session, take, duration and selected input count establish what is about to play. An empty search has explicit feedback. |
| Soundcheck | Play a take, seek, pause and use Return Live. Visit Record during playback. | The global footer shows virtual routing while a take is active. Return Live restores recording availability. The real app's source-routing controls remain subject to its existing guards. |
| Shows | Set the headphone check to Checked. Hide checked items. | The completion count changes with the item status. Pending, Checked and Issue are readable labels. |
| Songs | Jump to Chorus, play, enter Showtime and follow the bar counter. Open the Lyrics view for the instrumental example. | Current section, next section, tempo and playing position have priority. The empty lyric state identifies the reason for the blank chart. |
| Setup | Open Console & audio, simulate a disconnect, visit the desk, then reconnect. Inspect the storage, recovery and song-lookup sections. | Connection loss is visible outside Setup. Controls that require the console become unavailable. Active transport state is retained in the fixture. |

## Palette and control states

These are design values for the sampled states. The production mapping uses the existing names in [tokens.css](../../../frontend/src/tokens.css).

| Role | Afterhours | Daylight Console | Production use |
| --- | --- | --- | --- |
| Canvas / panel / raised | `#0B101D / #151C30 / #202A43` | `#E9E8E0 / #F8F6EF / #FFFDF7` | `--canvas`, `--panel`, `--raised` |
| Chrome / well | `#101627 / #080D19` | `#233C4C / #DCE3E3` | `--chrome`, `--inset`. Light mode also needs a dedicated dark instrument window. |
| Text / secondary | `#EDF3FF / #AFBDD3` | `#193544 / #48616B` | `--text`, `--muted` |
| Primary action / its text | `#75E5EB / #092329` | `#155879 / #FFFDFA` | `--accent`, `--accent-ink`. Give pressed and keyboard-focus states distinct shapes. |
| Selected surface / structural line | `#163943 / #313D58` | `#D6E9F0 / #B4BFC0` | `--accent-surface`, `--line` |
| Editable control boundary | `#70849E` | `#748995` | `--control-line` |
| Ready / warning / danger text | `#6AD9CF / #F7C77F / #FFB0BB` | `#24643E / #774E05 / #95333B` | Routing status, warnings, errors. Display a word alongside the indicator. |
| Record button | `#97354E` | `#90333E` | `--danger-solid` with white text |
| Normal / warm / hot meter segments | `#6AD9CF / #F5C276 / #FF8296` | `#78BDAD / #EFC864 / #FA9084` | `--signal-good`, `--signal-warm`, `--signal-hot` on a dark rail |

Calculated from the prototype's solid sRGB colors, text on panel is **15.21∶1** for Afterhours and **11.88∶1** for Daylight. Secondary text on panel is **8.90∶1** and **6.07∶1** respectively. Primary-button text on its fill is **11.03∶1** and **7.65∶1**. Those values cover the named pairs. Disabled opacity, native menus, overlays and textured surfaces need checks on their rendered backgrounds.

Use 4–8 px within strips, 10–16 px between functional groups and larger separation between workspaces and navigation. Use a visible focus ring, label destructive actions, and retain the app's 44 px touch controls. In the workups, narrow screens wrap navigation, bank inputs and move secondary panels below the primary action. In a production mix desk, retain the existing horizontal bank and mobile master behavior so a player can reach the output while editing another channel.

## React code review

1. **Light mode needs a root color scheme.** [style.css](../../../frontend/src/style.css#L4) declares a dark native color scheme. Changing the canvas colors alone can leave native controls such as select menus in dark mode. Apply the theme and matching `color-scheme` on the document element before first paint. Verify a native select, checkbox, focus ring and dialog in each theme.
2. **A root palette misses some state colors.** [songs.css](../../../frontend/src/songs.css#L688) uses literal amber for the needs-review action. On the proposed Daylight panel that color calculates to **1.65∶1**. The proposed warning ink gives **6.75∶1**. Use a semantic warning-text token there and on the related song indicators. Give [fader-cap materials](../../../frontend/src/style.css#L1188) and [peak markers](../../../frontend/src/record-inputs.css#L6) their own theme-aware values. Check the final cascade in the [stylesheet import order](../../../frontend/src/main.tsx#L7).
3. **The empty band in the screenshots has a layout cause.** The [global main container](../../../frontend/src/style.css#L365) is capped at 1900 px and centered. The [Songs container](../../../frontend/src/songs.css#L1) centers again at 1500 px. On a wide display the desk can start far from the navigation. Align the desk's working edge with the shell and spend extra width on channels and the destination. Keep a reading-width limit for lyrics, help and forms.
4. **Shared Showtime starts outside the normal shell.** [main.tsx](../../../frontend/src/main.tsx#L19) mounts the shared page on its own path. [Showtime.tsx](../../../frontend/src/Showtime.tsx#L8) also uses a portal. A theme attached only to the routed app risks a default palette on a paired device or full-screen stage view. Use document-level tokens. Give each device a local appearance preference and check a direct open of the shared URL.
5. **Keep control behavior in the existing components.** [DeskControls.tsx](../../../frontend/src/DeskControls.tsx#L146) separates changes during a gesture from the final commit. [fader.ts](../../../frontend/src/fader.ts#L2) gives more travel to the normal mixing range. [GroupControls.tsx](../../../frontend/src/GroupControls.tsx#L88) distinguishes Off and Restore. [RoomMeter.tsx](../../../frontend/src/RoomMeter.tsx#L18) subscribes to individual levels, and [room-meters.ts](../../../frontend/src/room-meters.ts#L41) expires stale frames. Skin these controls in place. A simulated meter bridge would need a verified stereo feed before it could be labelled as a live L/R instrument.

## Adoption and verification

Set palette overrides at the document root and keep the unselected theme as a fallback. Apply the shell and recorder first, then move through the desk, Songs and both Showtime entry points. Verify each screen against the same session and transport state. The offline prototype uses system fonts when Inter is unavailable. The shipping app can continue loading its bundled font.

For live integration, exercise numeric entry and ±0.1/±1 dB nudges, touch scrolling versus fader dragging, saved-mix recall, disconnect/stale meters, recording through finalisation, Return Live, portal dialogs, and tablet orientation changes during Showtime. Test reduced motion with a real changing signal and check native focus and assistive-technology names. A live trial should also cover daylight readability and whether the dark console is comfortable at rehearsal-room brightness.

The browser workups cover representative interaction paths across all seven workspaces. The meters, take durations, show tasks and song arrangement are fixtures. Recorder commands, hardware routing, shared-device pairing, research, editing and musical accuracy remain matters for integration testing. Deployment and owner preference are separate decisions.

### Checks performed on the workups

Chromium browser checks exercised both themes, including keyboard gain changes, Off/Restore, per-output mix recall, input banks, take capture through Library and Soundcheck, Return Live, checklist filtering, song section jumps, Showtime navigation, and disconnect/reconnect. Switching appearance retained the current gain and the new take. The seven workspaces passed horizontal containment checks at viewport widths of 320, 768 and 1440 px. Touch navigation also passed at 320 px, and simulated meter motion held steady with reduced motion enabled. The chat preview's theme picker and Daylight navigation were exercised separately. These checks ran on the prototype and used simulated data.
