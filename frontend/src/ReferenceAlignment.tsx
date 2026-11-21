import { useEffect, useEffectEvent, useId, useMemo, useRef, useState } from "react";
import type { PointerEvent } from "react";
import { api } from "./api";
import type { Song } from "./song-types";
import type { ReferenceInfo } from "./useReferencePlayback";

type Peaks = { duration: number; step: number; peaks: number[] };
type Drag = { pointer: number; x: number; width: number; span: number; offset: number };
const zoomLevels = [1, 2, 4, 8, 16, 32, 64, 128];
const clamp = (n: number, min: number, max: number) => Math.max(min, Math.min(max, n));
const height = 144;

// Draw at most one peak per pixel when zoomed out. Keep an extra screen
// at each end so dragging only translates the path, without resampling it.
function waveformPath({ peaks, step, duration }: Peaks, start: number, span: number, width: number, offset: number) {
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
    const amplitude = Math.max(0.5, peak * 48);
    segments.push(`M${x.toFixed(2)} ${(88 - amplitude).toFixed(2)}v${(amplitude * 2).toFixed(2)}`);
  }
  return segments.join("");
}

export function ReferenceAlignment({ song, info, alignment, position, disabled, onAlign, onSave, onRevert, onEstimate }: {
  song: Song;
  info: ReferenceInfo;
  alignment: NonNullable<ReferenceInfo["alignment"]>;
  position: ReferenceInfo["position"];
  disabled: boolean;
  onAlign: (value: { offset_seconds?: number; bpm?: number }) => Promise<void>;
  onSave: () => void;
  onRevert: () => void;
  onEstimate?: (seconds?: number) => void;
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
  const [zoom, setZoom] = useState(1);
  const [left, setLeft] = useState(0);
  const [width, setWidth] = useState(900);
  const [preview, setPreview] = useState<number>();
  const [offsetInput, setOffsetInput] = useState<string>();
  const [bpmInput, setBpmInput] = useState<string>();
  const [dragging, setDragging] = useState(false);
  const [boundary, setBoundary] = useState("");
  const [picking, setPicking] = useState(false);
  const edited = info.review?.edited_grid;
  const chooseBoundary = edited?.state === "pending" && edited.boundary_seconds === null;
  const drag = useRef<Drag | null>(null);
  const surface = useRef<SVGSVGElement>(null);
  const hint = useId();
  const canEdit = !!position && !position.count_in && !position.pending && !disabled;
  useEffect(() => {
    const element = surface.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(1, entry.contentRect.width)));
    observer.observe(element);
    return () => observer.disconnect();
  }, [peaks]);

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
  const end = Math.max(peaks?.duration || 1, grid.at(-1)?.seconds || 0);
  const margin = Math.max(0.5, Math.min(2, end / 50));
  const min = -margin;
  const max = end + margin;
  const span = Math.min(max - min, Math.max(1, (max - min) / zoom));
  const start = zoom === 1 ? min : clamp(left, min, max - span);
  const scale = width / span;
  const playhead = position && !position.count_in ? position.seconds - offset : null;
  const path = useMemo(() => peaks ? waveformPath(peaks, start, span, width, offset) : "",
    [peaks, start, span, width, offset]);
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

  function adjustZoom(next: number) {
    const focus = zoom === 1 ? playhead ?? grid[0]?.seconds ?? 0 : start + span / 2;
    const nextSpan = Math.min(max - min, Math.max(1, (max - min) / next));
    setLeft(focus - nextSpan / 2);
    setZoom(next);
  }
  function pointerDown(event: PointerEvent<SVGSVGElement>) {
    if (picking && onEstimate && peaks && event.isPrimary && event.button === 0) {
      const rect = event.currentTarget.getBoundingClientRect();
      const at = clamp(start + offset + (event.clientX - rect.left) * span / rect.width, 0, peaks.duration);
      setBoundary(at.toFixed(3));
      setPicking(false);
      return;
    }
    if (!canEdit || drag.current || !event.isPrimary || event.button !== 0) return;
    event.preventDefault();
    drag.current = { pointer: event.pointerId, x: event.clientX,
      width: event.currentTarget.getBoundingClientRect().width, span, offset };
    event.currentTarget.setPointerCapture(event.pointerId);
    setDragging(true);
  }
  function atPointer(event: PointerEvent<SVGSVGElement>, origin: Drag) {
    // Moving the recording right makes the click earlier by the same amount.
    const fraction = clamp((event.clientX - origin.x) / origin.width, -1, 1);
    return clamp(origin.offset - fraction * origin.span, -120, 120);
  }
  function pointerMove(event: PointerEvent<SVGSVGElement>) {
    const origin = drag.current;
    if (canEdit && origin?.pointer === event.pointerId) setPreview(atPointer(event, origin));
  }
  function finishPointer(event: PointerEvent<SVGSVGElement>, apply: boolean) {
    const origin = drag.current;
    if (origin?.pointer !== event.pointerId) return;
    drag.current = null;
    setDragging(false);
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
  return (
    <fieldset className="reference-alignment-editor">
      <legend>Align clicks and cues to the recording</legend>
      {peaks ? (
        <div className="reference-wave-editor">
          <div className="reference-wave-toolbar">
            <label>Zoom{" "}
              <select aria-label="Alignment zoom" value={zoom} disabled={dragging}
                onChange={(event) => adjustZoom(Number(event.target.value))}>
                {zoomLevels.filter((level) => level === 1 || (max - min) / (level / 2) > 1).map((level) =>
                  <option key={level} value={level}>{level === 1 ? "Whole song" : `${level}×`}</option>)}
              </select>
            </label>
            <button disabled={dragging || zoom === 1 || playhead === null}
              onClick={() => setLeft((playhead ?? 0) - span / 2)}>Show playhead</button>
            <span>{span.toFixed(span < 10 ? 1 : 0)} s in view</span>
          </div>
          <p className="hint" id={hint}>
            {picking ? "Select the first downbeat of the affected section on the waveform."
              : !position ? "Start reference playback to adjust the alignment."
              : position.count_in ? "Wait for the count-in to finish before adjusting alignment."
              : "Drag the recording left or right under the bar lines. Zoom in for finer adjustments."}
          </p>
          <svg ref={surface} className="reference-wave" viewBox={`0 0 ${width} ${height}`}
            preserveAspectRatio="none" role="img" aria-label="Reference waveform with bar and beat grid"
            aria-describedby={hint} data-editable={canEdit} data-dragging={dragging}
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
                  {section && <text x={x + 4} y={15}>{section.length > 17 ? `${section.slice(0, 16)}…` : section}</text>}
                  {label && <text x={x + 4} y={33}>{label}</text>}
                </g>
              ))}
            </g>
            {playhead !== null && <line className="reference-wave-playhead"
              x1={(playhead + offset - gridOffset - start) * scale}
              x2={(playhead + offset - gridOffset - start) * scale} y1={37} y2={height} />}
          </svg>
          {zoom > 1 && <label className="reference-wave-pan">Scroll timeline
            <input aria-label="Scroll alignment timeline" type="range" min={min} max={max - span}
              step="any" value={start} disabled={dragging} onChange={(event) => setLeft(Number(event.target.value))} />
          </label>}
        </div>
      ) : waveError ? (
        <p role="alert">{waveError} <button onClick={() => setAttempt((n) => n + 1)}>Retry waveform</button></p>
      ) : <p role="status">{audio ? "Loading the recording waveform…" : "No retained recording waveform available."}</p>}
      {edited?.state === "pending" && (
        <div className="reference-wave-controls">
          {chooseBoundary && (
            <>
              <label>First downbeat of {sections.get(edited.section_id)?.name ?? "affected section"} (s)
                <input type="number" min="0" max={peaks?.duration} step="0.001" value={boundary}
                  disabled={!onEstimate} onChange={(event) => setBoundary(event.currentTarget.value)} />
              </label>
              <button type="button" aria-pressed={picking} disabled={!onEstimate || !peaks}
                onClick={() => setPicking(value => !value)}>Pick downbeat on waveform</button>
            </>
          )}
          <button type="button" disabled={!onEstimate || (chooseBoundary && !boundary.trim())}
            onClick={() => onEstimate?.(chooseBoundary ? Number(boundary) : undefined)}>
            {chooseBoundary ? "Estimate affected timing" : "Rebuild affected timing"}
          </button>
        </div>
      )}
      <div className="reference-wave-controls">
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
      </div>
    </fieldset>
  );
}
