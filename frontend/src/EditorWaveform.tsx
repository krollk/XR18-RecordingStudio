import { memo, useMemo, useRef, useState, type PointerEvent } from "react";
import type { Peaks, Take, Loop } from "./types";
import { formatTime } from "./timecode";
type Drag = {
  origin: number;
  value: number;
  index?: number;
  edge?: "seconds" | "end_seconds";
};
export const EditorWaveform = memo(function EditorWaveform({
  peaks,
  take,
  position,
  loop,
  disabled,
  onSeek,
  onRange,
  onMarker,
  rangeAction,
  showRange,
  sources,
  liveOnly,
}: {
  peaks: Peaks;
  take: Take;
  position: number;
  loop: Loop;
  disabled: boolean;
  onSeek: (n: number) => void;
  onRange: (a: number, b: number) => void;
  onMarker?: (i: number, edge: "seconds" | "end_seconds", n: number) => void;
  rangeAction?: "trim" | "cut";
  showRange: boolean;
  sources: Record<number, string>;
  liveOnly: { input: number; name: string }[];
}) {
  const duration = take.frames / take.sample_rate;
  const [zoom, setZoom] = useState(1),
    [offset, setOffset] = useState(0),
    [drag, setDrag] = useState<Drag | null>(null);
  const dragRef = useRef<Drag | null>(null);
  const span = duration / zoom,
    start = Math.min(offset, duration - span),
    scale = 1000 / duration;
  const paths = useMemo(
    () =>
      peaks.channels.map((c) => ({
        input: c.input,
        d: c.peaks
          .map(
            (p, i) =>
              `M${((i * 1000) / c.peaks.length).toFixed(2)},${(24 - p * 23).toFixed(2)}v${(p * 46).toFixed(2)}`,
          )
          .join(" "),
      })),
    [peaks],
  );
  const at = (e: PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    return Math.max(
      0,
      Math.min(duration, start + ((e.clientX - r.left) / r.width) * span),
    );
  };
  function down(e: PointerEvent<SVGSVGElement>) {
    if (disabled || e.button !== 0) return;
    e.preventDefault();
    const target = e.target as Element;
    const i = target.getAttribute("data-marker"),
      edge = target.getAttribute("data-edge") as Drag["edge"];
    const n = at(e);
    dragRef.current = {
      origin: n,
      value: n,
      ...(i !== null ? { index: Number(i), edge } : {}),
    };
    setDrag(dragRef.current);
    e.currentTarget.setPointerCapture(e.pointerId);
  }
  function move(e: PointerEvent<SVGSVGElement>) {
    if (!dragRef.current) return;
    dragRef.current = { ...dragRef.current, value: at(e) };
    setDrag(dragRef.current);
  }
  function up(e: PointerEvent<SVGSVGElement>) {
    const d = dragRef.current;
    dragRef.current = null;
    setDrag(null);
    if (!d || disabled) return;
    const value = at(e);
    if (d.index !== undefined && d.edge) {
      onMarker?.(d.index, d.edge, value);
    } else if (Math.abs(value - d.origin) > Math.max(0.05, span * 0.004)) {
      onRange(Math.min(value, d.origin), Math.max(value, d.origin));
    } else {
      onSeek(value);
    }
  }
  const a =
      drag && drag.index === undefined
        ? Math.min(drag.origin, drag.value)
        : loop.start,
    b =
      drag && drag.index === undefined
        ? Math.max(drag.origin, drag.value)
        : loop.end;
  return (
    <div className="editor-waveform">
      <div className="wave-tools">
        <label>
          Zoom
          <select value={zoom} onChange={(e) => setZoom(+e.target.value)}>
            {[1, 2, 4, 8, 16, 32].map((n) => (
              <option key={n} value={n}>
                {n === 1 ? "Whole take" : `${n}×`}
              </option>
            ))}
          </select>
        </label>
        <button
          disabled={!showRange}
          onClick={() => {
            const wanted = duration / Math.max(0.05, loop.end - loop.start);
            setZoom([32, 16, 8, 4, 2, 1].find((n) => n <= wanted) || 1);
            setOffset(loop.start);
          }}
        >
          Fit selection
        </button>
        <button onClick={() => setOffset(Math.max(0, position - span / 2))}>
          Show playhead
        </button>
        <span>
          {formatTime(start)} — {formatTime(start + span)}
        </span>
      </div>
      {zoom > 1 && (
        <label className="timeline-pan">
          Scroll timeline
          <input
            aria-label="Timeline offset"
            type="range"
            min="0"
            max={Math.max(0, duration - span)}
            step="0.01"
            value={start}
            onChange={(e) => setOffset(+e.target.value)}
          />
        </label>
      )}
      <p className="hint">
        {rangeAction
          ? `Drag across a waveform to select the audio to ${rangeAction === "trim" ? "keep" : "cut"}. Click to move the playhead.`
          : "Click to move all tracks. Drag across the waveform to select a range, or drag a section edge to resize it."}
      </p>
      <div className="wave-tracks">
        <div className="wave-row ruler-row">
          <span>
            {rangeAction === "trim"
              ? "KEEP RANGE"
              : rangeAction === "cut"
                ? "CUT RANGE"
                : "SECTIONS / LOOP"}
          </span>
          <svg
            viewBox={`${start * scale} 0 ${span * scale} 48`}
            preserveAspectRatio="none"
            onPointerDown={down}
            onPointerMove={move}
            onPointerUp={up}
            onPointerCancel={() => {
              dragRef.current = null;
              setDrag(null);
            }}
            aria-label={
              rangeAction ? "Select audio range" : "Drag section boundaries"
            }
            role="img"
          >
            {take.annotations.markers.map((m, i) => (
              <g key={i}>
                <rect
                  className="marker-region"
                  x={m.seconds * scale}
                  width={Math.max(
                    0.1,
                    ((m.end_seconds ?? m.seconds) - m.seconds) * scale,
                  )}
                  height="48"
                />
                <text
                  transform={`translate(${m.seconds * scale + 2 / zoom},20) scale(${1 / zoom},1)`}
                  fontSize={11}
                >
                  {m.name}
                </text>
                {onMarker &&
                  (["seconds", "end_seconds"] as const).map(
                    (edge) =>
                      m[edge] !== undefined && (
                        <g key={edge}>
                          <rect
                            data-marker={i}
                            data-edge={edge}
                            x={
                              (drag?.index === i && drag.edge === edge
                                ? drag.value
                                : m[edge]!) *
                                scale -
                              10 / zoom
                            }
                            y="0"
                            width={20 / zoom}
                            height="48"
                            fill="transparent"
                            pointerEvents="all"
                          />
                          <line
                            className="marker-handle"
                            pointerEvents="none"
                            data-marker={i}
                            data-edge={edge}
                            x1={
                              (drag?.index === i && drag.edge === edge
                                ? drag.value
                                : m[edge]!) * scale
                            }
                            x2={
                              (drag?.index === i && drag.edge === edge
                                ? drag.value
                                : m[edge]!) * scale
                            }
                            y1="0"
                            y2="48"
                          >
                            <title>
                              {m.name} {edge === "seconds" ? "start" : "end"}
                            </title>
                          </line>
                        </g>
                      ),
                  )}
              </g>
            ))}
          </svg>
        </div>
        {[
          ...paths,
          ...liveOnly.map((channel) => ({ input: channel.input, d: "" })),
        ].map((c) => (
          <div className="wave-row" key={c.input}>
            <span>
              <b>{c.input.toString().padStart(2, "0")}</b>
              {take.channels.find((x) => x.input === c.input)?.name ??
                liveOnly.find((x) => x.input === c.input)?.name}
              <small
                className={
                  (sources[c.input] ?? "Live input") === "Live input"
                    ? "soundcheck-track-live"
                    : undefined
                }
              >
                {sources[c.input] ?? "Live input"}
              </small>
            </span>
            <svg
              viewBox={`${start * scale} 0 ${span * scale} 48`}
              preserveAspectRatio="none"
              role="img"
              aria-label={`Waveform input ${c.input}`}
              onPointerDown={down}
              onPointerMove={move}
              onPointerUp={up}
              onPointerCancel={() => {
                dragRef.current = null;
                setDrag(null);
              }}
            >
              {(showRange || drag) && (
                <rect
                  className={
                    rangeAction === "cut"
                      ? "selected-loop cut-range"
                      : "selected-loop"
                  }
                  x={a * scale}
                  width={Math.max(0, (b - a) * scale)}
                  height="48"
                />
              )}
              {c.d ? (
                <path d={c.d} />
              ) : (
                <line
                  className="soundcheck-live-line"
                  x1="0"
                  x2="1000"
                  y1="24"
                  y2="24"
                />
              )}
              <line
                className="playhead"
                x1={position * scale}
                x2={position * scale}
                y1="0"
                y2="48"
              />
            </svg>
          </div>
        ))}
      </div>
    </div>
  );
});
