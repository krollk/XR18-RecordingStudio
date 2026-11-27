import { useEffect, useEffectEvent, useMemo, useRef, useState, type ComponentProps } from "react";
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
  onApply: (value: SongLibrary) => void;
  onDirty: (value: boolean) => void;
}) {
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
  const names = new Map(markers.map((m) => [m.id, m.name]));
  const changes = preview?.changes ?? [];
  const shown = changes.filter(
    (c) =>
      c.start === null ||
      c.from !== c.to ||
      (marker && c.start < marker.bar + 1 && (c.end ?? c.start) >= marker.bar - 2),
  );
  const recording = (base?.reference ?? info)?.asset === "retained";
  const canCalibrate = !!base && idle && editable && !hasMoves && !busy;
  function refresh() {
    setBase(undefined);
    setResult(undefined);
    setConflict(false);
    setReload((n) => n + 1);
  }
  return (
    <>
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
          markerControls={marker && !wave.recovery?.open ? controls : undefined}
          recovery={wave.recovery && { ...wave.recovery, disabled: wave.recovery.disabled || dirty }}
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
      {recording && base?.reference.timing === "missing" && !base.reference.review?.edited_grid && (
        <button disabled={!editable || !idle || busy} onClick={() => void command("prepare-grid")}>
          Prepare estimated grid
        </button>
      )}
      {info?.review?.summary && idle && <p className="hint">{info.review.summary}</p>}
      {marker && (
        <fieldset className="section-marker-editor">
          <legend>Move section starts</legend>
          {!recording && <ChartRuler controls={controls} />}
          <div className="reference-wave-controls">
            <label>
              Section
              <select value={marker.id} onChange={(e) => controls.select(e.target.value)}>
                {markers.slice(1).map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Start at song bar
              <input
                type="number"
                aria-label="Start at song bar"
                step={1}
                min={markers[index - 1].bar + 1}
                max={(markers[index + 1]?.bar ?? total + 1) - 1}
                disabled={locked || !compatible}
                value={field ?? marker.bar}
                onChange={(e) => setField(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") e.currentTarget.blur();
                }}
                onBlur={(e) => {
                  if (field !== undefined) controls.move(marker.id, e.currentTarget.valueAsNumber);
                }}
              />
            </label>
          </div>
          {!compatible && <p>This boundary has a written tempo or meter change.</p>}
          {!savedSong && <p>Save this song to edit its section markers.</p>}
          {savedSong && !editable && idle && (
            <p>Finish pending song or timeline edits before moving markers.</p>
          )}
          {markers.some((m, i) => m.bar !== entries[i].start) && (
            <ul aria-label="Changed section ranges">
              {markers.map((m, i) => {
                const last = (markers[i + 1]?.bar ?? total + 1) - 1;
                return m.bar !== entries[i].start || last !== entries[i].end ? (
                  <li key={m.id}>
                    {m.name} · bars {entries[i].start}–{entries[i].end} → {m.bar}–{last}
                  </li>
                ) : null;
              })}
            </ul>
          )}
          {shown.length > 0 && (
            <ul aria-label="Material at the boundary" className="marker-changes">
              {shown.map((c, i) => (
                <li key={i}>
                  {c.label || "Blank line"} ·{" "}
                  {c.start === null
                    ? "Unplaced"
                    : `${barBeat(c.start)}${c.lane === "chords" && c.end != null ? " until " + barBeat(c.end) : ""}`}
                  {" · "}
                  {names.get(c.from)}
                  {c.from !== c.to && ` → ${names.get(c.to)}`}
                </li>
              ))}
            </ul>
          )}
          <div className="actions">
            <button
              type="button"
              disabled={locked || !marker || (hasMoves && !preview) || conflict}
              onClick={() => void command("audition")}
            >
              Audition transition
            </button>
            {audition && audition.id === activeRun && !idle && (
              <button
                onClick={() =>
                  void api("songs", {
                    action: audition.reference ? "reference-stop" : "stop",
                    run_id: audition.id,
                  }).catch((e) => setError(String(e)))
                }
              >
                Stop audition
              </button>
            )}
            <button
              className="primary"
              disabled={locked || !hasMoves || !preview || conflict}
              onClick={() => void command("save")}
            >
              Save section moves
            </button>
            <button
              disabled={!idle || busy || !hasMoves}
              onClick={() => {
                setMoves({});
                setError("");
                setField(undefined);
                setResult(undefined);
              }}
            >
              Revert section moves
            </button>
          </div>
          {audition && audition.id === activeRun && !idle && (
            <AuditionReadout
              song={displayed}
              runId={audition.id}
              feed={feed}
              reference={audition.reference ? live : undefined}
            />
          )}
        </fieldset>
      )}
      {busy && <p role="status">Working on alignment…</p>}
      {error && <p role="alert">{error}</p>}
      {(conflict || (error && !base)) && (
        <button disabled={busy || !idle} onClick={refresh}>
          Refresh preview
        </button>
      )}
    </>
  );
}
