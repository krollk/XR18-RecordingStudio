import { useEffect, useRef, useState } from "react";
import { NavLink } from "react-router-dom";
import { api, enc } from "./api";
import { useApp } from "./store";
import { Strip, instruments, picture, dbText } from "./DeskControls";
import { DeskTransport } from "./DeskTransport";
import { RoomMeter } from "./RoomMeter";
import { MemberProfiles } from "./MemberProfiles";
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
import type { RoomGroup, RoomPreview, RoomState, Take } from "./types";

export function RoomControl() {
  const {
    status: s,
    prefs,
    connected,
    live,
    setError,
    setConflict,
    reloadVersion,
    roomMeters,
  } = useApp();
  const [dest, setDest] = useState(() => {
      try {
        return localStorage.getItem("xr18-room-destination") || "main";
      } catch {
        return "main";
      }
    }),
    [room, setRoom] = useState<RoomState | null>(null),
    [take, setTake] = useState<Take | null>(null),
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
    [saveName, setSaveName] = useState(""),
    [busy, setBusy] = useState(false),
    [failed, setFailed] = useState(false),
    [readError, setReadError] = useState("");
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
      clearTimeout(timer.current);
    };
  }, []);
  useEffect(() => {
    let current = true;
    let reading = false;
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
  }, [dest, connected, reloadVersion]);
  const selected = s?.loaded || prefs.selection;
  useEffect(() => {
    let current = true;
    if (selected?.take)
      api<Take>(`takes/${enc(selected.session)}/${enc(selected.take)}`)
        .then((t) => {
          if (current) setTake(t);
        })
        .catch(() => {
          if (current) setTake(null);
        });
    else setTake(null);
    return () => {
      current = false;
    };
  }, [selected?.session, selected?.take, reloadVersion]);
  const body = (action: Record<string, unknown>) => ({
    ...action,
    destination: dest,
    identity: ref.current?.identity,
    epoch: ref.current?.epoch,
    revision: ref.current?.revision,
    owner: owner.current,
  });
  async function command<T = RoomState>(
    action: Record<string, unknown>,
  ): Promise<T | undefined> {
    setBusy(true);
    try {
      const result = await api<T>("room", body(action));
      if ((result as RoomState).value) accept(result as RoomState);
      return result;
    } catch (e) {
      setError((e as Error).message);
      if ((e as { code?: string }).code === "edit_conflict")
        setConflict({ command: "room", payload: body(action) });
    } finally {
      setBusy(false);
    }
  }
  async function drain() {
    if (working.current) return;
    working.current = true;
    try {
      while (pending.current) {
        const job = pending.current;
        pending.current = null;
        const serial = revision.current;
        const result = await runtime.current.live<RoomState>("room", body(job));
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
    if (!ref.current || failed) return;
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
  const frozen = !connected || !room?.ready || busy || failed || !!readError;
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
      foot={<span>Console output master</span>}
    >
      <span className="master-label">
        {dest === "main" ? "MAIN LR" : "MONITOR"}
      </span>
    </Strip>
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
  if (view === "member profiles")
    return (
      <MemberProfiles
        onBack={() => setView("groups")}
        destinations={room?.labels}
      />
    );
  return (
    <>
      <div className="page-title">
        <div>
          <span className="eyebrow">LIVE CONSOLE MIXING</span>
          <h1>Room Control</h1>
        </div>
        <div className="actions">
          <button
            disabled={busy || gesture.current || working.current}
            onClick={() => setView("member profiles")}
          >
            Member profiles
          </button>
          <label className="destination-label">
            Mix destination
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
          <button
            disabled={!connected || busy || gesture.current || working.current}
            onClick={reload}
          >
            Read console
          </button>
        </div>
      </div>
      <p className="desk-context">
        Live console levels · Changes remain when you Return Live · Exports keep
        their own mix.
      </p>
      <DeskTransport take={take} />
      {(!room?.ready || failed || readError) && (
        <div className="notice actions" role="status" aria-live="polite">
          <div>
            {failed
              ? "The console changed or an adjustment could not be confirmed. Reading current levels automatically…"
              : room?.error ||
                (readError
                  ? "Console levels are unavailable. Retrying automatically…"
                  : "Reading console levels and routing…")}
            {readError && <div className="hint">{readError}</div>}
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
            <div className="actions">
              <button disabled={metadataFrozen} onClick={() => setEditor(null)}>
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
          </div>
          {view === "saved mixes" ? (
            <div className="mixing-desk">
              <section className="panel saved-mixes-panel">
                <h2>Saved mixes · {room.labels[dest]}</h2>
                <p>
                  Preview recalls before applying them. The output master stays
                  at its current level.
                </p>
                <form
                  className="actions"
                  onSubmit={async (e) => {
                    e.preventDefault();
                    if (
                      await command({ action: "save-preset", name: saveName })
                    )
                      setSaveName("");
                  }}
                >
                  <input
                    aria-label="Saved mix name"
                    placeholder="Name this mix"
                    value={saveName}
                    maxLength={80}
                    onChange={(e) => setSaveName(e.target.value)}
                  />
                  <button disabled={metadataFrozen || !saveName.trim()}>
                    Save current mix
                  </button>
                </form>
                {room.value.presets.length === 0 && <p>No saved mixes yet.</p>}
                {room.value.presets.map((p) => (
                  <div className="saved-room" key={p.id}>
                    <strong>{p.name}</strong>
                    <div className="actions">
                      <button
                        disabled={metadataFrozen}
                        onClick={() => showPreview("preview", p.id)}
                      >
                        Preview
                      </button>
                      <button
                        disabled={metadataFrozen}
                        onClick={() =>
                          setRemove({ kind: "preset", id: p.id, name: p.name })
                        }
                      >
                        Delete
                      </button>
                    </div>
                  </div>
                ))}
              </section>
              {outputMaster}
            </div>
          ) : (
            <>
              {filter && (
                <div className="actions">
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
              <div className="mixing-desk">
                <div
                  className="desk-bank"
                  tabIndex={0}
                  role="region"
                  aria-label="Room channel strips, scroll horizontally for more"
                >
                  {view === "groups"
                    ? groups.map((g, i) => {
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
                            color={i + 1}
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
                              n === 17 ? "17/18" : String(n)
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
                      })
                    : room.names.map((name, i) => {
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
                            name={name}
                            number={
                              pair
                                ? `INPUTS ${pair.join("/")}`
                                : input === 17
                                  ? "INPUTS 17/18"
                                  : `INPUT ${input}`
                            }
                            icon={room.value.icons[String(input)] || "auto"}
                            color={room.colors[i]}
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
                            foot={
                              <div>
                                <span>
                                  Base {dbText(room.value.bases[i])} dB
                                </span>
                                {shown.groupOff && (
                                  <button
                                    disabled={frozen}
                                    onClick={() => setBaseInput(input)}
                                  >
                                    Edit base
                                  </button>
                                )}
                              </div>
                            }
                          >
                            <span className="group-members">
                              {g?.name || "Ungrouped"}
                              {pair ? " · linked" : ""}
                            </span>
                          </Strip>
                        );
                      })}
                </div>
                {outputMaster}
              </div>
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
                Review the input levels for {room.labels[dest]}. The output
                master is preserved.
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
      <p className="desk-context">
        <NavLink to="/soundcheck">Open full Soundcheck timeline</NavLink> ·
        Input faders show effective console levels. Base shows the retained
        input level; group adjustments keep the balance between inputs.
      </p>
    </>
  );
}
