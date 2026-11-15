# Shared group ordering — 3 November 2026

Installed **studio-20261103-group-order**, retaining **studio-20261103-rapid-gain** for rollback.

Room Control's named groups now have a six-dot grip at the top right of each strip. Drag the grip left or right and release to save the new position. The highlighted edge marks the drop position; dragging near the bank's edges supports horizontal scrolling. The grip occupies the existing 44px title row, so it adds no vertical space. Faders, nudges, Off/Restore and Edit keep their existing positions.

The user chose shared ordering. Order is stored in the selected destination's existing group array on the Pi, visible to other clients and retained across refresh/reconnect. Main LR stays outside the sortable bank and Ungrouped stays last. Editing a group now retains its chosen position instead of moving it to the end.

Keyboard alternative: focus the grip, press Space or Enter to pick up, use Left/Right arrows or Home/End, then Space/Enter to save. Escape cancels; leaving the grip also cancels a keyboard move. Status announcements describe the picked-up group and destination position. The moved grip remains focused and visible horizontally after saving. A changed revision, destination, connection or disabled state cancels a pending move.

Only a completed move sends a save. The server recognises a permutation of identical group definitions and records order without recalculating gain layers, queuing faders or sending OSC level changes. Existing identity, epoch, revision and lease checks remain in force. The release changes browser assets and **one backend file, `studio/room.py`**, for this metadata-only path. Other backend files, engine, public API shape and storage format are unchanged; no migration is required.

## Verification

- Production TypeScript/Vite build passed; **37 JavaScript tests**, **373 Python/native tests** and **17 touch fixture checks** passed.
- Native simulator drags worked in both directions. Seven accepted reorders and two group-name edits sent **zero mixer writes**, and the simulator's complete raw console values matched its baseline. Escape, outside-drop cancellation and no-op moves did not save an unintended order.
- A second client observed the new order through the existing refresh flow; reloading retained it. Backend tests also closed/reopened the room service, retained Off/restore gain layers and saved scenes, checked destination isolation, rejected stale-browser and malformed updates, and confirmed unchanged-order requests leave the revision alone.
- Keyboard moves immediately after a mouse drag, cancellation, Home/End and moving to an off-screen destination were exercised. The final grip was revealed within the narrow bank. Long group names retained a 44px grip/title row and stayed at the chosen position after editing.
- Five simulator sizes covered 1536×864, 1536×740, 1024×768, 320×568 and 844×390. Grips were at least 44×44 CSS pixels; no horizontal document overflow appeared. Existing tablet/phone/short-screen scrolling remains. At the shorter laptop size the existing mixer bank can scroll vertically; this change does not reduce its minimum group-fader height.
- Installed read-only checks at both laptop sizes matched the pre-install group order, fader-track rectangles, footer-button rectangles and Main LR frame exactly. Group faders remain 329px at 1536×864 and 240px at 1536×740 for the captured layout. The Inputs view retains its 267px faders at 1536×864 and has no group grips. Browser warning/error logs were empty.

The viewport checks reproduce effective layout sizes for a 1920×1080 screen at 125%, including a shorter browser viewport. Physical Windows scaling, real touch dragging and long-session use were not exercised. The drag edge-scroll code is present; browser acceptance directly verified narrow-bank movement and keyboard reveal, rather than a prolonged touch hold at the edge.

## Installation and evidence

The idle-guarded updater activated the release with a protected state backup. Manifest comparison restricts differences to browser assets and the reviewed room backend file, whose prior hash was checked before staging. Installed asset/backend hashes match the tested files. The engine hash is unchanged.

All **261 mixer/routing scalars**, seven complete room documents (including groups, gains and libraries), and member profiles matched the pre-install snapshot. Engine online, zero reported overruns, recorder idle, and all three services active. Production verification used navigation and read-only checks; no production reorder, fader, gain, trim or phantom setter was sent.

A later read, after the initial successful install verification, found Main LR's groups in a new order: Vocals, Guitars, Bass, Drums, Effects. This made the strict full-document comparison fail as expected. A separate audit confirmed that only their positions changed: definitions by ID, every other room field, saved libraries/profiles and all 261 mixer/routing scalars still match. The new order was left in place; no restoration was attempted. Evidence is `later-order-audit.json` beside the original successful verification report.

Protected backup: `/var/lib/xr18-appliance/group-order-install-7721xe_1/state-before.tar.gz`. Exact source patch, simulator request/OSC logs, viewport geometry, before/after production screenshots and release audits are under `artifacts/group-order-20261103/`.

![Installed group drag grips at the scaled laptop layout](assets/group-order-installed-20261103.jpg)
