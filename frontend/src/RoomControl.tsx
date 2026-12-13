import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { useToastNotice } from "./Feedback";
import { useApp } from "./store";
import { groupColor } from "./InstrumentIcon";
import { Strip, instruments, picture, dbText } from "./DeskControls";
import { InputHardware } from "./InputHardware";
import { MixingDesk } from "./MixingDesk";
import { InputMeterBridge, RoomMeter } from "./RoomMeter";
import { RoomScenes } from "./RoomScenes";
import { RoomExport } from "./RoomExport";
import { GroupOrder } from "./GroupOrder";
import {
  absoluteGroupGain,
  clampGroupGain,
  groupLayers,
  groupSummary,
  inputLevel,
  inputBase,
} from "./group-levels";
import { Modal } from "./Modal";
import {
  GroupEditor,
  GroupStrip,
  InputPicture,
  InputBaseEditor,
  inputGroups,
  replaceGroup,
} from "./GroupControls";
import type { RoomGroup, RoomPreview, RoomState } from "./types";

export function RoomControl() {
  const {
    status: s,
    connected,
    live,
    setError,
    setConflict,
    reloadVersion,
    roomMeters,
  } = useApp();
  const clickTrack =
    (s?.state === "songs" ||
      s?.state === "playing" || s?.state === "paused" ||
      (s?.state === "recording" && !!s.active?.song_run_id)) &&
    s.click_return_active === true;
  const [dest, setDest] = useState(() => {
      try {
        return localStorage.getItem("xr18-room-destination") || "main";
      } catch {
        return "main";
      }
    }),
    [room, setRoom] = useState<RoomState | null>(null),
    [view, setView] = useState("groups"),
    [filter, setFilter] = useState<string | null>(null),
    [editor, setEditor] = useState<RoomGroup | null | undefined>(undefined),
    [remove, setRemove] = useState<{
      kind: string;
      id: string;
      name: string;
    } | null>(null),
    [iconInput, setIconInput] = useState<number | null>(null),
    [baseInput, setBaseInput] = useState<number | null>(null),
    [preview, setPreview] = useState<RoomPreview | null>(null),
    [exportOpen, setExportOpen] = useState(false),
    [busy, setBusy] = useState(false),
    [failed, setFailed] = useState(false),
    [readError, setReadError] = useState("");
  useToastNotice(readError || room?.error, "error");
  const ref = useRef<RoomState | null>(null),
    draftRoom = useRef<RoomState | null>(null),
    owner = useRef(`room-${Date.now()}-${Math.random().toString(36).slice(2)}`),
    working = useRef(false),
    pending = useRef<Record<string, unknown> | null>(null),
    gesture = useRef(false),
    alive = useRef(true),
    timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined),
    revision = useRef(0),
    recovery = useRef(false);
  const link = s?.room?.[dest];
  const generation = useRef(0);
  const runtime = useRef({ live, setError, setConflict });
  runtime.current = { live, setError, setConflict };
  function accept(r: RoomState) {
    ref.current = r;
    draftRoom.current = r;
    if (alive.current) {
      setRoom(r);
      setReadError("");
      // Only a successful fresh read can release a failed gesture. Never replay it.
      if (r.ready) {
        recovery.current = false;
        setFailed(false);
      }
    }
  }
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      generation.current++;
      pending.current = null;
      clearTimeout(timer.current);
    };
  }, []);
  useEffect(() => {
    let current = true;
    let reading = false;
    generation.current++;
    clearTimeout(timer.current);
    ref.current = null;
    draftRoom.current = null;
    setRoom(null);
    setFilter(null);
    setBaseInput(null);
    setFailed(false);
    recovery.current = false;
    setReadError("");
    setPreview(null);
    pending.current = null;
    gesture.current = false;
    try {
      localStorage.setItem("xr18-room-destination", dest);
    } catch {
      /* selection works in memory */
    }
    async function refresh() {
      if (!connected || reading || working.current || gesture.current) return;
      reading = true;
      const serial = revision.current;
      try {
        const r = await api<RoomState>("room", {
          destination: dest,
          refresh: recovery.current,
        });
        if (
          current &&
          serial === revision.current &&
          !working.current &&
          !gesture.current
        )
          accept(r);
      } catch (e) {
        if (current) setReadError((e as Error).message);
      } finally {
        reading = false;
      }
    }
    void refresh();
    const id = setInterval(refresh, 1000);
    return () => {
      current = false;
      clearInterval(id);
    };
  }, [dest, connected, reloadVersion, link?.epoch, link?.ready]);
  const body = (action: Record<string, unknown>) => ({
    ...action,
    destination: dest,
    identity: ref.current?.identity,
    epoch: ref.current?.epoch,
    revision: action.revision ?? ref.current?.revision,
    owner: owner.current,
  });
  async function command<T = RoomState>(
    action: Record<string, unknown>,
  ): Promise<T | undefined> {
    if (!connected || working.current || gesture.current) return;
    const current = generation.current;
    working.current = true;
    revision.current++;
    setBusy(true);
    try {
      const result = await api<T>("room", body(action));
      if (current !== generation.current) return;
      if ((result as RoomState).value) accept(result as RoomState);
      return result;
    } catch (e) {
      setError((e as Error).message);
      if ((e as { code?: string }).code === "edit_conflict")
        setConflict({ command: "room", payload: body(action) });
    } finally {
      working.current = false;
      setBusy(false);
    }
  }
  async function drain() {
    if (!alive.current || working.current || !connected || link?.ready === false ||
        (link && ref.current?.epoch !== link.epoch)) return;
    const current = generation.current;
    working.current = true;
    try {
      while (pending.current) {
        const job = pending.current;
        pending.current = null;
        const serial = revision.current;
        const result = await runtime.current.live<RoomState>("room", body(job));
        if (current !== generation.current || !alive.current) return;
        ref.current = result;
        if (serial === revision.current && alive.current) {
          draftRoom.current = result;
          setRoom(result);
        }
        if (job.commit && !pending.current) gesture.current = false;
      }
    } catch (e) {
      clearTimeout(timer.current);
      pending.current = null;
      gesture.current = false;
      recovery.current = true;
      setFailed(true);
      setReadError((e as Error).message);
    } finally {
      working.current = false;
    }
  }
  function level(
    kind: string,
    target: string | number,
    db: number,
    commit = false,
  ) {
    if (!ref.current?.ready || !connected || link?.ready === false || failed ||
        (link && ref.current.epoch !== link.epoch)) return;
    gesture.current = true;
    revision.current++;
    const r = draftRoom.current || ref.current;
    const value = {
      ...r.value,
      bases: [...r.value.bases],
      gains: { ...r.value.gains },
    };
    if (kind === "input") {
      for (const i of r.pairs.find((p) => p.includes(+target)) || [+target])
        value.bases[i - 1] = db;
    }
    if (kind === "group") {
      db = clampGroupGain(db, members(r, String(target)), true);
      Object.assign(
        value,
        groupLayers(value.gains, value.restore_gains, String(target), db),
      );
    }
    const next = {
      ...r,
      value,
      master_db: kind === "master" ? db : r.master_db,
    };
    draftRoom.current = next;
    setRoom(next);
    clearTimeout(timer.current);
    pending.current = {
      action: "level",
      kind,
      target,
      db,
      commit: commit || !!pending.current?.commit,
    };
    void drain();
    if (!commit)
      timer.current = setTimeout(() => level(kind, target, db, true), 450);
  }
  function members(r: RoomState, id: string) {
    const group = inputGroups(
      r.value.groups,
      r.names.map((_, i) => i + 1),
    ).find((g) => g.id === id);
    return (group?.members || []).map((input) => ({
      input,
      db: r.value.bases[input - 1],
      off: r.value.bases[input - 1] <= -90,
    }));
  }
  function groupLevel(id: string, displayed: number, commit = false) {
    const r = draftRoom.current;
    if (!r) return;
    const gain = absoluteGroupGain(displayed, members(r, id), true);
    if (gain !== null) level("group", id, gain, commit);
  }
  function inputTarget(input: number, displayed: number, commit = false) {
    const r = draftRoom.current;
    if (!r) return;
    const group = inputGroups(
      r.value.groups,
      r.names.map((_, i) => i + 1),
    ).find((g) => g.members.includes(input));
    const gain = r.value.gains[group?.id || "ungrouped"] ?? 0;
    if (gain <= -60) return;
    const base = displayed <= -90 ? -90 : inputBase(displayed, gain, true);
    if (base !== null) level("input", input, base, commit);
  }
  const frozen = !connected || link?.ready === false || !room?.ready || busy || failed || !!readError;
  const metadataFrozen = frozen || gesture.current || working.current;
  const groups = room?.value
    ? inputGroups(
        room.value.groups,
        room.names.map((_, i) => i + 1),
      )
    : [];
  const outputMaster = room?.value && (
    <Strip
      master
      name={room.labels[dest]}
      number={dest === "main" ? "ROOM OUTPUT" : `AUX ${dest}`}
      color={3}
      value={room.master_db}
      disabled={frozen}
      onChange={(n) => level("master", "master", n)}
      onCommit={(n) => level("master", "master", n, true)}
      foot={<span>Output</span>}
    />
  );
  const destinationControl = room && (
    <label className="room-destination">
      <select
        aria-label="Room mix destination"
        value={dest}
        disabled={busy || gesture.current || working.current}
        onChange={(e) => setDest(e.target.value)}
      >
        {["main", "1", "2", "3", "4", "5", "6"].map((d) => (
          <option key={d} value={d}>
            {d === "main"
              ? "Main LR"
              : `Aux ${d}${room?.labels?.[d] && room.labels?.[d] !== `Aux ${d}` ? ` · ${room.labels?.[d]}` : ""}`}
          </option>
        ))}
      </select>
    </label>
  );
  async function showPreview(action: string, id?: string) {
    const p = await command<RoomPreview>({ action, id });
    if (p) setPreview(p);
  }
  const reload = async () => {
    if (working.current || gesture.current) return;
    setBusy(true);
    try {
      const r = await api<RoomState>("room", {
        destination: dest,
        refresh: true,
      });
      accept(r);
    } catch (e) {
      setReadError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="room-screen">
      <div className="page-title">
        <div>
          <span className="eyebrow">LIVE CONSOLE MIXING</span>
          <h1>Room Control</h1>
        </div>
        <div className="actions">
          <button
            disabled={busy || gesture.current || working.current}
            onClick={() => setExportOpen(true)}
          >
            {s?.state === "exporting" ? "Export progress…" : "Export Main LR…"}
          </button>
        </div>
      </div>
      {(!room?.ready || failed || readError) && (
        <div className="notice actions" role="status" aria-live="polite">
          <div>
            {failed
              ? "The console changed or an adjustment could not be confirmed. Reading current levels automatically…"
              : room?.error ||
                (readError
                  ? "Console levels are unavailable. Retrying automatically…"
                  : "Reading console levels and routing…")}
          </div>
          <button
            disabled={!connected || busy || gesture.current || working.current}
            onClick={reload}
          >
            {busy ? "Reading…" : "Read console now"}
          </button>
        </div>
      )}
      {room?.value && (
        <>
          <div className="desk-toolbar">
            <div className="segmented" role="group" aria-label="Room views">
              {["groups", "inputs", "saved mixes"].map((v) => (
                <button
                  key={v}
                  aria-pressed={view === v}
                  className={view === v ? "selected" : ""}
                  onClick={() => {
                    setView(v);
                    setFilter(null);
                  }}
                >
                  {v}
                </button>
              ))}
            </div>
            {filter && (
              <div className="room-filter actions">
                <strong>{groups.find((g) => g.id === filter)?.name}</strong>
                <button onClick={() => setFilter(null)}>All inputs</button>
                {filter !== "ungrouped" && (
                  <button
                    disabled={metadataFrozen}
                    onClick={() =>
                      setEditor(groups.find((g) => g.id === filter)!)
                    }
                  >
                    Edit group
                  </button>
                )}
              </div>
            )}
            {destinationControl}
            <details className="editing-tools">
              <summary>Room tools</summary>
              <div className="actions">
                <button
                  disabled={
                    !connected || busy || gesture.current || working.current
                  }
                  onClick={reload}
                >
                  Read console
                </button>
                <button
                  disabled={metadataFrozen}
                  onClick={() => setEditor(null)}
                >
                  ＋ Create group
                </button>
                <button
                  disabled={metadataFrozen || !room.can_undo}
                  onClick={() => showPreview("preview-undo")}
                >
                  Undo…
                </button>
                <button
                  disabled={metadataFrozen || !room.can_redo}
                  onClick={() => showPreview("preview-redo")}
                >
                  Redo…
                </button>
                {dest !== "main" && (
                  <button
                    disabled={metadataFrozen}
                    onClick={() => showPreview("preview-main")}
                  >
                    Copy Main levels…
                  </button>
                )}
              </div>
              <p className="hint">
                Room faders change the live console. Base is the retained input
                level; group adjustments keep the balance between inputs.
              </p>
            </details>
          </div>
          {view === "groups" && (
            <InputMeterBridge feed={roomMeters} identity={room.identity} epoch={room.epoch} />
          )}
          {view === "saved mixes" ? (
            <div className="mixing-desk">
              <RoomScenes
                key={dest}
                room={room}
                disabled={metadataFrozen}
                command={command}
                preview={(id) => showPreview("preview", id)}
              />
              {outputMaster}
            </div>
          ) : (
            <>
              <MixingDesk className={`room-desk room-${view}`}>
                <div
                  className="desk-bank"
                  tabIndex={0}
                  role="region"
                  aria-label="Room channel strips, scroll horizontally for more"
                >
                  {view === "groups" ? (
                    <GroupOrder
                      groups={groups}
                      disabled={metadataFrozen}
                      context={`${room.identity}:${room.epoch}:${dest}:${room.revision}`}
                      onReorder={async (ordered) => {
                        if (
                          working.current ||
                          gesture.current ||
                          metadataFrozen
                        )
                          return false;
                        const next = ordered.filter(
                          (g) => g.id !== "ungrouped",
                        );
                        setRoom({
                          ...room,
                          value: { ...room.value, groups: next },
                        });
                        const saved = await command({
                          action: "groups",
                          groups: next,
                        });
                        if (!saved && ref.current) setRoom(ref.current);
                        return !!saved;
                      }}
                    >
                      {(g, orderHandle) => {
                        const summary = groupSummary(
                          members(room, g.id),
                          room.value.gains[g.id] ?? 0,
                          gesture.current || working.current
                            ? undefined
                            : room.actual_db,
                        );
                        return (
                          <GroupStrip
                            key={g.id}
                            group={g}
                            orderHandle={orderHandle}
                            color={groupColor(g.name)}
                            room
                            displayLevel={summary.level}
                            highestName={
                              summary.highestInput
                                ? room.names[summary.highestInput - 1]
                                : undefined
                            }
                            allOff={summary.allOff}
                            off={summary.off}
                            disabled={frozen}
                            editingDisabled={metadataFrozen}
                            memberLabel={(n) =>
                              n === 17
                                ? clickTrack
                                  ? "17/18 · Click track"
                                  : "17/18"
                                : String(n)
                            }
                            meter={
                              <RoomMeter
                                feed={roomMeters}
                                inputs={g.members}
                                identity={room.identity}
                                epoch={room.epoch}
                                name={g.name}
                              />
                            }
                            onLevel={(n, commit) => groupLevel(g.id, n, commit)}
                            onOff={(commit) =>
                              level("group", g.id, -60, commit)
                            }
                            onRestore={() =>
                              level(
                                "group",
                                g.id,
                                draftRoom.current?.value.restore_gains?.[
                                  g.id
                                ] ?? 0,
                                true,
                              )
                            }
                            onOpen={() => {
                              setFilter(g.id);
                              setView("inputs");
                            }}
                            onEdit={() => setEditor(g)}
                          />
                        );
                      }}
                    </GroupOrder>
                  ) : (
                    room.names.map((name, i) => {
                      const input = i + 1,
                        pair = room.pairs.find((p) => p.includes(input));
                      if (pair && pair[1] === input) return null;
                      if (
                        filter &&
                        !groups
                          .find((g) => g.id === filter)
                          ?.members.includes(input)
                      )
                        return null;
                      const g = groups.find((g) => g.members.includes(input));
                      const shown = inputLevel(
                        room.value.bases[i],
                        room.value.gains[g?.id || "ungrouped"] ?? 0,
                        room.value.bases[i] <= -90,
                        gesture.current || working.current
                          ? undefined
                          : room.actual_db[i],
                      );
                      return (
                        <Strip
                          key={input}
                          name={
                            input === 17 && clickTrack ? "Click track" : name
                          }
                          number={
                            pair
                              ? pair.join("/")
                              : input === 17
                                ? "Aux 17/18"
                                : String(input)
                          }
                          icon={room.value.icons[String(input)] || "auto"}
                          color={groupColor(g?.name || "Ungrouped")}
                          value={shown.off ? -90 : shown.level}
                          meter={
                            <RoomMeter
                              feed={roomMeters}
                              inputs={pair || [input]}
                              identity={room.identity}
                              epoch={room.epoch}
                              name={name}
                            />
                          }
                          disabled={frozen || shown.groupOff}
                          onChange={(n) => inputTarget(input, n)}
                          onCommit={(n) => inputTarget(input, n, true)}
                          onPicture={() => setIconInput(input)}
                          inlineTools={
                            input <= 16 ? (
                              <div
                                className={
                                  pair ? "input-pair-tools" : undefined
                                }
                              >
                                {(pair || [input]).map((channel) => (
                                  <InputHardware
                                    key={channel}
                                    channel={channel}
                                    identity={room.identity}
                                    epoch={room.epoch}
                                    compact
                                    desk
                                    showChannel={!!pair}
                                  />
                                ))}
                              </div>
                            ) : clickTrack ? (
                              <span className="click-track-mode" role="status">
                                {s?.active?.song_run_id
                                  ? `Recording 17/18 · ${dest === "main" ? "Main LR" : `Aux ${dest}`}`
                                  : `USB → ${dest === "main" ? "Main LR" : `Aux ${dest}`}`}
                              </span>
                            ) : undefined
                          }
                          focusTools={
                            input <= 16 ? (
                              (pair || [input]).map((channel) => (
                                <InputHardware
                                  key={channel}
                                  channel={channel}
                                  identity={room.identity}
                                  epoch={room.epoch}
                                />
                              ))
                            ) : (
                              <p className="hint">
                                {clickTrack
                                  ? `USB 17/18 carries click and spoken cues. This slider controls ${dest === "main" ? "the speaker mix" : `your Aux ${dest} mix`} only. Each member can choose their own Aux and level. Levels are kept across Stop and Play.`
                                  : "Line inputs 17/18 have no mic preamp or phantom power."}
                              </p>
                            )
                          }
                          foot={
                            <>
                              <span className="strip-base">
                                Base {dbText(room.value.bases[i])} dB
                              </span>
                              {shown.groupOff && (
                                <button
                                  className="edit-retained-base"
                                  disabled={frozen}
                                  onClick={() => setBaseInput(input)}
                                >
                                  Edit base
                                </button>
                              )}
                            </>
                          }
                        >
                          <span className="group-members">
                            {g?.name || "Ungrouped"}
                            {pair ? " · linked" : ""}
                          </span>
                        </Strip>
                      );
                    })
                  )}
                </div>
                {outputMaster}
              </MixingDesk>
            </>
          )}
          {baseInput !== null && (
            <InputBaseEditor
              key={baseInput}
              name={room.names[baseInput - 1]}
              value={room.value.bases[baseInput - 1]}
              off={room.value.bases[baseInput - 1] <= -90}
              room
              disabled={frozen}
              onClose={() => setBaseInput(null)}
              onSave={(n, off) =>
                level("input", baseInput, off ? -90 : n, true)
              }
            />
          )}
          {editor !== undefined && (
            <GroupEditor
              inputs={room.names.map((name, i) => ({
                input: i + 1,
                name,
                label: i === 16 ? "17/18" : String(i + 1),
              }))}
              groups={room.value.groups}
              pairs={room.pairs}
              disabled={metadataFrozen}
              group={editor || undefined}
              onClose={() => setEditor(undefined)}
              onDelete={() => {
                if (editor)
                  setRemove({
                    kind: "group",
                    id: editor.id,
                    name: editor.name,
                  });
              }}
              onSave={async (g) => {
                const groups = replaceGroup(room.value.groups, g);
                if (await command({ action: "groups", groups }))
                  setEditor(undefined);
              }}
            />
          )}
          {iconInput !== null && (
            <InputPicture
              name={room.names[iconInput - 1]}
              disabled={metadataFrozen}
              onClose={() => setIconInput(null)}
              onSelect={async (key) => {
                if (
                  await command({
                    action: "icons",
                    icons: { ...room.value.icons, [iconInput]: key },
                  })
                )
                  setIconInput(null);
              }}
            />
          )}
          {remove && (
            <Modal
              title={`Delete ${remove.name}?`}
              onClose={() => setRemove(null)}
            >
              <p>
                {remove.kind === "group"
                  ? "Its inputs will move to Ungrouped and follow that group’s gain. The individual input settings are kept."
                  : "Remove this saved mix from Room Control?"}
              </p>
              <div className="actions">
                <button onClick={() => setRemove(null)}>Cancel</button>
                <button
                  className="danger"
                  disabled={busy}
                  onClick={async () => {
                    const result = await command(
                      remove.kind === "group"
                        ? {
                            action: "groups",
                            groups: room.value.groups.filter(
                              (g) => g.id !== remove.id,
                            ),
                          }
                        : { action: "delete-preset", id: remove.id },
                    );
                    if (result) {
                      setRemove(null);
                      setEditor(undefined);
                    }
                  }}
                >
                  Delete
                </button>
              </div>
            </Modal>
          )}
          {preview && (
            <Modal
              title={`Apply ${preview.name}?`}
              onClose={() => setPreview(null)}
            >
              <p>
                Destination:{" "}
                <strong>
                  {dest === "main"
                    ? "Main LR"
                    : `Aux ${dest} · ${room.labels[dest]}`}
                </strong>
                . Review the input and group levels below. The output master
                stays at {dbText(room.master_db)} dB.
              </p>
              <div className="room-preview">
                <table>
                  <thead>
                    <tr>
                      <th>Input</th>
                      <th>Current</th>
                      <th>Proposed</th>
                    </tr>
                  </thead>
                  <tbody>
                    {preview.names.map((n, i) => (
                      <tr key={i}>
                        <td>
                          {i + 1} · {room.names[i]}
                          {n !== room.names[i] && (
                            <small className="changed-name">Saved as {n}</small>
                          )}
                        </td>
                        <td>{dbText(preview.before[i])}</td>
                        <td>{dbText(preview.levels[i])}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="actions">
                <button onClick={() => setPreview(null)}>Cancel</button>
                <button
                  className="primary"
                  disabled={busy}
                  onClick={async () => {
                    if (
                      await command({ action: "apply", token: preview.token })
                    )
                      setPreview(null);
                  }}
                >
                  Apply and verify
                </button>
              </div>
            </Modal>
          )}
        </>
      )}
      {exportOpen && (
        <RoomExport room={room} onClose={() => setExportOpen(false)} />
      )}
    </div>
  );
}
