import { useEffect, useEffectEvent, useMemo, useRef, useState, type ComponentProps, type ReactNode } from "react";
import { api, ApiError } from "./api";
import { ReferenceAlignment } from "./ReferenceAlignment";
import { ChartRuler, type MarkerControls } from "./SectionMarkerHandles";
import { ranges, type Song, type SongLibrary, type SongOptions } from "./song-types";
import { chordAt, lyricAt, lyricTimeline } from "./lyric-timeline";
import { referenceLyricPosition, type ReferenceInfo } from "./useReferencePlayback";
import type { SongClockFeed } from "./song-clock";

type WaveProps = ComponentProps<typeof ReferenceAlignment>;
type Snapshot = { song: Song; revision: string; reference: ReferenceInfo };
type Moves = Record<string, number>;
type Change = {
  lane: string;
  label: string | null;
  from: string;
  to: string;
  start: number | null;
  end?: number;
};
type Result = { song: Song; changes: Change[] };
type Calibration = NonNullable<ReferenceInfo["alignment"]>;

function gridPreview(info: ReferenceInfo, value: Calibration): ReferenceInfo {
  const saved = info.alignment;
  if (!saved || !info.anchors.length) return info;
  const origin = info.anchors[0].seconds - saved.offset_seconds;
  return {
    ...info,
    alignment: value,
    alignment_dirty: true,
    anchors: info.anchors.map((a) => ({
      ...a,
      seconds:
        origin + ((a.seconds - saved.offset_seconds - origin) * saved.bpm) / value.bpm + value.offset_seconds,
    })),
  };
}

function AuditionReadout({
  song,
  reference,
  feed,
  runId,
}: {
  song: Song;
  reference?: ReferenceInfo | null;
  feed: SongClockFeed;
  runId: string;
}) {
  const timeline = useMemo(() => lyricTimeline(song), [song]);
  const [message, setMessage] = useState("");
  const sample = useEffectEvent(() => {
    const clock = reference === undefined ? feed.read(runId) : referenceLyricPosition(song, reference);
    if (!clock) return "";
    const chordId = chordAt(timeline, clock),
      lineId = lyricAt(timeline, clock);
    return [
      clock.section_name,
      `Bar ${clock.song_bar}`,
      `Beat ${clock.beat}`,
      timeline.chords.find((c) => c.id === chordId)?.chord.chord,
      timeline.lines.find((l) => l.id === lineId)?.line.text,
    ]
      .filter(Boolean)
      .join(" · ");
  });
  useEffect(() => {
    const tick = () => setMessage(sample());
    tick();
    const timer = window.setInterval(tick, 40);
    return () => window.clearInterval(timer);
  }, [runId]);
  return <p aria-live="off">{message}</p>;
}

function preservedOnsets(before: ReturnType<typeof lyricTimeline>, after: ReturnType<typeof lyricTimeline>, bar: number) {
  const boundary = bar - 1;
  const nearby = (start: number | null) => start !== null && start >= boundary - 1 && start < boundary + 2;
  const ordered = (a: { start: number | null }, b: { start: number | null }) =>
    Number(a.start! < boundary) - Number(b.start! < boundary) ||
    Math.abs(a.start! - boundary) - Math.abs(b.start! - boundary);

  // A chord already sounding may acquire a fragment at the new boundary. Its
  // original onset is the one a musician needs to recognise in the summary.
  const chords = before.timedChords.filter(c => nearby(c.start) && (c.sustain?.start ?? c.start) === c.start).sort(ordered);
  const chord = chords.find(c => after.timedChords.some(n => n.chord.chord === c.chord.chord && n.start === c.start));
  const lines = before.timed.filter(l => nearby(l.start)).sort(ordered);
  const line = lines.find(l => after.timed.some(n => n.line.text === l.line.text && n.start === l.start));
  return [
    ...(chord ? [{ label: chord.chord.chord, start: chord.start! }] : []),
    ...(line ? [{ label: "“" + line.line.text + "”", start: line.start! }] : []),
  ];
}

export function AlignmentWorkspace({
  song,
  live,
  idle,
  editable,
  options,
  feed,
  activeRun,
  onApply,
  onDirty,
  savedSong,
  libraryRevision,
  gridTools,
  ...wave
}: Omit<WaveProps, "song" | "info" | "alignment" | "markerControls"> & {
  song: Song;
  live: ReferenceInfo | null;
  idle: boolean;
  editable: boolean;
  savedSong: boolean;
  options: SongOptions;
  feed: SongClockFeed;
  activeRun?: string;
  libraryRevision?: string;
  gridTools: ReactNode;
  onApply: (value: SongLibrary) => void;
  onDirty: (value: boolean) => void;
}) {
  const [mode, setMode] = useState<"sections" | "grid">(wave.recovery?.sectionId || !idle ? "grid" : "sections");
  const [savedNotice, setSavedNotice] = useState("");
  const [base, setBase] = useState<Snapshot>();
  const [reload, setReload] = useState(0);
  const [moves, setMoves] = useState<Moves>({});
  const [cal, setCal] = useState<Calibration>();
  const [selected, select] = useState(wave.recovery?.sectionId ?? "");
  const [field, setField] = useState<string>();
  const [result, setResult] = useState<{ moves: Moves; base: Snapshot; value: Result }>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);
  const [audition, setAudition] = useState<{ id: string; reference: boolean }>();
  const hasMoves = Object.keys(moves).length > 0;
  const dirty = hasMoves || !!cal;
  useEffect(() => {
    onDirty(dirty);
    return () => onDirty(false);
  }, [onDirty, dirty]);
  useEffect(() => {
    if (!savedSong) return;
    let active = true;
    api<Snapshot>("songs", { action: "reference-marker-snapshot", song_id: song.id })
      .then((s) => {
        if (active) {
          setBase(s);
          setConflict(false);
          setError("");
        }
      })
      .catch((e) => {
        if (active) setError(String(e));
      });
    return () => {
      active = false;
    };
  }, [song.id, savedSong, reload]);
  const previous = useRef({ idle, libraryRevision });
  const refreshAfterChange = useEffectEvent((libraryChanged: boolean) => {
    if (!dirty) setReload((n) => n + 1);
    else if (libraryChanged && base?.revision !== libraryRevision) setConflict(true);
  });
  useEffect(() => {
    const prior = previous.current;
    previous.current = { idle, libraryRevision };
    if (idle && (!prior.idle || prior.libraryRevision !== libraryRevision))
      refreshAfterChange(prior.libraryRevision !== libraryRevision);
  }, [idle, libraryRevision]);
  useEffect(() => {
    if (!base || !hasMoves || !idle) return;
    let active = true;
    api<Result>("songs", {
      action: "reference-marker-preview",
      song_id: song.id,
      revision: base.revision,
      status_revision: base.reference.status_revision,
      moves,
    })
      .then((value) => {
        if (active) {
          setResult({ value, base, moves });
          setError("");
          setConflict(false);
        }
      })
      .catch((e) => {
        if (active) {
          setError(String(e));
          setConflict(e instanceof ApiError && e.status === 409);
        }
      });
    return () => {
      active = false;
    };
  }, [base, moves, hasMoves, idle, song.id]);
  const preview = result?.moves === moves && result.base === base ? result.value : undefined;
  const original = base?.song ?? song;
  const entries = ranges(original);
  const total = entries.at(-1)?.end ?? 0;
  const markers = entries
    .filter((e) => e.start !== null)
    .map((e, i) => ({
      id: e.section.id,
      name: e.section.name,
      bar: moves[e.section.id] ?? e.start!,
      movable:
        i > 0 &&
        (entries[i - 1].section.meter || original.meter) === (e.section.meter || original.meter) &&
        (entries[i - 1].section.bpm || original.bpm) === (e.section.bpm || original.bpm),
    }));
  const index = Math.max(
    1,
    markers.findIndex((m) => m.id === selected),
  );
  const marker = markers[index];
  const source = idle ? (base?.reference ?? live) : (live ?? base?.reference);
  const locked = !editable || !idle || !base || busy || !!cal;
  const compatible = marker?.movable;
  const controls: MarkerControls = {
    markers,
    selected: marker?.id ?? "",
    total,
    disabled: locked,
    select: (id) => {
      select(id);
      setField(undefined);
    },
    move: (id, bar) => {
      const i = markers.findIndex((m) => m.id === id);
      if (locked || i < 1 || !markers[i].movable) return;
      select(id);
      setField(undefined);
      if (!Number.isInteger(bar) || bar <= markers[i - 1].bar || bar >= (markers[i + 1]?.bar ?? total + 1)) {
        setError("Keep at least one bar in each neighbouring section.");
        return;
      }
      setError("");
      setSavedNotice("");
      setMoves((prior) => {
        const next = { ...prior, [id]: bar };
        if (bar === entries[i].start) delete next[id];
        return next;
      });
    },
  };
  const displayed = hasMoves && preview ? preview.song : original;
  const info = useMemo(() => {
    if (!source) return null;
    let next = idle && cal ? gridPreview(source, cal) : source;
    if (idle && preview && hasMoves && base) {
      const before = new Map(ranges(base.song).map((e) => [e.section.id, e.start!]));
      const after = ranges(preview.song);
      let i = 0;
      next = {
        ...next,
        anchors: next.anchors.map((a) => {
          const bar = before.get(a.section_id)! + a.bar - 1;
          while (i + 1 < after.length && after[i + 1].start! <= bar) i++;
          return { ...a, section_id: after[i].section.id, bar: bar - after[i].start! + 1 };
        }),
      };
    }
    return next;
  }, [base, source, cal, preview, hasMoves, idle]);
  async function command(action: string) {
    if (!base || busy) return;
    setBusy(true);
    setError("");
    const payload = {
      action: "reference-marker-" + action,
      song_id: song.id,
      revision: base.revision,
      status_revision: base.reference.status_revision,
      moves,
      section_id: marker?.id,
    };
    try {
      if (action === "save") {
        const value = await api<SongLibrary>("songs", payload);
        onApply(value);
        setSavedNotice("Section changes saved");
        setMoves({});
        setResult(undefined);
        setReload((n) => n + 1);
      } else if (action === "audition") {
        const response = await api<{ run_id?: string; token?: string }>("songs", {
          ...payload,
          options,
          request_id: crypto.randomUUID(),
        });
        if (response.token) {
          const played = await api<{ run_id: string }>("songs", { action: "start", token: response.token });
          setAudition({ id: played.run_id, reference: false });
        } else if (response.run_id) setAudition({ id: response.run_id, reference: true });
      } else {
        const reference = await api<ReferenceInfo>("songs", { ...payload, alignment: cal });
        setBase({ ...base, reference });
        setCal(undefined);
      }
    } catch (e) {
      setError(String(e));
      setConflict(e instanceof ApiError && e.status === 409);
    } finally {
      setBusy(false);
    }
  }
  const previewTimeline = useMemo(() => lyricTimeline(displayed), [displayed]);
  function barBeat(pos: number) {
    const span = previewTimeline.sections.find((s) => s.start <= pos && pos < s.end);
    if (!span) return "song end";
    return `bar ${Math.floor(pos) + 1} beat ${Number((1 + (pos % 1) * span.pulses).toFixed(3))}`;
  }
  const originalTimeline = useMemo(() => hasMoves ? lyricTimeline(original) : null, [hasMoves, original]);
  const names = new Map(markers.map(m => [m.id, m.name]));
  const changes = preview?.changes ?? [];
  const recording = (base?.reference ?? info)?.asset === "retained";
  const sectionsMode = mode === "sections" && (!!marker || !recording);
  const canCalibrate = !!base && idle && editable && !hasMoves && !busy;
  const inAudition = !!audition && audition.id === activeRun && !idle;
  const moveCount = Object.keys(moves).length;
  const minBar = marker ? markers[index - 1].bar + 1 : 1;
  const maxBar = (markers[index + 1]?.bar ?? total + 1) - 1;
  const delta = marker ? marker.bar - entries[index].start! : 0;
  const selectedBar = marker?.bar;
  const summary = useMemo(() => preview && originalTimeline && selectedBar && delta
    ? preservedOnsets(originalTimeline, previewTimeline, selectedBar) : [], [preview, originalTimeline, previewTimeline, selectedBar, delta]);
  function refresh() {
    setBase(undefined);
    setResult(undefined);
    setConflict(false);
    setReload(n => n + 1);
  }
  function revertMoves() {
    setMoves({});
    setError("");
    setConflict(false);
    setField(undefined);
    setResult(undefined);
    setSavedNotice("");
  }
  return (
    <>
      <div className="alignment-mode-row">
        <div className="alignment-modes" role="group" aria-label="Edit mode">
          <button type="button" aria-pressed={sectionsMode} disabled={(!marker && recording) || (!sectionsMode && (dirty || !idle || busy))}
            onClick={() => setMode("sections")}>Section starts</button>
          {recording && <button type="button" aria-pressed={!sectionsMode}
            disabled={sectionsMode && (dirty || busy || inAudition)}
            onClick={() => setMode("grid")}>Recording grid</button>}
        </div>
        <span className="alignment-song-title">{song.title}</span>
      </div>
      <div className="alignment-scroll">
        <div className={sectionsMode ? "alignment-content section-marker-editor" : "alignment-content"}>
          {sectionsMode && marker && <div className="marker-tools">
            <label>Section
              <select value={marker.id} disabled={!idle || busy} onChange={e => controls.select(e.target.value)}>
                {markers.slice(1).map(m => <option key={m.id} value={m.id}>{m.name}</option>)}
              </select>
            </label>
            <div className="marker-destination">
              <label htmlFor="alignment-start-bar">Start at song bar</label>
              <div className="marker-stepper">
                <button type="button" aria-label="Move one bar earlier" disabled={locked || !compatible || marker.bar <= minBar}
                  onClick={() => controls.move(marker.id, marker.bar - 1)}>−1 bar</button>
                <input id="alignment-start-bar" type="number" aria-label="Start at song bar" step={1} min={minBar} max={maxBar}
                  disabled={locked || !compatible} value={field ?? marker.bar} onChange={e => setField(e.target.value)}
                  onKeyDown={e => { if (e.key === "Enter") e.currentTarget.blur(); }}
                  onBlur={e => { if (field !== undefined) controls.move(marker.id, e.currentTarget.valueAsNumber); }} />
                <button type="button" aria-label="Move one bar later" disabled={locked || !compatible || marker.bar >= maxBar}
                  onClick={() => controls.move(marker.id, marker.bar + 1)}>+1 bar</button>
              </div>
            </div>
          </div>}
          {!sectionsMode && gridTools}
          {info && recording && (
            <ReferenceAlignment
              {...wave}
              song={idle ? displayed : song}
              info={info}
              alignment={
                info.alignment ??
                info.review?.edited_grid?.calibration ?? { offset_seconds: 0, bpm: original.bpm ?? 120 }
              }
              disabled={wave.disabled || (idle ? !canCalibrate : !!audition && audition.id === activeRun)}
              markerControls={sectionsMode ? controls : undefined}
              recovery={!sectionsMode && wave.recovery ? { ...wave.recovery, disabled: wave.recovery.disabled || dirty } : undefined}
              onAlign={async (value) => {
                if (!idle) return wave.onAlign(value);
                if (canCalibrate && info.alignment) setCal({ ...info.alignment, ...value });
              }}
              onSave={idle ? () => void command("calibrate") : wave.onSave}
              onRevert={
                idle
                  ? () => {
                      setCal(undefined);
                      refresh();
                    }
                  : wave.onRevert
              }
            />
          )}
          {sectionsMode && marker && (!recording || !info?.anchors.length) && <ChartRuler controls={controls} />}
          {!sectionsMode && recording && base?.reference.timing === "missing" && !base.reference.review?.edited_grid && (
            <button disabled={!editable || !idle || busy} onClick={() => void command("prepare-grid")}>Prepare estimated grid</button>
          )}
          {!sectionsMode && info?.review?.summary && idle && <p className="hint">{info.review.summary}</p>}
          {sectionsMode && <>
            {!marker && <p>Add bar counts for at least two sections to move a section start.</p>}
            {marker && !compatible && <p>This boundary has a written tempo or meter change.</p>}
            {recording && base && !base.reference.anchors.length && <p>Open Recording grid to prepare or recover the reference beats.</p>}
            {!savedSong && <p>Save this song to edit its section markers.</p>}
            {savedSong && !editable && idle && <p>Finish pending song or timeline edits before moving markers.</p>}
            {preview && hasMoves && <section className="marker-review" aria-label="Move preview">
              {marker && delta !== 0 && <>
                <h3>{marker.name} starts {Math.abs(delta) === 1 ? "one bar" : Math.abs(delta) + " bars"} {delta < 0 ? "earlier" : "later"}.</h3>
                <p>{markers[index - 1].name} ends at bar {marker.bar - 1}.</p>
                {summary.map(({ label, start }) => <p key={label}>{label} stays on {barBeat(start)}.</p>)}
              </>}
              <details>
                <summary>Show details</summary>
                <ul aria-label="Changed section ranges">
                  {markers.map((m,i) => {
                    const end = (markers[i + 1]?.bar ?? total + 1) - 1;
                    return m.bar !== entries[i].start || end !== entries[i].end
                      ? <li key={m.id}>{m.name} · bars {entries[i].start}–{entries[i].end} → {m.bar}–{end}</li> : null;
                  })}
                </ul>
                {changes.length > 0 && <ul aria-label="Material at the boundary">
                  {changes.map((c,i) => <li key={i}>{c.label || "Blank line"} · {c.start === null ? "Unplaced"
                    : barBeat(c.start) + (c.lane === "chords" && c.end != null ? " until " + barBeat(c.end) : "")}
                    {" · "}{names.get(c.from)}{c.from !== c.to && " → " + names.get(c.to)}</li>)}
                </ul>}
              </details>
            </section>}
          </>}
          {error && <p role="alert">{error}</p>}
          {(conflict || (error && !base)) && <button disabled={busy || !idle} onClick={refresh}>Refresh preview</button>}
        </div>
      </div>
      {sectionsMode && marker && <footer className="marker-footer">
        <div className="marker-feedback" role="status">
          {busy ? "Working on alignment…" : hasMoves ? moveCount + " unsaved section " + (moveCount === 1 ? "change" : "changes") : savedNotice}
        </div>
        {inAudition && <AuditionReadout song={displayed} runId={audition.id} feed={feed} reference={audition.reference ? live : undefined} />}
        <div className="marker-footer-actions">
          <button className="marker-revert" disabled={!idle || busy || !hasMoves} onClick={revertMoves}>Revert</button>
          {inAudition
            ? <button onClick={() => void api("songs", {action: audition.reference ? "reference-stop" : "stop", run_id: audition.id})
                .catch(e => setError(String(e)))}>Stop audition</button>
            : <button disabled={locked || (hasMoves && !preview) || conflict} onClick={() => void command("audition")}>
                Audition bars {Math.max(1,marker.bar - 1)}–{Math.min(total,marker.bar + 1)}
              </button>}
          <button className="primary" disabled={locked || !hasMoves || !preview || conflict}
            onClick={() => void command("save")}>Save changes</button>
        </div>
      </footer>}
    </>
  );
}
