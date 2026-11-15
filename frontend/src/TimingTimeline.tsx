import { useEffect, useMemo, useRef, useState, type PointerEvent } from "react";
import { api } from "./api";
import type { SongLibrary } from "./song-types";
import {
  addChord,
  moveMarker,
  musicalLabel,
  musicalPosition,
  recordingTime,
  removeChord,
  snapTime,
  type TimelineData,
  type TimelineDraft,
} from "./timing-timeline";
import "./timing-timeline.css";

export function TimingTimeline({
  jobId,
  sectionId,
  revision,
  disabled,
  onSaved,
  onClose,
  initialLane = "chords",
}: {
  jobId: string;
  sectionId: string;
  revision: string;
  disabled: boolean;
  onSaved: (library: SongLibrary) => void;
  onClose?: () => void;
  initialLane?: "chords" | "lyrics";
}) {
  const [data, setData] = useState<TimelineData | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let stopped = false;
    setData(null);
    setError("");
    api<TimelineData>("songs", {
      action: "timing-repair-timeline",
      id: jobId,
      section_id: sectionId,
      revision,
    })
      .then((v) => {
        if (!stopped) setData(v);
      })
      .catch((e) => {
        if (!stopped) setError(String(e));
      });
    return () => {
      stopped = true;
    };
  }, [jobId, sectionId, revision, attempt]);
  return (
    <section
      className="timing-workbench"
      aria-label="Waveform listening review"
    >
      <div className="tw-heading">
        <strong>Listening workbench{data ? ` · ${data.name}` : ""}</strong>
        {onClose && <button onClick={onClose}>Close timeline</button>}
      </div>
      {error ? (
        <p role="alert">
          {error}{" "}
          <button onClick={() => setAttempt((n) => n + 1)}>
            Retry waveform
          </button>
        </p>
      ) : !data ? (
        <p role="status">Preparing the recording waveform…</p>
      ) : (
        <Workbench
          key={`${jobId}:${sectionId}:${revision}`}
          data={data}
          jobId={jobId}
          revision={revision}
          disabled={disabled}
          onSaved={onSaved}
          initialLane={initialLane}
        />
      )}
    </section>
  );
}

function Workbench({
  data,
  jobId,
  revision,
  disabled,
  onSaved,
  initialLane,
}: {
  data: TimelineData;
  jobId: string;
  revision: string;
  disabled: boolean;
  onSaved: (v: SongLibrary) => void;
  initialLane: "chords" | "lyrics";
}) {
  const cacheKey = `xr18-timeline-v1:${jobId}:${data.section_id}:${revision}`;
  const initial: TimelineDraft = useMemo(
    () => ({ chords: data.chords, lyrics: data.lyrics }),
    [data],
  );
  const [draft, setDraft] = useState<TimelineDraft>(() => {
    try {
      const cached = JSON.parse(localStorage.getItem(cacheKey) || "null");
      if (
        cached &&
        Array.isArray(cached.chords) &&
        Array.isArray(cached.lyrics) &&
        cached.lyrics.length === data.lyrics.length
      )
        return cached;
    } catch {
      /* Storage can be unavailable. */
    }
    return initial;
  });
  const [past, setPast] = useState<TimelineDraft[]>([]),
    [future, setFuture] = useState<TimelineDraft[]>([]);
  const [selected, setSelected] = useState(
    (initialLane === "lyrics" ? draft.lyrics[0]?.id : draft.chords[0]?.id) ||
      draft.chords[0]?.id ||
      draft.lyrics[0]?.id ||
      "",
  );
  const [snap, setSnap] = useState("beat"),
    [zoom, setZoom] = useState(1),
    [offset, setOffset] = useState(0);
  const [position, setPosition] = useState(data.start_seconds),
    [playing, setPlaying] = useState(false);
  const [loop, setLoop] = useState<{ start: number; end: number } | null>(null),
    [looping, setLooping] = useState(false);
  const [speed, setSpeed] = useState(1),
    [acceptedChords, setAcceptedChords] = useState(false),
    [acceptedLyrics, setAcceptedLyrics] = useState(false);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const [drag, setDrag] = useState<{
    id?: string;
    edge: "start" | "end";
    origin: number;
    value: number;
    before: TimelineDraft;
  } | null>(null);
  const dragRef = useRef<typeof drag>(null),
    audio = useRef<HTMLAudioElement>(null);
  const waveform = useRef<SVGSVGElement>(null);
  const [width, setWidth] = useState(1000);
  useEffect(() => {
    const element = waveform.current;
    if (!element) return;
    const observer = new ResizeObserver((entries) =>
      setWidth(Math.max(1, entries[0].contentRect.width)),
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  const locked = busy || disabled;
  const duration = data.end_seconds - data.start_seconds,
    span = duration / zoom;
  const start = data.start_seconds + Math.min(offset, duration - span),
    end = start + span;
  const x = (t: number) => ((t - start) / span) * width;
  const activeChord = draft.chords.find((c) => c.id === selected),
    activeLyric = draft.lyrics.find((l) => l.id === selected);
  const active = activeChord || activeLyric;
  const changed = useMemo(
    () => JSON.stringify(draft) !== JSON.stringify(initial),
    [draft, initial],
  );
  useEffect(() => {
    try {
      localStorage.setItem(cacheKey, JSON.stringify(draft));
    } catch {
      /* Keep the in-memory draft. */
    }
  }, [cacheKey, draft]);
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (changed) {
        event.preventDefault();
        event.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [changed]);
  useEffect(() => {
    if (locked) audio.current?.pause();
  }, [locked]);
  useEffect(() => {
    if (!playing) return;
    let frame = 0,
      lastDraw = 0;
    const tick = (now: number) => {
      const player = audio.current;
      if (!player) return;
      let t = data.start_seconds + player.currentTime;
      if (looping && loop && (t >= loop.end || t < loop.start - 0.03)) {
        player.currentTime = loop.start - data.start_seconds;
        t = loop.start;
      }
      if (now - lastDraw >= 33) {
        setPosition(t);
        lastDraw = now;
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing, looping, loop, data.start_seconds]);
  function commit(value: TimelineDraft, before = draft) {
    if (locked || JSON.stringify(value) === JSON.stringify(before)) return;
    setPast((p) => [...p.slice(-99), before]);
    setFuture([]);
    setDraft(value);
    setAcceptedChords(false);
    setAcceptedLyrics(false);
    setError("");
  }
  function undo() {
    const value = past.at(-1);
    if (!value || locked) return;
    setFuture((f) => [draft, ...f]);
    setPast((p) => p.slice(0, -1));
    setDraft(value);
    setAcceptedChords(false);
    setAcceptedLyrics(false);
  }
  function redo() {
    const value = future[0];
    if (!value || locked) return;
    setPast((p) => [...p, draft]);
    setFuture((f) => f.slice(1));
    setDraft(value);
    setAcceptedChords(false);
    setAcceptedLyrics(false);
  }
  function seek(t: number) {
    const value = Math.max(data.start_seconds, Math.min(data.end_seconds, t));
    setPosition(value);
    if (audio.current) audio.current.currentTime = value - data.start_seconds;
  }
  async function play() {
    const player = audio.current;
    if (!player || locked) return;
    if (!player.paused) {
      player.pause();
      return;
    }
    if (looping && loop && (position < loop.start || position >= loop.end))
      seek(loop.start);
    try {
      await player.play();
    } catch {
      setError("The recording could not play. Try Play again.");
    }
  }
  const snapped = (t: number) => snapTime(t, data.segments, data.pulses, snap);
  function pointerTime(e: PointerEvent<SVGSVGElement>) {
    const rect = e.currentTarget.getBoundingClientRect();
    return Math.max(
      data.start_seconds,
      Math.min(
        data.end_seconds,
        start + ((e.clientX - rect.left) / rect.width) * span,
      ),
    );
  }
  function down(e: PointerEvent<SVGSVGElement>) {
    if (locked || e.button !== 0) return;
    const marker = (e.target as Element).closest("[data-marker]");
    const value = pointerTime(e),
      id = marker?.getAttribute("data-marker") || undefined;
    if (id) setSelected(id);
    dragRef.current = {
      id,
      edge: marker?.getAttribute("data-edge") === "end" ? "end" : "start",
      origin: value,
      value,
      before: draft,
    };
    setDrag(dragRef.current);
    e.currentTarget.setPointerCapture(e.pointerId);
    e.preventDefault();
  }
  function move(e: PointerEvent<SVGSVGElement>) {
    if (!dragRef.current) return;
    const d = { ...dragRef.current, value: pointerTime(e) };
    dragRef.current = d;
    setDrag(d);
  }
  function up(e: PointerEvent<SVGSVGElement>) {
    const d = dragRef.current;
    dragRef.current = null;
    setDrag(null);
    if (!d || locked) return;
    const value = pointerTime(e);
    if (Math.abs(value - d.origin) < span * 0.003) {
      if (!d.id) seek(value);
      return;
    }
    if (d.id)
      commit(moveMarker(d.before, d.id, d.edge, snapped(value)), d.before);
    else {
      const a = snapped(Math.min(d.origin, value)),
        b = snapped(Math.max(d.origin, value));
      if (b - a > 0.05) {
        setLoop({ start: a, end: b });
        setLooping(true);
        seek(a);
      }
    }
  }
  const shown = drag?.id
    ? moveMarker(drag.before, drag.id, drag.edge, snapped(drag.value))
    : draft;
  function loopBar() {
    const pos = musicalPosition(position, data.segments);
    if (pos === null) {
      setError("Choose a mapped beat to loop a bar.");
      return;
    }
    const a = recordingTime(Math.floor(pos + 1e-8), data.segments),
      b = recordingTime(Math.floor(pos + 1e-8) + 1, data.segments);
    if (a === null || b === null) {
      setError(
        "This bar is not fully mapped. Drag a listening range on the waveform.",
      );
      return;
    }
    setLoop({ start: a, end: b });
    setLooping(true);
    seek(a);
  }
  function add(symbol = "C") {
    const id = `new-${crypto.randomUUID()}`;
    commit(addChord(draft, id, symbol, snapped(position), data));
    setSelected(id);
  }
  function nudge(direction: number, edge: "start" | "end" = "start") {
    const t = edge === "end" ? activeChord?.end : active?.start;
    if (t == null) return;
    const pos = musicalPosition(t, data.segments),
      step = 1 / data.pulses / (snap === "half" ? 2 : 1);
    const value =
      snap === "free"
        ? t + direction * 0.02
        : pos === null
          ? null
          : recordingTime(pos + direction * step, data.segments);
    if (value !== null) commit(moveMarker(draft, selected, edge, value));
  }
  async function apply() {
    setBusy(true);
    setError("");
    audio.current?.pause();
    try {
      const saved = await api<SongLibrary>("songs", {
        action: "timing-repair-timeline-apply",
        id: jobId,
        section_id: data.section_id,
        revision,
        ...(acceptedChords ? { chords: draft.chords } : {}),
        ...(acceptedLyrics ? { lyrics: draft.lyrics } : {}),
      });
      // Keep any unaccepted lane available after the saved revision changes.
      if (
        (acceptedChords && !acceptedLyrics) ||
        (!acceptedChords && acceptedLyrics)
      ) {
        try {
          localStorage.setItem(
            `xr18-timeline-v1:${jobId}:${data.section_id}:${saved.revision}`,
            JSON.stringify(draft),
          );
        } catch {
          /* No durable browser storage. */
        }
      }
      try {
        localStorage.removeItem(cacheKey);
      } catch {
        /* No durable browser storage. */
      }
      onSaved(saved);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  const visibleTicks = useMemo(
    () =>
      [...new Set(data.segments.flatMap((s) => [s.from, s.to]))].flatMap(
        (pos) => {
          const t = recordingTime(pos, data.segments);
          return t !== null && t >= start && t <= end ? [{ pos, t }] : [];
        },
      ),
    [data.segments, start, end],
  );
  // Keep the overview legible on narrow screens. Grid lines and snapping
  // retain every beat; labels appear only when there is room for them.
  const tickLabels = new Map<number, string>();
  const occupied: { left: number; right: number }[] = [];
  for (const barsOnly of [true, false]) {
    for (const { pos, t } of visibleTicks) {
      const bar = Math.abs(pos - Math.round(pos)) < 1e-6;
      if (bar !== barsOnly || (!bar && zoom < 2)) continue;
      const label = bar
        ? pos < 0 ? "Pickup" : `Bar ${Math.round(pos) + 1}`
        : `${Number((1 + (pos - Math.floor(pos)) * data.pulses).toFixed(1))}`;
      const left = x(t) + 3, right = left + label.length * 8;
      if (right > width || occupied.some((r) => left < r.right + 8 && right + 8 > r.left)) continue;
      tickLabels.set(pos, label);
      occupied.push({ left, right });
    }
  }
  function labelWidth(rows: { start: number | null }[], index: number) {
    const origin = rows[index].start!;
    const next = Math.min(end, ...rows.flatMap((row, i) =>
      i % 2 === index % 2 && row.start !== null && row.start > origin ? [row.start] : []));
    return Math.max(0, x(next) - x(origin) - 10);
  }
  const loopShown =
    drag && !drag.id
      ? {
          start: Math.min(drag.origin, drag.value),
          end: Math.max(drag.origin, drag.value),
        }
      : loop;
  const wave = useMemo(
    () =>
      data.peaks
        .map((p, i) => {
          const t = data.start_seconds + (i / data.peaks.length) * duration;
          return t >= start && t <= end
            ? `M${(((t - start) / span) * width).toFixed(2)},${(92 - p * 28).toFixed(2)}v${(p * 56).toFixed(2)}`
            : "";
        })
        .join(" "),
    [data, duration, start, end, span, width],
  );
  return (
    <>
      <p className="hint">
        {data.meter} · {data.bpm} BPM · {data.pulses} click beats per bar. Grid
        follows the saved reference alignment. Dashed markers show the starting
        positions. Listen and confirm uncertain chords before accepting.
      </p>
      <div className="tw-tools">
        <button disabled={locked} onClick={play}>
          {playing ? "Pause" : "Play"}
        </button>
        <button disabled={locked} onClick={loopBar}>
          Loop this bar
        </button>
        <label>
          <input
            type="checkbox"
            checked={looping}
            disabled={!loop || locked}
            onChange={(e) => setLooping(e.target.checked)}
          />
          Loop range
        </label>
        <label>
          Speed
          <select
            aria-label="Listening speed"
            value={speed}
            onChange={(e) => {
              const v = +e.target.value;
              setSpeed(v);
              if (audio.current) audio.current.playbackRate = v;
            }}
          >
            {[0.5, 0.75, 1].map((v) => (
              <option key={v} value={v}>
                {v}×
              </option>
            ))}
          </select>
        </label>
        <label>
          Snap to
          <select value={snap} onChange={(e) => setSnap(e.target.value)}>
            <option value="beat">Beat</option>
            <option value="half">Half beat</option>
            <option value="free">Free</option>
          </select>
        </label>
        <label>
          Zoom
          <select value={zoom} onChange={(e) => setZoom(+e.target.value)}>
            {[1, 2, 4, 8, 16].map((v) => (
              <option key={v} value={v}>
                {v === 1 ? "Whole passage" : `${v}×`}
              </option>
            ))}
          </select>
        </label>
        <button disabled={locked || !past.length} onClick={undo}>
          Undo edit
        </button>
        <button disabled={locked || !future.length} onClick={redo}>
          Redo edit
        </button>
      </div>
      <audio
        ref={audio}
        src={data.audio}
        preload="auto"
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={() => {
          if (looping && loop) {
            seek(loop.start);
            void audio.current
              ?.play()
              .catch(() => setError("Press Play to continue the loop."));
          } else setPlaying(false);
        }}
        onError={() =>
          setError(
            "The recording excerpt could not load. Close and reopen the timeline to retry.",
          )
        }
      />
      <div className="tw-clock" aria-live="off">
        {musicalLabel(position, data)}{" "}
        <span>
          {position.toFixed(2)}s in recording
          {loop
            ? ` · Loop ${musicalLabel(loop.start, data)} → ${musicalLabel(loop.end, data)}`
            : ""}
        </span>
      </div>
      {zoom > 1 && (
        <label className="tw-pan">
          Scroll passage
          <input
            type="range"
            min={0}
            max={duration - span}
            step={0.01}
            value={Math.min(offset, duration - span)}
            onChange={(e) => setOffset(+e.target.value)}
          />
          <button
            onClick={() =>
              setOffset(Math.max(0, position - data.start_seconds - span / 2))
            }
          >
            Show playhead
          </button>
        </label>
      )}
      <p className="hint">
        Click the waveform to seek. Drag across it to loop a passage. Drag a
        marker to move it, or a chord’s right edge to change its ending. Select
        a marker below for keyboard controls.
      </p>
      <svg
        ref={waveform}
        className="tw-wave"
        viewBox={`0 0 ${width} 284`}
        preserveAspectRatio="none"
        aria-label="Recording waveform with chord and lyric markers"
        role="img"
        onPointerDown={down}
        onPointerMove={move}
        onPointerUp={up}
        onPointerCancel={() => {
          dragRef.current = null;
          setDrag(null);
        }}
      >
        <rect width={width} height="284" className="tw-unmapped" />
        {data.segments.map((s, i) => (
          <rect
            key={i}
            x={x(s.start)}
            width={Math.max(0, x(s.end) - x(s.start))}
            height="284"
            className="tw-mapped"
          />
        ))}
        {loopShown && (
          <rect
            x={x(loopShown.start)}
            width={Math.max(0, x(loopShown.end) - x(loopShown.start))}
            height="284"
            className="tw-loop"
          />
        )}
        {visibleTicks.map(({ pos, t }) => (
          <g key={pos}>
            <line
              x1={x(t)}
              x2={x(t)}
              y1="24"
              y2="284"
              className={
                Math.abs(pos - Math.round(pos)) < 1e-6 ? "tw-bar" : "tw-beat"
              }
            />
            {tickLabels.has(pos) && <text className="tw-tick-label" x={x(t) + 3} y="18">{tickLabels.get(pos)}</text>}
          </g>
        ))}
        <path d={wave} className="tw-peaks" />
        <text x="8" y="53" className="tw-lane-name">
          RECORDING
        </text>
        <text x="8" y="144" className="tw-lane-name">
          CHORDS
        </text>
        <text x="8" y="222" className="tw-lane-name">
          LYRICS
        </text>
        {[...data.chords, ...data.lyrics].map(
          (c) =>
            c.start !== null && (
              <line
                key={`original-${c.id}`}
                x1={x(c.start)}
                x2={x(c.start)}
                y1={"chord" in c ? 150 : 228}
                y2={"chord" in c ? 198 : 276}
                className="tw-original"
              />
            ),
        )}
        {shown.chords.map(
          (c, i) =>
            c.start !== null && (
              <g
                key={c.id}
                data-marker={c.id}
                className={`tw-marker tw-chord ${selected === c.id ? "is-selected" : ""}`}
              >
                <rect
                  x={x(c.start)}
                  y="150"
                  width={Math.max(3, x(c.end ?? c.start) - x(c.start))}
                  height="48"
                  className="tw-chord-fill"
                />
                <rect
                  x={x(c.start) - 10}
                  y="150"
                  width="24"
                  height="48"
                  className="tw-hit"
                />
                <line x1={x(c.start)} x2={x(c.start)} y1="150" y2="198" />
                <svg x={x(c.start) + 5} y={i % 2 ? 176 : 155}
                  width={labelWidth(shown.chords, i)} height="20" className="tw-marker-label">
                  <text x="0" y="14">{c.chord}</text>
                </svg>
                <title>
                  {c.chord} · {musicalLabel(c.start, data)} · {c.note}
                </title>
                {c.end !== null && (
                  <g data-marker={c.id} data-edge="end">
                    <rect
                      x={x(c.end) - 9}
                      y="174"
                      width="18"
                      height="24"
                      className="tw-hit"
                    />
                    <path d={`M${x(c.end) - 4} 187h8m-4 -9v18`} />
                  </g>
                )}
              </g>
            ),
        )}
        {shown.lyrics.map(
          (l, i) =>
            l.start !== null && (
              <g
                key={l.id}
                data-marker={l.id}
                className={`tw-marker tw-lyric ${selected === l.id ? "is-selected" : ""}`}
              >
                <rect
                  x={x(l.start) - 10}
                  y="228"
                  width="24"
                  height="48"
                  className="tw-hit"
                />
                <line x1={x(l.start)} x2={x(l.start)} y1="228" y2="276" />
                <svg x={x(l.start) + 5} y={i % 2 ? 256 : 230}
                  width={labelWidth(shown.lyrics, i)} height="20" className="tw-marker-label">
                  <text x="0" y="14">{l.index + 1}. {l.text.slice(0, 30)}</text>
                </svg>
                <title>
                  {l.text} · {musicalLabel(l.start, data)}
                </title>
              </g>
            ),
        )}
        <line
          x1={x(position)}
          x2={x(position)}
          y1="24"
          y2="284"
          className="tw-playhead"
        />
      </svg>
      <div className="tw-editor">
        <label>
          Selected marker
          <select
            value={selected}
            onChange={(e) => setSelected(e.target.value)}
          >
            <option value="">Choose a marker</option>
            <optgroup label="Chords">
              {draft.chords.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.chord} · {musicalLabel(c.start, data)}
                </option>
              ))}
            </optgroup>
            <optgroup label="Lyrics">
              {draft.lyrics.map((l) => (
                <option key={l.id} value={l.id}>
                  {l.index + 1}. {l.text || "(blank line)"} ·{" "}
                  {musicalLabel(l.start, data)}
                </option>
              ))}
            </optgroup>
          </select>
        </label>
        {active && (
          <>
            <p>
              {active.note} · {musicalLabel(active.start, data)}
              {activeChord ? ` → ${musicalLabel(activeChord.end, data)}` : ""}
            </p>
            {activeChord && (
              <label>
                Chord symbol
                <input
                  value={activeChord.chord}
                  maxLength={32}
                  disabled={locked}
                  onChange={(e) =>
                    commit({
                      ...draft,
                      chords: draft.chords.map((c) =>
                        c.id === selected ? { ...c, chord: e.target.value } : c,
                      ),
                    })
                  }
                />
              </label>
            )}
            {activeLyric && <p className="tw-lyric-text">{activeLyric.text}</p>}
            <div className="tw-tools">
              <button
                disabled={locked || active.start === null}
                onClick={() => {
                  seek(Math.max(data.start_seconds, active.start! - 0.8));
                  setLooping(false);
                  void audio.current
                    ?.play()
                    .catch(() => setError("Press Play to hear this passage."));
                }}
              >
                Listen here
              </button>
              <button
                disabled={locked}
                onClick={() =>
                  commit(
                    moveMarker(draft, selected, "start", snapped(position)),
                  )
                }
              >
                Place at playhead
              </button>
              <button
                disabled={locked || active.start === null}
                onClick={() => nudge(-1)}
              >
                Earlier
              </button>
              <button
                disabled={locked || active.start === null}
                onClick={() => nudge(1)}
              >
                Later
              </button>
              {activeChord && (
                <>
                  <button
                    disabled={locked}
                    onClick={() =>
                      commit(
                        moveMarker(draft, selected, "end", snapped(position)),
                      )
                    }
                  >
                    End at playhead
                  </button>
                  <button
                    disabled={locked}
                    onClick={() => commit(removeChord(draft, selected))}
                  >
                    Remove chord
                  </button>
                </>
              )}
              {activeLyric && (
                <button
                  disabled={locked || active.start === null}
                  onClick={() =>
                    commit({
                      ...draft,
                      lyrics: draft.lyrics.map((l) =>
                        l.id === selected ? { ...l, start: null } : l,
                      ),
                    })
                  }
                >
                  Unplace lyric
                </button>
              )}
            </div>
          </>
        )}
        <button disabled={locked} onClick={() => add()}>
          Add chord at playhead
        </button>
      </div>
      {data.suggestions.length > 0 && (
        <details>
          <summary>
            Suggestions without mapped timing ({data.suggestions.length})
          </summary>
          {data.suggestions.map((s, i) => (
            <p key={i}>
              {s.chord} · {s.reason}{" "}
              <button disabled={locked} onClick={() => add(s.chord)}>
                Add {s.chord} at playhead
              </button>
            </p>
          ))}
        </details>
      )}
      <p className="hint">
        Unplaced lyrics: {draft.lyrics.filter((l) => l.start === null).length}.
        Unplaced chords:{" "}
        {draft.chords.filter((c) => c.start === null || c.end === null).length}.
        Untouched unresolved chords keep their saved timing until placed or
        removed. Red background marks unsupported reference timing. Changes stay
        in this browser until applied. Undo edit restores a draft step;
        saved-song Undo restores an applied review.
      </p>
      <div className="tw-accept">
        <label>
          <input
            type="checkbox"
            disabled={locked}
            checked={acceptedChords}
            onChange={(e) => setAcceptedChords(e.target.checked)}
          />
          Accept chord lane — replace this section’s chord chart with the
          markers above ({draft.chords.length} chords).
        </label>
        <label>
          <input
            type="checkbox"
            disabled={locked}
            checked={acceptedLyrics}
            onChange={(e) => setAcceptedLyrics(e.target.checked)}
          />
          Accept lyric timing — apply these {draft.lyrics.length} line onsets;
          unplaced lines remain unresolved.
        </label>
        <button
          disabled={locked || (!acceptedChords && !acceptedLyrics)}
          onClick={apply}
        >
          {busy ? "Applying review…" : "Apply accepted lanes"}
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
    </>
  );
}
