import { useEffect, useRef, useState } from "react";
import { NavLink } from "react-router-dom";
import { useApp } from "./store";
import { api, enc, file } from "./api";
import { groupColor } from "./InstrumentIcon";
import { Strip, dbText } from "./DeskControls";
import { PanControl } from "./PanControl";
import {
  absoluteGroupGain,
  clampGroupGain,
  groupLayers,
  groupSummary,
  inputLevel,
  inputBase,
} from "./group-levels";
import { DeskTransport } from "./DeskTransport";
import { MixingDesk } from "./MixingDesk";
import { EditHistory } from "./EditHistory";
import { Modal } from "./Modal";
import {
  GroupEditor,
  GroupStrip,
  InputPicture,
  InputBaseEditor,
  inputGroups,
  replaceGroup,
} from "./GroupControls";
import type { Mix, Revision, Take, RoomGroup } from "./types";

const owner = () => `desk-${Date.now()}-${Math.random().toString(36).slice(2)}`;
type Saved = { mix: Mix; mix_history: Revision; preview_ready: boolean };
export function MixDesk() {
  const {
    prefs,
    status: s,
    connected,
    busy,
    run,
    live,
    setError,
    setConflict,
    reloadVersion,
  } = useApp();
  const [take, setTake] = useState<Take | null>(null),
    [draft, setDraft] = useState<Mix | null>(null),
    [loading, setLoading] = useState(true),
    [saving, setSaving] = useState(false),
    [failed, setFailed] = useState(false);
  const [workspace, setWorkspace] = useState<"mix" | "export">("mix");
  const [view, setView] = useState("inputs"),
    [baseInput, setBaseInput] = useState<number | null>(null),
    [filter, setFilter] = useState<string | null>(null),
    [editor, setEditor] = useState<RoomGroup | null | undefined>(undefined),
    [remove, setRemove] = useState<RoomGroup | null>(null),
    [iconInput, setIconInput] = useState<number | null>(null);
  const current = useRef<Take | null>(null),
    draftRef = useRef<Mix | null>(null),
    client = useRef(owner()),
    dirty = useRef(false),
    pending = useRef<{
      mix: Mix;
      take: Take;
      commit: boolean;
      serial: number;
    } | null>(null),
    working = useRef(false),
    sequence = useRef(0),
    loadSequence = useRef(0),
    mounted = useRef(true),
    settle = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const selection = prefs.selection,
    key = `${selection?.session}/${selection?.take}`;
  const audition =
    s?.playback_mode === "audition" &&
    ["playing", "paused"].includes(s?.state || "") &&
    s?.loaded?.session === take?.session &&
    s?.loaded?.take === take?.take &&
    s?.playback_generation === take?.generation;
  const runtime = useRef({ live, audition, setError, setConflict });
  runtime.current = { live, audition, setError, setConflict };
  async function load(force = false) {
    if (!selection?.take) return;
    const request = ++loadSequence.current;
    setLoading(true);
    try {
      const value = await api<Take>(
        `takes/${enc(selection.session)}/${enc(selection.take)}`,
      );
      if (!mounted.current || request !== loadSequence.current) return;
      if (dirty.current && !force) return;
      current.current = value;
      draftRef.current = value.mix;
      setTake(value);
      setDraft(value.mix);
      dirty.current = false;
      setFailed(false);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      if (mounted.current && request === loadSequence.current)
        setLoading(false);
    }
  }
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      loadSequence.current++;
      clearTimeout(settle.current);
    };
  }, []);
  useEffect(() => {
    let cancelled = false;
    setTake(null);
    setDraft(null);
    setFilter(null);
    setEditor(undefined);
    setRemove(null);
    setIconInput(null);
    setBaseInput(null);
    void (async () => {
      await flush();
      if (cancelled) return;
      current.current = null;
      draftRef.current = null;
      dirty.current = false;
      pending.current = null;
      await load(true);
    })();
    return () => {
      cancelled = true;
      clearTimeout(settle.current);
      if (dirty.current && current.current && draftRef.current) {
        pending.current = {
          take: current.current,
          mix: draftRef.current,
          commit: true,
          serial: sequence.current,
        };
        void drain();
      }
    };
  }, [key, reloadVersion]);
  useEffect(() => {
    if (connected) void load();
  }, [connected, s?.render.state]);
  const payload = (t: Take, mix: Mix) => ({
    session: t.session,
    take: t.take,
    generation: t.generation,
    revision: t.mix_history.revision,
    owner: client.current,
    mix,
  });
  async function drain() {
    if (working.current) return;
    working.current = true;
    setSaving(true);
    try {
      while (pending.current) {
        const job = pending.current;
        pending.current = null;
        const t =
          current.current?.generation === job.take.generation &&
          current.current?.session === job.take.session &&
          current.current?.take === job.take.take
            ? current.current
            : job.take;
        const body = payload(t, job.mix);
        if (job.commit) {
          const result = await api<Saved>("mix", body);
          if (
            current.current?.generation !== t.generation ||
            current.current?.session !== t.session ||
            current.current?.take !== t.take
          )
            continue;
          current.current = { ...t, ...result };
          if (mounted.current) setTake(current.current);
          if (job.serial === sequence.current) {
            dirty.current = false;
            if (mounted.current) {
              draftRef.current = result.mix;
              setDraft(result.mix);
            }
          }
        } else if (runtime.current.audition)
          await runtime.current.live("mix-update", body);
      }
    } catch (error) {
      pending.current = null;
      setFailed(true);
      runtime.current.setError((error as Error).message);
      const draft = {
        command: "mix",
        payload:
          current.current && draftRef.current
            ? payload(current.current, draftRef.current)
            : {},
      };
      try {
        localStorage.setItem("xr18-unsaved-edit", JSON.stringify(draft));
      } catch {
        /* in-memory draft remains */
      }
      if ((error as { code?: string }).code === "edit_conflict")
        runtime.current.setConflict(draft);
    } finally {
      working.current = false;
      if (mounted.current) setSaving(false);
    }
  }
  function change(next: Mix, commit = false) {
    if (failed || !current.current) return;
    draftRef.current = next;
    setDraft(next);
    dirty.current = true;
    sequence.current++;
    clearTimeout(settle.current);
    pending.current = {
      mix: next,
      take: current.current,
      commit: commit || !!pending.current?.commit,
      serial: sequence.current,
    };
    void drain();
    if (!commit)
      settle.current = setTimeout(() => {
        if (draftRef.current) change(draftRef.current, true);
      }, 450);
  }
  async function flush() {
    if (failed) return false;
    if (dirty.current && draftRef.current) change(draftRef.current, true);
    while (working.current)
      await new Promise((resolve) => setTimeout(resolve, 20));
    return !dirty.current;
  }
  function channel(
    input: number,
    values: Partial<Mix["channels"][number]>,
    commit = false,
  ) {
    const value = draftRef.current;
    if (value)
      change(
        {
          ...value,
          channels: value.channels.map((c) =>
            c.input === input ? { ...c, ...values } : c,
          ),
        },
        commit,
      );
  }
  function groupLevel(id: string, db: number, commit = false) {
    const mix = draftRef.current;
    if (!mix) return;
    const gain = absoluteGroupGain(db, members(mix, id), false);
    if (gain !== null) groupGain(id, gain, commit);
  }
  function inputTarget(
    input: number,
    db: number,
    off: boolean,
    commit = false,
  ) {
    const mix = draftRef.current;
    if (!mix) return;
    const group = inputGroups(
      mix.groups || [],
      mix.channels.map((c) => c.input),
    ).find((g) => g.members.includes(input));
    const gain = mix.gains?.[group?.id || "ungrouped"] ?? 0;
    const base = inputBase(db, gain, false);
    if (base !== null)
      channel(
        input,
        off ? { off: true } : { gain_db: base, off: false },
        commit,
      );
  }
  function members(mix: Mix, id: string) {
    const group = inputGroups(
      mix.groups || [],
      mix.channels.map((c) => c.input),
    ).find((g) => g.id === id);
    return mix.channels
      .filter((c) => group?.members.includes(c.input))
      .map((c) => ({ input: c.input, db: c.gain_db, off: c.off }));
  }
  function groupGain(id: string, gain: number, commit = false) {
    const mix = draftRef.current;
    if (!mix) return;
    gain = clampGroupGain(gain, members(mix, id), false);
    change(
      {
        ...mix,
        ...groupLayers(mix.gains, mix.restore_gains, id, gain),
      },
      commit,
    );
  }
  async function saveGroups(groups: RoomGroup[]) {
    if (!(await flush()) || !draftRef.current) return false;
    const mix = draftRef.current;
    const keys = new Set(
      inputGroups(
        groups,
        mix.channels.map((c) => c.input),
      ).map((g) => g.id),
    );
    change(
      {
        ...mix,
        groups,
        gains: Object.fromEntries(
          Object.entries(mix.gains || {}).filter(([id]) => keys.has(id)),
        ),
        restore_gains: Object.fromEntries(
          Object.entries(mix.restore_gains || {}).filter(([id]) =>
            keys.has(id),
          ),
        ),
      },
      true,
    );
    return await flush();
  }
  async function history(action: "undo" | "redo") {
    if (!take || !(await flush())) return;
    try {
      const t = current.current!;
      const value = await api<Saved>("mix", { ...payload(t, t.mix), action });
      current.current = { ...t, ...value };
      setTake(current.current);
      draftRef.current = value.mix;
      setDraft(value.mix);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  const frozen =
    !connected ||
    failed ||
    !s ||
    !["idle", "playing", "paused"].includes(s.state);
  if (!take || !draft)
    return (
      <div className="empty">
        <h1>Mix & Export</h1>
        <p role="status">
          {selection?.take && loading
            ? "Opening selected take…"
            : "Choose a take to open the mixer."}
        </p>
        <NavLink className="button" to="/library">
          Open Library
        </NavLink>
      </div>
    );
  const groups = inputGroups(
    draft.groups || [],
    take.channels.map((c) => c.input),
  );
  const metadataFrozen = frozen || saving || dirty.current;
  return (
    <>
      <div className="page-title">
        <div>
          <span className="eyebrow">STEREO RECORDING DESK</span>
          <h1>Mix & Export</h1>
        </div>
        <div className="actions">
          <span className="save-status">
            {failed
              ? "Unsaved · reload required"
              : saving
                ? "Saving…"
                : dirty.current
                  ? "Unsaved changes…"
                  : "Settings saved"}
          </span>
          <NavLink className="button" to="/library">
            Choose take
          </NavLink>
        </div>
      </div>
      <p className="desk-context">
        Stereo mix → Main LR · Saved with this take · Live input levels stay
        unchanged.
      </p>
      <nav className="workspace-tabs" aria-label="Mix and export workspace">
        <button
          aria-pressed={workspace === "mix"}
          onClick={() => setWorkspace("mix")}
        >
          Mix
        </button>
        <button
          aria-pressed={workspace === "export"}
          onClick={() => setWorkspace("export")}
        >
          Export
          {!take.preview_ready || dirty.current
            ? " · needs updating"
            : " · ready"}
        </button>
      </nav>
      <details className="desk-playback">
        <summary>Audition &amp; sections · {take.take}</summary>
        <DeskTransport take={take} mode="audition" beforePlay={flush} />
      </details>
      <section
        className="desk-export export-workspace"
        hidden={workspace !== "export"}
      >
        <h2>Export &amp; browser preview</h2>
        <p>
          Generate files from the saved stereo mix. Browser preview plays on
          this device; console audition plays through Main LR.
        </p>
        <div className="export-state">
          <span className="badge">
            {s?.render.state === "rendering" || s?.render.state === "queued"
              ? "Generating…"
              : take.preview_ready && !dirty.current
                ? "Export ready"
                : take.preview
                  ? "Export needs updating"
                  : "Not generated"}
          </span>
        </div>
        {s?.state !== "idle" && (
          <p className="notice">
            Stop or disarm the transport before generating an export.
          </p>
        )}
        <div className="actions">
          <button
            disabled={
              frozen ||
              !!busy ||
              s?.state !== "idle" ||
              saving ||
              ["queued", "rendering"].includes(s?.render.state || "")
            }
            onClick={async () => {
              if (await flush())
                await run("render", {
                  session: take.session,
                  take: take.take,
                });
            }}
          >
            Generate preview
          </button>
          {take.preview_ready && !dirty.current && (
            <>
              <a
                className="button"
                href={file(take.session, take.take, "mix.wav")}
                download
              >
                Download WAV
              </a>
              <a
                className="button"
                href={file(take.session, take.take, "preview.mp3")}
                download
              >
                Download MP3
              </a>
              <button
                disabled={frozen || s?.state !== "idle" || !!busy}
                onClick={() =>
                  run("play", {
                    session: take.session,
                    take: take.take,
                    mode: "stereo",
                  })
                }
              >
                Play rendered stereo
              </button>
            </>
          )}
        </div>
        <p className="preview-status">
          {s?.render.state === "rendering" || s?.render.state === "queued"
            ? "Generating your stereo preview…"
            : take.preview_ready && !dirty.current
              ? `Preview matches the saved mix. Export attenuation: ${take.preview?.attenuation_db.toFixed(2)} dB`
              : take.preview
                ? "Preview outdated — generate again to include your latest edits."
                : "Generate a preview to export the current mix."}
        </p>
        {take.preview_ready && !dirty.current && (
          <div className="desk-browser-preview">
            <h3>Browser preview</h3>
            <audio
              controls
              preload="none"
              aria-label="Rendered mix browser preview"
              src={file(take.session, take.take, "preview.mp3")}
            />
          </div>
        )}
        {s?.render.error && <p role="alert">{s.render.error}</p>}
      </section>
      {failed && (
        <div className="notice">
          The last edit was not saved. Your draft is still on screen.
          <button onClick={() => load(true)}>Reload latest</button>
        </div>
      )}
      <div hidden={workspace !== "mix"}>
        <div className="desk-toolbar">
          <div className="segmented" role="group" aria-label="Mix views">
            {["groups", "inputs"].map((v) => (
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
          <details className="editing-tools">
            <summary>Edit tools</summary>
            <div className="actions">
              <EditHistory
                value={take.mix_history}
                disabled={frozen || saving}
                onAction={history}
                onReload={() => load(true)}
              />
              <button disabled={metadataFrozen} onClick={() => setEditor(null)}>
                ＋ Create group
              </button>
            </div>
          </details>
        </div>
        {filter && (
          <div className="actions">
            <strong>{groups.find((g) => g.id === filter)?.name}</strong>
            <button onClick={() => setFilter(null)}>All inputs</button>
            {filter !== "ungrouped" && (
              <button
                disabled={metadataFrozen}
                onClick={() => setEditor(groups.find((g) => g.id === filter)!)}
              >
                Edit group
              </button>
            )}
          </div>
        )}
        <MixingDesk>
          <div
            className="desk-bank"
            tabIndex={0}
            role="region"
            aria-label="Mix channel strips, scroll horizontally for more"
          >
            {view === "groups"
              ? groups.map((g, i) => {
                  const summary = groupSummary(
                    members(draft, g.id),
                    draft.gains?.[g.id] ?? 0,
                  );
                  return (
                    <GroupStrip
                      key={g.id}
                      group={g}
                      color={groupColor(g.name)}
                      displayLevel={summary.level}
                      highestName={
                        take.channels.find(
                          (c) => c.input === summary.highestInput,
                        )?.name
                      }
                      allOff={summary.allOff}
                      off={summary.off}
                      disabled={frozen}
                      editingDisabled={metadataFrozen}
                      level={
                        audition
                          ? Math.max(
                              0,
                              ...g.members.map(
                                (n) => s?.engine.mix_meters?.[n - 1] || 0,
                              ),
                            )
                          : 0
                      }
                      onLevel={(n, commit) => groupLevel(g.id, n, commit)}
                      onOff={(commit) => groupGain(g.id, -60, commit)}
                      onRestore={() =>
                        groupGain(
                          g.id,
                          draftRef.current?.restore_gains?.[g.id] ?? 0,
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
              : take.channels.map((c, i) => {
                  const group = groups.find((g) => g.members.includes(c.input));
                  if (filter && group?.id !== filter) return null;
                  const m = draft.channels.find((v) => v.input === c.input)!;
                  const shown = inputLevel(
                    m.gain_db,
                    draft.gains?.[group?.id || "ungrouped"] ?? 0,
                    !!m.off,
                  );
                  return (
                    <Strip
                      key={c.input}
                      name={c.name}
                        number={String(c.input)}
                      color={groupColor(group?.name || "Ungrouped")}
                      icon={draft.icons?.[String(c.input)] || "auto"}
                      onPicture={() => setIconInput(c.input)}
                      value={shown.level}
                      min={-120}
                      max={12}
                      offDetent
                      off={shown.off}
                      level={audition ? s?.engine.mix_meters?.[c.input - 1] : 0}
                      disabled={frozen || shown.groupOff}
                      onChange={(n, off) => inputTarget(c.input, n, !!off)}
                      onCommit={(n, off) =>
                        inputTarget(c.input, n, !!off, true)
                      }
                      foot={
                        <>
                          <span className="strip-base">
                            Base {dbText(m.gain_db, -Infinity)} dB
                          </span>
                          {shown.groupOff && (
                            <button
                              className="edit-retained-base"
                              disabled={frozen}
                              onClick={() => setBaseInput(c.input)}
                            >
                              Edit base
                            </button>
                          )}
                          <button
                            className={m.mute ? "active mute" : ""}
                            aria-pressed={m.mute}
                            disabled={frozen}
                            onClick={() =>
                              channel(c.input, { mute: !m.mute }, true)
                            }
                          >
                            Mute
                          </button>
                          <button
                            className={m.solo ? "active solo" : ""}
                            aria-pressed={m.solo}
                            disabled={frozen}
                            onClick={() =>
                              channel(c.input, { solo: !m.solo }, true)
                            }
                          >
                            Solo
                          </button>
                        </>
                      }
                    >
                      <span
                        className="group-members"
                        title={group?.name || "Ungrouped"}
                      >
                        {group?.name || "Ungrouped"}
                      </span>
                      <PanControl
                        name={c.name}
                        value={m.pan}
                        disabled={frozen}
                        onChange={(n) => channel(c.input, { pan: n })}
                        onCommit={(n) => channel(c.input, { pan: n }, true)}
                      />
                    </Strip>
                  );
                })}
          </div>
          <Strip
            master
            name="Stereo master"
            number="MAIN LR"
            color={3}
            value={draft.master_db}
            min={-60}
            max={12}
            level={
              audition ? Math.max(...(s?.engine.meters.slice(16) || [0])) : 0
            }
            disabled={frozen}
            onChange={(n) => change({ ...draftRef.current!, master_db: n })}
            onCommit={(n) =>
              change({ ...draftRef.current!, master_db: n }, true)
            }
            foot={
              <span>
                {audition && Number(s?.engine.gain_reduction_db) < -0.05
                  ? `Protection ${s?.engine.gain_reduction_db?.toFixed(1)} dB`
                  : "Peak protection ready"}
              </span>
            }
          >
            <span className="master-label">Stereo · USB 17–18</span>
          </Strip>
        </MixingDesk>
      </div>
      {baseInput !== null && (
        <InputBaseEditor
          key={baseInput}
          name={
            take.channels.find((c) => c.input === baseInput)?.name ||
            `Input ${baseInput}`
          }
          value={draft.channels.find((c) => c.input === baseInput)!.gain_db}
          off={!!draft.channels.find((c) => c.input === baseInput)!.off}
          disabled={frozen}
          onClose={() => setBaseInput(null)}
          onSave={(n, off) => channel(baseInput, { gain_db: n, off }, true)}
        />
      )}
      {editor !== undefined && (
        <GroupEditor
          inputs={take.channels}
          groups={draft.groups || []}
          group={editor || undefined}
          disabled={metadataFrozen}
          onClose={() => setEditor(undefined)}
          onDelete={() => {
            if (editor) setRemove(editor);
          }}
          onSave={async (g) => {
            if (
              await saveGroups(replaceGroup(draftRef.current?.groups || [], g))
            )
              setEditor(undefined);
          }}
        />
      )}
      {remove && (
        <Modal title={`Delete ${remove.name}?`} onClose={() => setRemove(null)}>
          <p>
            Its inputs will move to Ungrouped and follow that group’s gain. The
            individual input settings are kept.
          </p>
          <div className="actions">
            <button onClick={() => setRemove(null)}>Cancel</button>
            <button
              className="danger"
              disabled={metadataFrozen}
              onClick={async () => {
                if (
                  await saveGroups(
                    (draftRef.current?.groups || []).filter(
                      (g) => g.id !== remove.id,
                    ),
                  )
                ) {
                  setRemove(null);
                  setEditor(undefined);
                  setFilter(null);
                }
              }}
            >
              Delete
            </button>
          </div>
        </Modal>
      )}
      {iconInput !== null && (
        <InputPicture
          name={
            take.channels.find((c) => c.input === iconInput)?.name || "Input"
          }
          disabled={metadataFrozen}
          onClose={() => setIconInput(null)}
          onSelect={async (icon) => {
            if (!(await flush()) || !draftRef.current) return;
            change(
              {
                ...draftRef.current,
                icons: { ...draftRef.current.icons, [iconInput]: icon },
              },
              true,
            );
            if (await flush()) setIconInput(null);
          }}
        />
      )}
    </>
  );
}
