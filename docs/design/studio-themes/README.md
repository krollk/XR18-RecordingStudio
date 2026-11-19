# XR18 Studio theme workups

Open [the interactive desk](index.html) in a browser. The theme selector keeps your place in the current workflow. [Afterhours](index.html?theme=afterhours) opens the warm console and [Daylight Console](index.html?theme=daylight) opens the light one. The three preview files run together from disk. All actions use in-memory fixtures, including recording, playback, routing and saved mixes. Reloading starts a new rehearsal.

This design review covers the React UI at `f934a3a`. It uses the seven studio workspaces as the basis for the proposed themes. Shared Showtime has a separate entry point and is covered in the integration notes. The prototype models the local stage view.

## Afterhours

The main reference is a desk lit by its meter bridge in a dim control room. The operator should find the output, the fader cap and the active transport by shape before reading their labels. Keep the large surfaces nearly matte. Put the warmth into the things the operator touches or reads.

- **Chassis.** A charcoal canvas surrounds a brown-black rail and a slightly lighter channel bank. Navigation sits down the left side on a wide screen. The active workspace has a solid indicator and an inset copper tab.
- **Output.** Two cream meter faces make the stereo destination easy to find. Their needles represent simulated dBFS. An actual VU instrument would require its own calibration and ballistics. The adjacent Main LR or Aux label identifies which mix the faders address.
- **Channels.** Put family color on the scribble-strip edge and the cap index line. A recessed number window shows signed gain or Off. The Off action becomes Restore so the operator can recover the previous setting.
- **Capture and cues.** Use an amber-on-dark take clock and two banks of nine input tiles at wide sizes. Reserve red for recording actions and faults. In Songs, the current section and bar occupy a warm, low-glare cue panel. Keep the next section visible during playback.
- **Type and material.** Use the project's bundled Inter for navigation, instrument names and headings. Use tabular numerals for gain and time. The prototype uses a local monospace stack for instrument markings. Apply gradients to meter faces, caps and shallow recesses. Keep long-form lyrics and settings flat.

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
| Canvas / panel / raised | `#1B1919 / #292322 / #362D29` | `#E9E8E0 / #F8F6EF / #FFFDF7` | `--canvas`, `--panel`, `--raised` |
| Chrome / well | `#201C1B / #151312` | `#233C4C / #DCE3E3` | `--chrome`, `--inset`. Light mode also needs a dedicated dark instrument window. |
| Text / secondary | `#FFF3E8 / #C4B3A7` | `#193544 / #48616B` | `--text`, `--muted` |
| Primary action / its text | `#F2AD76 / #28180D` | `#155879 / #FFFDFA` | `--accent`, `--accent-ink`. Give pressed and keyboard-focus states distinct shapes. |
| Selected surface / structural line | `#493326 / #53443B` | `#D6E9F0 / #B4BFC0` | `--accent-surface`, `--line` |
| Editable control boundary | `#836E5E` | `#748995` | `--control-line` |
| Ready / warning / danger text | `#A5CFAB / #F2C47D / #FFAAA9` | `#24643E / #774E05 / #95333B` | Routing status, warnings, errors. Display a word alongside the indicator. |
| Record button | `#852F3B` | `#90333E` | `--danger-solid` with white text |
| Normal / warm / hot meter segments | `#76C38E / #F2C26C / #ED7E76` | `#78BDAD / #EFC864 / #FA9084` | `--signal-good`, `--signal-warm`, `--signal-hot` on a dark rail |

Calculated from the prototype's solid sRGB colors, text on panel is **14.17∶1** for Afterhours and **11.88∶1** for Daylight. Secondary text on panel is **7.63∶1** and **6.07∶1** respectively. Primary-button text on its fill is **8.98∶1** and **7.65∶1**. Those values cover the named pairs. Disabled opacity, native menus, overlays and textured surfaces need checks on their rendered backgrounds.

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
