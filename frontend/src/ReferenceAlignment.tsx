import { useEffect, useEffectEvent, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { PointerEvent } from "react";
import { ApiError, api } from "./api";
import { ranges, type Song, type SongLibrary } from "./song-types";
import type { ReferenceInfo } from "./useReferencePlayback";
import { SectionMarkerHandles, type MarkerControls } from "./SectionMarkerHandles";
import { WaveformZoom } from "./WaveformZoom";
import { MAX_WAVEFORM_ZOOM, waveformStart } from "./waveform-view";

type Peaks = { duration: number; step: number; peaks: number[] };
type Drag = { pointer: number; x: number; width: number; span: number; origin: number; pan: boolean };
type DownbeatPick = { sectionId: string; previewStart: number | null };
type RecoveryOptions = {
  sectionId?: string;
  open?: boolean;
  revision: string;
  disabled: boolean;
  onApplied: (library: SongLibrary, sectionId: string) => void;
};
type RecoveryPreview = {
  gap_repair?: GapRepair | null;
  basis: string;
  status_revision: string;
  can_apply: boolean;
  preserved_section_ids: string[];
  spans: {
    section_ids: string[];
    state: "pending" | "provisional" | "reused";
    before_beats: number;
    after_beats: number;
    start_seconds: number | null;
    end_seconds: number | null;
    start_basis?: "saved" | "previous-beat" | "manual" | "audio-model" | null;
    section_downbeats?: Record<string, number>;
    unassigned_bars?: number;
    fit_to_recording_end?: boolean;
    does_not_fit?: boolean;
  }[];
};
type GapRepair = {
  previous: string; following: string; from_bars: number; to_bars: number;
  downbeats: number[]; end_seconds: number; following_bar: number;
  following_from_bars: number; following_to_bars: number; following_seconds: number; split: number;
};
const clamp = (n: number, min: number, max: number) => Math.max(min, Math.min(max, n));
const baseWaveHeight = 144;

// Draw at most one peak per pixel when zoomed out. Keep an extra screen
// at each end so dragging only translates the path, without resampling it.
function waveformPath({ peaks, step, duration }: Peaks, start: number, span: number, width: number, height: number, offset: number) {
  const scale = width / span;
  const count = Math.max(1, Math.floor(1 / (step * scale)));
  const first = Math.max(0, Math.floor((start - span + offset) / (step * count)) * count);
  const last = Math.min(peaks.length, Math.ceil((start + 2 * span + offset) / step));
  const segments: string[] = [];
  for (let i = first; i < last; i += count) {
    let peak = 0;
    for (let j = i; j < Math.min(i + count, peaks.length); j++) peak = Math.max(peak, peaks[j]);
    const center = (i * step + Math.min(duration, (i + count) * step)) / 2;
    const x = (center - offset - start) * scale;
    const amplitude = Math.max(0.5, peak * (height - 48) / 2);
    const midline = (height + 32) / 2;
    segments.push(`M${x.toFixed(2)} ${(midline - amplitude).toFixed(2)}v${(amplitude * 2).toFixed(2)}`);
  }
  return segments.join("");
}

export function ReferenceAlignment({ song, info, alignment, position, zoom, onZoomChange, disabled, onAlign, onSave, onRevert, recovery, markerControls }: {
  song: Song;
  info: ReferenceInfo;
  alignment: NonNullable<ReferenceInfo["alignment"]>;
  position: ReferenceInfo["position"];
  zoom: number;
  onZoomChange: (zoom: number) => void;
  disabled: boolean;
  onAlign: (value: { offset_seconds?: number; bpm?: number }) => Promise<void>;
  onSave: () => void;
  onRevert: () => void;
  recovery?: RecoveryOptions;
  markerControls?: MarkerControls;
}) {
  const { offset_seconds: offset, bpm } = alignment;
  const audio = info.audio_sha256;
  const [attempt, setAttempt] = useState(0);
  const [loaded, setLoaded] = useState<{ peaks: Peaks } | { error: string }>();
  const getWaveform = useEffectEvent(() => api<Peaks>("songs", { action: "reference-waveform", song }));
  useEffect(() => {
    if (!audio) return;
    let active = true;
    setLoaded(undefined);
    getWaveform().then(
      (peaks) => { if (active) setLoaded({ peaks }); },
      (error: unknown) => { if (active) setLoaded({ error: String(error) }); },
    );
    return () => { active = false; };
  }, [audio, attempt]);
  const peaks = loaded && "peaks" in loaded ? loaded.peaks : null;
  const waveError = loaded && "error" in loaded ? loaded.error : "";
  const [left, setLeft] = useState(0);
  const [{ width, height }, setSize] = useState({ width: 900, height: baseWaveHeight });
  const [preview, setPreview] = useState<number>();
  const [offsetInput, setOffsetInput] = useState<string>();
  const [bpmInput, setBpmInput] = useState<string>();
  const [dragging, setDragging] = useState(false);
  const [downbeats, setDownbeats] = useState<Record<string, string>>({});
  const [downbeatPick, setPicking] = useState<DownbeatPick>();
  const sectionMode = !!markerControls;
  const picking = sectionMode ? undefined : downbeatPick;
  const [pickedSection, setPickedSection] = useState<string>();
  const [recoveryOpen, setRecoveryOpen] = useState(!!recovery?.open);
  const [gapGuide, setGapGuide] = useState<{ revision: string; gap: GapRepair }>();
  const edited = info.review?.edited_grid;
  const drag = useRef<Drag | null>(null);
  const surface = useRef<SVGSVGElement>(null);
  const waveEditor = useRef<HTMLDivElement>(null);
  const hint = useId();
  const canEdit = !sectionMode && !!info.alignment && !position?.count_in && !position?.pending && !disabled;
  useEffect(() => {
    const element = surface.current;
    if (!element) return;
    const observer = new ResizeObserver(([{ contentRect }]) => setSize({
      width: Math.max(1, contentRect.width), height: Math.max(1, contentRect.height),
    }));
    observer.observe(element);
    return () => observer.disconnect();
  }, [peaks]);
  useEffect(() => {
    if (picking) waveEditor.current?.scrollIntoView({ block: "center", inline: "nearest" });
  }, [picking]);

  const sections = useMemo(() => {
    let bars = 0;
    return new Map((song.arrangement?.sections || []).map((section) => {
      const entry = [section.id, { name: section.name, bars }] as const;
      bars += section.bars || 0;
      return entry;
    }));
  }, [song.arrangement]);
  const grid = useMemo(() => info.anchors.map((anchor) => ({
    ...anchor, seconds: anchor.seconds - offset,
  })), [info.anchors, offset]);
  const barPoints = useMemo(() => grid.filter(a => a.beat === 1).map(a => ({
    bar: (sections.get(a.section_id)?.bars ?? 0) + a.bar, seconds: a.seconds,
  })), [grid, sections]);
  const audioStart = -offset;
  const audioEnd = (peaks?.duration || 1) - offset;
  const end = Math.max(peaks?.duration || 1, grid.at(-1)?.seconds || 0);
  const margin = Math.max(0.5, Math.min(2, end / 50));
  const min = -margin;
  const max = end + margin;
  const span = (max - min) / zoom;
  const playhead = position && !position.count_in ? position.seconds - offset : null;
  const follow = zoom > 1 && !position?.paused && !position?.pending && !dragging && !picking &&
    preview === undefined && playhead !== null;
  const followedStart = useRef<number | undefined>(undefined);
  const start = follow
    ? waveformStart(left, audioStart, Math.max(audioStart + span, audioEnd), span, playhead)
    : waveformStart(followedStart.current ?? left, min, max, span);
  useLayoutEffect(() => {
    if (follow) followedStart.current = start;
  }, [follow, start]);
  function pan(next: number) {
    followedStart.current = undefined;
    setLeft(next);
  }
  const scale = width / span;
  const path = useMemo(() => peaks ? waveformPath(peaks, start, span, width, height, offset) : "",
    [peaks, start, span, width, height, offset]);
  const markers = useMemo(() => {
    let lastBeat = -Infinity;
    let lastLabel = -Infinity;
    let lastSection = -Infinity;
    return grid.flatMap((anchor) => {
      const x = (anchor.seconds - start) * scale;
      if (x < 0 || x > width) return [];
      const bar = anchor.beat === 1;
      const newSection = bar && anchor.bar === 1;
      if (!bar && x - lastBeat < 11) return [];
      lastBeat = x;
      const label = bar && x - lastLabel >= 51 && x < width - 26;
      if (label) lastLabel = x;
      const section = sections.get(anchor.section_id);
      const sectionLabel = newSection && x - lastSection >= 118 && x < width - 48;
      if (sectionLabel) lastSection = x;
      return [{ id: `${anchor.section_id}:${anchor.bar}:${anchor.beat}`, x, bar,
        newSection, section: sectionLabel ? section?.name : undefined,
        label: label ? `Bar ${(section?.bars || 0) + anchor.bar}` : undefined }];
    });
  }, [grid, start, scale, width, sections]);

  const selectedBar = markerControls?.markers.find(m => m.id === markerControls.selected)?.bar;
  const selectedTime = selectedBar === undefined ? undefined : barPoints.find(p => p.bar === selectedBar)?.seconds;
  const lastSelection = useRef<{ bar?: number; id?: string }>({});
  useLayoutEffect(() => {
    const changed = lastSelection.current.bar !== selectedBar || lastSelection.current.id !== markerControls?.selected;
    if (selectedTime === undefined) return;
    lastSelection.current = { bar: selectedBar, id: markerControls?.selected };
    if (changed && zoom > 1 && playhead === null && (selectedTime < start || selectedTime >= start + span))
      pan(selectedTime - span / 2);
  }, [selectedBar, selectedTime, markerControls?.selected, zoom, playhead, start, span]);
  function adjustZoom(next: number, focus = playhead ?? selectedTime ?? (zoom === 1 ? grid[0]?.seconds ?? 0 : start + span / 2)) {
    const nextSpan = (max - min) / next;
    pan(focus - nextSpan / 2);
    onZoomChange(next);
  }
  function pickDownbeat(pick?: DownbeatPick) {
    setPicking(pick);
    if (!pick) return;
    const previous = pickedSection === pick.sectionId ? downbeats[pick.sectionId]?.trim() : "";
    const focus = previous ? Number(previous) : pick.previewStart;
    if (focus === null || !Number.isFinite(focus)) return;
    const closeZoom = Math.min(MAX_WAVEFORM_ZOOM, 2 ** Math.max(0, Math.ceil(Math.log2((max - min) / 12))));
    adjustZoom(Math.max(zoom, closeZoom), focus - offset);
  }
  function pointerDown(event: PointerEvent<SVGSVGElement>) {
    if (picking) {
      if (!recovery || recovery.disabled || !peaks || !event.isPrimary || event.button !== 0) return;
      event.preventDefault();
      const screen = event.currentTarget.getScreenCTM();
      if (!screen) return;
      const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(screen.inverse());
      const at = clamp(start + offset + point.x / scale, 0, peaks.duration);
      setDownbeats(current => ({ ...current, [picking.sectionId]: at.toFixed(3) }));
      setPickedSection(picking.sectionId);
      setPicking(undefined);
      return;
    }
    const canPan = sectionMode && zoom > 1 && !follow;
    if ((!canEdit && !canPan) || drag.current || !event.isPrimary || event.button !== 0) return;
    event.preventDefault();
    drag.current = { pointer: event.pointerId, x: event.clientX,
      width: event.currentTarget.getBoundingClientRect().width, span, origin: canPan ? start : offset, pan: canPan };
    event.currentTarget.setPointerCapture(event.pointerId);
    setDragging(true);
  }
  function atPointer(event: PointerEvent<SVGSVGElement>, origin: Drag) {
    // Moving the recording right makes the click earlier by the same amount.
    const fraction = clamp((event.clientX - origin.x) / origin.width, -1, 1);
    const next = origin.origin - fraction * origin.span;
    return origin.pan ? waveformStart(next, min, max, origin.span) : clamp(next, -120, 120);
  }
  function pointerMove(event: PointerEvent<SVGSVGElement>) {
    const origin = drag.current;
    if (origin?.pointer !== event.pointerId) return;
    if (origin.pan) pan(atPointer(event, origin));
    else if (canEdit) setPreview(atPointer(event, origin));
  }
  function finishPointer(event: PointerEvent<SVGSVGElement>, apply: boolean) {
    const origin = drag.current;
    if (origin?.pointer !== event.pointerId) return;
    drag.current = null;
    setDragging(false);
    if (origin.pan) {
      pan(apply ? atPointer(event, origin) : origin.origin);
      return;
    }
    const next = Math.round(atPointer(event, origin) * 1000) / 1000;
    if (!apply || !canEdit || Math.abs(event.clientX - origin.x) < 1 || next === offset) {
      setPreview(undefined);
      return;
    }
    setPreview(next);
    void onAlign({ offset_seconds: next }).finally(() => setPreview(undefined));
  }
  const gridOffset = preview ?? offset;
  const editing = canEdit && !dragging;
  const pickedValue = !sectionMode && pickedSection && downbeats[pickedSection]?.trim();
  const pickedTime = pickedValue ? Number(pickedValue) : null;
  const guideTime = picking
    ? picking.sectionId === pickedSection && pickedTime !== null ? pickedTime : picking.previewStart
    : pickedTime;
  const guideX = guideTime === null ? null : (guideTime - offset - start) * scale;
  return (
    <fieldset className="reference-alignment-editor">
      <legend className={sectionMode ? "sr-only" : undefined}>{sectionMode ? "Section timeline" : "Align clicks and cues to the recording"}</legend>
      {recovery?.sectionId && <p>{sectionLabel(song, recovery.sectionId)}</p>}
      {recovery && !recoveryOpen && (edited?.state === "pending" || info.timing !== "unverified" || !!info.section_gaps?.length) && (
        <button type="button" onClick={() => setRecoveryOpen(true)}>Recover section timing</button>
      )}
      {peaks ? (
        <div ref={waveEditor} className="reference-wave-editor">
          <div className="reference-wave-toolbar">
            {(!sectionMode || playhead !== null) && <button disabled={dragging || follow || zoom === 1 || playhead === null}
              onClick={() => pan((playhead ?? 0) - span / 2)}>Show playhead</button>}
            {picking && <button type="button" onClick={() => setPicking(undefined)}>Cancel picking</button>}
            <span>{span.toFixed(span < 10 ? 1 : 0)} s in view</span>
            <WaveformZoom zoom={zoom} disabled={dragging || preview !== undefined}
              onChange={next => adjustZoom(next, picking ? start + span / 2 : undefined)} />
          </div>
          <p className="hint" id={hint}>
            {picking ? `Click or tap the waveform at beat 1 of ${sectionLabel(song, picking.sectionId)}.`
              : position?.count_in ? "Wait for the count-in to finish before adjusting alignment."
              : sectionMode ? (zoom > 1 ? "Drag a flag to move its section. Drag the waveform to pan." : "Drag a flag to move its section. Zoom in for a closer view.")
              : "Drag the waveform to adjust the grid offset."}
          </p>
          <svg ref={surface} className="reference-wave" viewBox={`0 0 ${width} ${height}`}
            preserveAspectRatio="none" role="group" aria-label="Reference waveform with bar and beat grid"
            aria-describedby={hint} data-editable={canEdit || (sectionMode && zoom > 1 && !follow)} data-dragging={dragging} data-picking={!!picking}
            onPointerDown={pointerDown} onPointerMove={pointerMove}
            onPointerUp={(event) => finishPointer(event, true)}
            onPointerCancel={(event) => finishPointer(event, false)}
            onLostPointerCapture={(event) => finishPointer(event, false)}>
            <g className="reference-wave-audio" transform={`translate(${(offset - gridOffset) * scale} 0)`}>
              <path d={path} />
            </g>
            <g className="reference-wave-grid">
              {markers.map(({ id, x, bar, newSection, section, label }) => (
                <g key={id} className={newSection ? "reference-wave-section" : bar ? "reference-wave-bar" : "reference-wave-beat"}>
                  <line x1={x} x2={x} y1={bar ? 19 : 38} y2={height} />
                  {section && !markerControls && <text x={x + 4} y={15}>{section.length > 17 ? `${section.slice(0, 16)}…` : section}</text>}
                  {label && <text x={x + 4} y={33}>{label}</text>}
                </g>
              ))}
            </g>
            {markerControls && !picking && barPoints.length > 0 && <SectionMarkerHandles controls={markerControls}
              width={width} xAt={bar => {
                const point = barPoints.find(p => p.bar === bar);
                return point && (point.seconds - start) * scale;
              }} barAt={x => {
                const seconds = start + x / scale;
                return barPoints.reduce((best,p) => Math.abs(p.seconds-seconds) < Math.abs(best.seconds-seconds) ? p : best).bar;
              }}/>}
            {gapGuide && gapGuide.revision === recovery?.revision && gapGuide.gap.downbeats.map(t => {
              const x = (t - offset - start) * scale;
              return x >= 0 && x <= width && <line key={t} className="reference-wave-downbeat"
                data-preview="true" x1={x} x2={x} y1={19} y2={height} />;
            })}
            {guideX !== null && guideX >= 0 && guideX <= width && <line className="reference-wave-downbeat"
              data-preview={!!picking} x1={guideX} x2={guideX} y1={0} y2={height} />}
            {playhead !== null && <line className="reference-wave-playhead"
              x1={(playhead + offset - gridOffset - start) * scale}
              x2={(playhead + offset - gridOffset - start) * scale} y1={37} y2={height} />}
          </svg>
          {picking ? <p className="hint">
            Recording {clamp(start + offset, 0, peaks.duration).toFixed(1)}–{clamp(start + span + offset, 0, peaks.duration).toFixed(1)} s.
            {guideTime !== null && ` Guide at ${guideTime.toFixed(3)} s.`}
          </p> : pickedTime !== null && <p className="hint" role="status">
            Downbeat selected at {pickedTime.toFixed(3)} s. Preview recovery below.
          </p>}
          {zoom > 1 && <label className="reference-wave-pan">Scroll timeline
            <input aria-label="Scroll alignment timeline" type="range" min={min} max={max - span}
              step="any" value={start} disabled={dragging || follow} onChange={(event) => pan(Number(event.target.value))} />
          </label>}
        </div>
      ) : waveError ? (
        <p role="alert">{waveError} <button onClick={() => setAttempt((n) => n + 1)}>Retry waveform</button></p>
      ) : <p role="status">{audio ? "Loading the recording waveform…" : "No retained recording waveform available."}</p>}
      {recoveryOpen && recovery && (
        <SectionRecovery key={recovery.revision} song={song} info={info} options={recovery}
          waveformDuration={peaks?.duration} picking={picking?.sectionId} onPick={pickDownbeat}
          downbeats={downbeats} onDownbeats={setDownbeats} onGap={gap => {
            setGapGuide(gap ? { revision: recovery.revision, gap } : undefined);
            if (gap) {
              const duration = gap.end_seconds - gap.downbeats[0];
              adjustZoom(clamp(2 ** Math.floor(Math.log2((max - min) / (duration * 1.5))), 1, MAX_WAVEFORM_ZOOM),
                (gap.downbeats[0] + gap.end_seconds) / 2 - offset);
            }
          }} />
      )}
      {!sectionMode && <div className="reference-wave-controls">
        <label>Grid offset (s)
          <input aria-label="Alignment offset in seconds" type="number" step="0.001"
            min={-120} max={120} disabled={!editing}
            value={preview?.toFixed(3) ?? offsetInput ?? offset.toFixed(3)}
            onChange={(event) => setOffsetInput(event.currentTarget.value)}
            onKeyDown={(event) => { if (event.key === "Enter") event.currentTarget.blur(); }}
            onBlur={(event) => {
              const value = event.currentTarget.valueAsNumber;
              if (editing && Number.isFinite(value) && Math.abs(value) <= 120 && value !== Number(offset.toFixed(3))) {
                setPreview(value);
                void onAlign({ offset_seconds: value }).finally(() => setPreview(undefined));
              }
              setOffsetInput(undefined);
            }} />
        </label>
        <label>Grid BPM
          <input aria-label="Alignment BPM" type="number" step="0.1"
            min={(info.base_bpm || bpm) / 2} max={(info.base_bpm || bpm) * 2}
            value={bpmInput ?? bpm} disabled={!editing}
            onChange={(event) => setBpmInput(event.currentTarget.value)}
            onKeyDown={(event) => { if (event.key === "Enter") event.currentTarget.blur(); }}
            onBlur={(event) => {
              const input = event.currentTarget;
              const value = input.valueAsNumber;
              if (editing && Number.isFinite(value) && value >= Number(input.min) && value <= Number(input.max) && value !== bpm) {
                void onAlign({ bpm: value }).finally(() => setBpmInput(undefined));
              } else {
                setBpmInput(undefined);
              }
            }} />
        </label>
        <button className="primary" disabled={!editing || !info.alignment_dirty} onClick={onSave}>Save alignment</button>
        <button disabled={!editing} onClick={onRevert}>Revert</button>
        <span role="status">{preview !== undefined && !dragging ? "Applying alignment…"
          : info.alignment_dirty ? "Unsaved alignment" : info.alignment ? "Saved alignment"
            : edited?.calibration ? "Previous calibration" : "Alignment requires a beat map"}</span>
      </div>}
    </fieldset>
  );
}

function sectionLabel(song: Song, sectionId: string) {
  const entry = ranges(song).find(({ section }) => section.id === sectionId);
  if (!entry) return "Section";
  const name = entry.section.name || "Unnamed section";
  return entry.start == null || entry.end == null ? name : `${name} · bars ${entry.start}–${entry.end}`;
}

function SectionRecovery({ song, info, options, waveformDuration, picking, onPick,
  downbeats, onDownbeats, onGap }: {
  song: Song;
  info: ReferenceInfo;
  options: RecoveryOptions;
  waveformDuration?: number;
  picking?: string;
  onPick: (pick?: DownbeatPick) => void;
  downbeats: Record<string, string>;
  onDownbeats: (value: Record<string, string>) => void;
  onGap: (gap?: GapRepair) => void;
}) {
  const rows = song.arrangement?.sections ?? [];
  const edited = info.review?.edited_grid;
  const gaps = info.section_gaps ?? [];
  const [sectionId, setSectionId] = useState(options.sectionId ?? gaps[0]?.previous ?? edited?.section_id ?? rows[0]?.id);
  const [reviewed, setReviewed] = useState<{ result: RecoveryPreview; downbeats: Record<string, number> }>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const affected = [...gaps.flatMap(g => [g.previous, g.following]),
    ...(edited?.sections ? Object.keys(edited.sections).filter(id => !gaps.length || edited.sections?.[id] === "pending")
      : gaps.length ? [] : rows.map(row => row.id))];
  const gap = reviewed?.result.gap_repair;
  const sectionName = (id: string) => rows.find(row => row.id === id)?.name || "section";
  const barSeconds = gap ? (gap.end_seconds - gap.downbeats[0]) / gap.downbeats.length : 0;
  const listenStart = gap ? Math.max(0, gap.following_seconds - 20, gap.downbeats[0] - barSeconds) : 0;
  const listenEnd = gap ? gap.following_seconds + Math.min(8, 2 * barSeconds) : 0;
  const disabled = options.disabled || busy || !sectionId;
  const times = Object.fromEntries(Object.entries(downbeats)
    .filter(([, value]) => value.trim()).map(([sid, value]) => [sid, Number(value)]));
  const changed = !reviewed || JSON.stringify(times) !== JSON.stringify(reviewed.downbeats);

  async function recover(apply: boolean, split = gap?.split) {
    if (disabled || !sectionId) return;
    setError("");
    setBusy(true);
    onPick(undefined);
    const identity = { song_id: song.id, section_id: sectionId, revision: options.revision, downbeats: times,
      continuous_bars: true, gap_split: split };
    try {
      if (apply && reviewed && !changed) {
        const value = await api<SongLibrary>("songs", {
          ...identity, action: "reference-recovery-apply", basis: reviewed.result.basis,
          status_revision: reviewed.result.status_revision,
        });
        options.onApplied(value, sectionId);
      } else {
        const result = await api<RecoveryPreview>("songs", { ...identity, action: "reference-recovery-preview" });
        setReviewed({ result, downbeats: times });
        onGap(result.gap_repair ?? undefined);
      }
    } catch (failure) {
      if (!apply) {
        setReviewed(undefined);
        onGap();
      } else if (failure instanceof ApiError && failure.status === 409) {
        setReviewed(current => current && { ...current, result: { ...current.result, can_apply: false } });
      }
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <fieldset className="reference-wave-controls">
      <legend>Recover section timing</legend>
      <label>Section to recover
        <select value={sectionId} disabled={busy} onChange={(event) => {
          setSectionId(event.currentTarget.value);
          onGap();
          setReviewed(undefined);
          setError("");
          onDownbeats({});
          onPick(undefined);
        }}>
          {rows.filter(row => row.id === sectionId || affected.includes(row.id))
            .map(row => <option key={row.id} value={row.id}>{sectionLabel(song, row.id)}</option>)}
        </select>
      </label>
      {gap && <div className="reference-gap-review">
        <p>{gap.downbeats.length} measured {gap.downbeats.length === 1 ? "bar continues" : "bars continue"} the pulse
          from {gap.downbeats[0].toFixed(2)} to {gap.end_seconds.toFixed(2)} s
          ({barSeconds.toFixed(2)} s per bar on average).
          The dashed lines show the proposed downbeats.</p>
        <label>Downbeat for {sectionName(gap.following)}
          <select value={gap.split} disabled={disabled} onChange={e => void recover(false, Number(e.currentTarget.value))}>
            {[...gap.downbeats, gap.end_seconds].map((t, i) =>
              <option key={t} value={i}>{t.toFixed(2)} s{i === gap.downbeats.length ? " · saved downbeat" : ""}</option>)}
          </select>
        </label>
        <p role="status">{gap.to_bars !== gap.from_bars && `Extend ${sectionName(gap.previous)} from ${gap.from_bars} to ${gap.to_bars} bars. `}
          {gap.following_from_bars !== gap.following_to_bars &&
            `Extend ${sectionName(gap.following)} from ${gap.following_from_bars} to ${gap.following_to_bars} bars. `}
          {sectionName(gap.following)} starts at song bar {gap.following_bar}.</p>
        {info.audio_sha256 && <div>
          <p>Listen for {sectionName(gap.following)} at {(gap.following_seconds - listenStart).toFixed(2)} s into this clip.</p>
          <audio controls preload="none" aria-label="Listen across the proposed section boundary"
            src={`/api/reference-gap-audio/${encodeURIComponent(song.id)}/${encodeURIComponent(info.audio_sha256)}?start=${listenStart}&end=${listenEnd}`} />
        </div>}
      </div>}
      {reviewed?.result.spans.map((span) => {
        const first = span.section_ids[0];
        const downbeatControls = <div className="reference-wave-controls">
          <label>First downbeat of {sectionLabel(song, first)} (s)
            <input type="number" min="0" max={waveformDuration} step="0.001" value={downbeats[first] ?? ""}
              disabled={disabled} onChange={event => onDownbeats({ ...downbeats, [first]: event.currentTarget.value })} />
          </label>
          <button type="button" aria-pressed={picking === first} disabled={disabled || !waveformDuration}
            onClick={() => onPick(picking === first ? undefined : { sectionId: first, previewStart: span.start_seconds })}>
            Pick downbeat on waveform
          </button>
        </div>;
        const message = gap && !span.start_basis ? "Fill the missing bars using the measured beats."
          : span.start_basis === "audio-model" ? "Use beats measured by the audio model. Check the section starts by ear."
          : span.state === "reused" ? "Reuse saved beats." : span.state === "provisional"
          ? "Estimate beats. Check these by ear." : span.does_not_fit
            ? "Check the bar counts, tempo, meter and downbeat against the available recording time."
            : "Choose the first downbeat to continue.";
        return (
          <div key={first}>
            <p>{span.section_ids.map(id => sectionLabel(song, id)).join(" / ")}. {message}{" "}
              {span.state !== "pending" && `${span.before_beats} → ${span.after_beats} mapped beats. `}
              {span.start_seconds !== null && `${span.state === "pending" ? "Preview start" : "Start"} ${span.start_seconds.toFixed(2)} s. `}
              {span.start_basis === "previous-beat" && "Start estimated from the last saved beat. "}
              {span.end_seconds !== null && (span.fit_to_recording_end
                ? `Estimated end ${span.end_seconds.toFixed(2)} s. The remaining bars are fitted to the available recording time.`
                : `Next saved downbeat ${span.end_seconds.toFixed(2)} s.`)}
            </p>
            {span.section_downbeats && (
              <ul>
                {Object.entries(span.section_downbeats).map(([id, seconds]) => (
                  <li key={id}>{sectionLabel(song, id)} starts at {seconds.toFixed(2)} s.</li>
                ))}
              </ul>
            )}
            {!!span.unassigned_bars && (
              <p>{span.unassigned_bars} detected {span.unassigned_bars === 1 ? "bar falls" : "bars fall"} outside the saved
                section lengths. Reference audio continues through this gap.</p>
            )}
            {span.state === "pending" && downbeatControls}
            {span.state === "provisional" && !gap && <details>
              <summary>Adjust downbeat</summary>
              {downbeatControls}
            </details>}
          </div>
        );
      })}
      {!!reviewed?.result.preserved_section_ids.length && (
        <p>Keep saved recording positions for {reviewed.result.preserved_section_ids.map(id => sectionLabel(song, id)).join(", ")}.</p>
      )}
      {error && <p role="alert">{error}</p>}
      {busy && <p role="status">Working on reference timing…</p>}
      <div className="actions">
        <button type="button" disabled={disabled} onClick={() => void recover(false)}>Preview recovery</button>
        {reviewed?.result.can_apply && (
          <button type="button" className="primary" disabled={disabled || changed}
            onClick={() => void recover(true)}>{gap ? "Apply bar counts and timing" : "Apply recovery"}</button>
        )}
      </div>
    </fieldset>
  );
}
