# Mixer Desk and Room Control

The [highest-member group verification](group-level-verification.md) records the latest behaviour, tests and remaining device-layout checks.

## Mixing a recording

Choose a take in Library, then open **Mix & Export**. Each recorded input has a coloured strip, level in dB, fader, pan, mute and solo. Scroll the input bank horizontally; the stereo master stays on the right. Drag with a mouse or touch, type a level, or focus a fader and use the arrow keys (0.1 dB), Shift+arrow (1 dB), Home/End or Page Up/Down. Double-click a fader for unity or a pan control for centre.

**Audition mix** mixes the original tracks on the Pi and sends stereo on XR18 USB 17–18. Mix & Export temporarily reserves the stereo Aux return for Main LR: unity return level/trim, centred pan, EQ bypassed, Main assignment enabled, and monitor/effects sends disabled. Inputs 1–16, USB recording sources and output masters are not written. The existing Main master still controls listening volume. Stop, Return Live, natural completion and service recovery restore the saved Aux controls with readback. A failed restoration keeps its recovery snapshot and Return Live available.

Stereo playback checks that physical Aux outputs use their monitor buses and that no other input or effects return also receives USB 17/18. Unsupported routing is reported before changing controls. Finish an existing multitrack Soundcheck with **Return Live** before starting the stereo mix. Room Control editing is temporarily unavailable while stereo playback owns the Aux return, so temporary return levels cannot overwrite saved room layers. Multitrack Soundcheck continues to support Room Control as before. Switching screens never changes the playback mode automatically.

Both desks use the same **Groups** and **Inputs** views, creation/membership editor, instrument pictures, group Off/Restore controls and deletion confirmation. Mix & Export stores groups, group gains and input pictures separately in each take generation's mix document. These are not copied from or written to Room Control. Click a group's picture to open its inputs. Individual gain, pan, mute and solo remain beneath the group layer. Off silences the group while retaining those settings and the last group adjustment; Restore returns to that adjustment. Raising a group applies a common headroom limit. Group edits share the take's revision protection, undo/redo and backup coverage.

The group handle and readout show the highest effective member fader setting, with **Highest: [input name]** beneath the member list. For members at −8, −12 and −18 dB, moving the group to −5 dB raises all three by 3 dB. Signal meters remain separate. Muted and soloed inputs still contribute their fader settings. Individually Off inputs stay Off; if every input is individually Off, the group disables its level control and offers **Open inputs → Set an input level first**. Raising a group directly from group Off restores its balance at the requested level, subject to common limits. Ungrouped behaves identically.

The ceiling applies to the highest effective input: +10 dB in Room Control and +12 dB in Mix & Export. The relative group adjustment can exceed +12 dB when retained input levels are low. For example, a highest base of −9.8 dB needs +19.8 dB of group gain to reach +10 dB; it should not stop at +2.2 dB. Off/Restore, saved mixes and history retain these larger adjustments. Older releases that restrict group gains to +12 dB cannot validate settings saved with larger adjustments; use the updated release when reopening them.

Mix inputs have a true **Off** detent below their finite −60 dB minimum. Home selects Off; Arrow Up from Off returns to −60 dB, and typing a finite level clears Off. Mute remains independent. Older −60 dB settings remain audible and do not invalidate previews just by loading. The optional channel `off` flag and `restore_gains` map are saved with the take, history and backups. Missing flags mean false; legacy groups at Off restore with zero added gain. Use this release or newer for mixes saved with individual Off flags: earlier releases do not understand those flags.

Faders, pan, mute, solo and stereo master changes are audible during audition. They save after each completed gesture, independently for each take generation. Undo/redo uses the existing revision/history mechanism. Concurrent edits are rejected rather than silently overwriting another browser. A disconnected live gesture is finalised after inactivity; stale drafts remain available through editing recovery. An overwrite creates a new audio generation, so old editors cannot modify its mix.

**Generate preview** retains the WAV master, MP3 preview and browser playback workflow. An audible mix change marks a previous preview outdated; group names and pictures alone do not. Export uses equal-power pan and whole-file attenuation when needed, with the adjustment shown. Audition uses the same coefficients, 5 ms control smoothing and a stereo sample-peak protector at −1 dBFS with a 250 ms release. Its current reduction is displayed. This is not a true-peak mastering limiter; exported attenuation and live protection have different behaviour above the protection threshold.

## Adjusting the room

Open **Room Control** and select Main LR or Aux 1–6. Aux names come from the console. Room Control reads the verified XR18 before enabling controls. Monitor destinations must be unlinked mono buses routed to their physical Aux output post-fader. Unsupported destinations show an explanation and cannot be edited here.

The **Inputs** view provides inputs 1–16 plus the stereo Aux 17/18 input. Main faders linked by the console are coupled and grouped together. Monitor sends retain the console's mono send behaviour. Instrument pictures can be selected per input. The output master stays visible in Groups, Inputs and Saved mixes.

In **Groups**, create a named group, choose its inputs and instrument picture, and adjust its highest member level. An input belongs to one group per destination; remaining inputs appear in Ungrouped. The input strips retain their independent base levels beneath group gain. **Off** retains those levels and the last group adjustment; Restore returns to that adjustment, and raising the group restores their balance at the requested level. Headroom is limited for the whole group. Membership changes retain input base levels and apply the new group's gain. Deleting a group requires confirmation. Settled group readouts use verified console levels, including console quantisation; gestures use the current draft. Opening a view or recalculating the maximum never sends a level command.

**Saved mixes** captures bases, groups, group gains, names and icons. Recall always goes through Preview → Apply and console readback. Changed names are highlighted. The destination master is preserved. Aux destinations also offer **Copy Main levels**, through the same preview. This copies current input fader levels, not the Main master or processing. Room undo/redo also previews the proposed levels before applying them.

Use the compact Soundcheck transport to repeat a section while adjusting the console. Moving between screens or destinations does not recall levels. **Return Live** stops playback and restores saved input routing while retaining the room adjustments. Room controls do not operate console mute/solo, preamps, EQ, dynamics, effects or routing, and they do not alter exported recording mixes.

## Connection and persistence

Room Control owns a persistent OSC connection to the verified mixer, with subscriptions, bounded reads, coalesced level writes and readback. Main faders and Aux sends use their distinct encodings; send targets use the mobile application's 161-step quantisation. A short destination lease prevents overlapping browser gestures. Transport and Return Live do not wait behind room fader traffic.

Connection changes discard queued writes. Stored layers are reused only if their effective levels match the console. An external controller's confirmed changes become the new baseline without sending old levels back. Link changes reconcile membership to keep a linked pair together. If linked faders disagree, match them in X AIR before continuing. A failed preset apply may have changed some inputs; the app disables controls and requires a fresh read rather than claiming an atomic console recall.

After a failed level gesture, Room Control discards its unsent changes and releases its editing lease. It reads current console levels automatically and enables the controls again once that read succeeds; no page refresh is needed. The warning also includes **Read console now** for an immediate retry. Reading never reapplies the failed adjustment. Unsupported routing, mismatched links and the reserved stereo return still keep controls unavailable until their underlying condition is resolved.

Room documents and bounded history live under `/var/lib/xr18-studio/room-control`, keyed by verified mixer identity and destination. Stereo mix history lives beside the take generation's `mix.json`. Verified backups include both. Take restore preserves mix history. Room documents are included for manual recovery; restoring recordings never sends console levels or automatically recalls room settings.

## Interfaces and verification

- `POST /api/play`: `mode` is `multitrack`, `stereo` or `audition`.
- `POST /api/mix`: session, take, generation, revision, owner, mix; optional undo/redo action. Returns mix, mix history and preview readiness.
- Live `mix-update`: the same identity and revision fields, for an active audition.
- `POST /api/room` or live `room`: destination plus action. Mutations include identity, epoch, revision and owner. Actions cover reads, level gestures, groups, icons, saved mixes, previews and verified apply.
- State includes playback mode/generation, audition meters/protection and room revision summaries. Full room responses include names, colours, links, levels, meters, readiness and document revision.

The hardware checker is `scripts/check_mixer_hardware.py`. It requires idle transport and Live routing, creates a silent 18-track fixture, exercises audition and multitrack playback for ten minutes, checks room group changes, readback, loops and Return Live, restores pre-test console levels and routing, and moves only its generated session into recoverable Trash. Silent playback verifies the device/control path without claiming an acoustic listening test. See `verification.md` for results and remaining qualification limits.

Stereo return OSC paths and encodings are based on the [X AIR command implementation](https://github.com/pmaillot/X32-Behringer/blob/master/XAirSetSceneParse.c) and were read back from the installed XR18. The short silent checker for this boundary is `scripts/check_stereo_groups.py`.
