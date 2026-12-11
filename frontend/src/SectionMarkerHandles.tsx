import { useLayoutEffect, useRef, useState } from "react";
import type { PointerEvent } from "react";
import { WaveformZoom } from "./WaveformZoom";

export type Marker = { id: string; name: string; bar: number; movable: boolean };
export type MarkerControls = {
  markers: Marker[];
  selected: string;
  total: number;
  disabled: boolean;
  select: (id: string) => void;
  move: (id: string, bar: number) => void;
};

export function SectionMarkerHandles({
  controls,
  xAt,
  barAt,
  width,
}: {
  controls: MarkerControls;
  xAt: (bar: number) => number | undefined;
  barAt: (x: number) => number;
  width: number;
}) {
  const pointer = useRef<{ id: string; pointer: number; x: number; origin: number } | null>(null);
  const [drag, setDrag] = useState<{ id: string; bar: number }>();
  function pointerX(e: PointerEvent<SVGGElement>) {
    const matrix = e.currentTarget.ownerSVGElement?.getScreenCTM();
    return matrix ? new DOMPoint(e.clientX, e.clientY).matrixTransform(matrix.inverse()).x : null;
  }
  function at(e: PointerEvent<SVGGElement>) {
    const x = pointerX(e),
      start = pointer.current;
    return start && x !== null && Math.abs(x - start.x) > 1 ? barAt(start.origin + x - start.x) : null;
  }
  function finish(e: PointerEvent<SVGGElement>, apply: boolean) {
    if (pointer.current?.pointer !== e.pointerId) return;
    e.stopPropagation();
    const { id } = pointer.current;
    const bar = at(e);
    pointer.current = null;
    setDrag(undefined);
    if (apply && !controls.disabled && bar !== null) controls.move(id, bar);
  }
  const selectedMarker = controls.markers.find(m => m.id === controls.selected);
  const selectedX = selectedMarker ? xAt(drag?.bar ?? selectedMarker.bar) : undefined;
  let lastLabel = -Infinity;
  return (
    <g className="section-marker-handles">
      {controls.markers.map((marker, i) => {
        const bar = drag?.id === marker.id ? drag.bar : marker.bar;
        const x = xAt(bar);
        if (x === undefined || x < 0 || x > width) return null;
        const selected = marker.id === controls.selected;
        const label = selected || (x - lastLabel >= 90 && (selectedX === undefined || Math.abs(x - selectedX) >= 90));
        const previousX = i > 0 ? xAt(controls.markers[i - 1].bar) : undefined;
        const nextX = i + 1 < controls.markers.length ? xAt(controls.markers[i + 1].bar) : undefined;
        const leftHit = Math.min(22, x, previousX === undefined ? 22 : Math.max(0, (x - previousX) / 2));
        const rightHit = Math.min(22, width - x, nextX === undefined ? 22 : Math.max(0, (nextX - x) / 2));
        const nearEnd = x > width - 82;
        if (label) lastLabel = x;
        return (
          <g
            key={marker.id}
            transform={`translate(${x},0)`}
            data-selected={selected}
            role={i ? "slider" : undefined}
            tabIndex={i ? 0 : undefined}
            aria-label={`${marker.name} start`}
            aria-valuemin={i ? controls.markers[i - 1].bar + 1 : 1}
            aria-valuemax={(controls.markers[i + 1]?.bar ?? controls.total + 1) - 1}
            aria-valuenow={bar}
            aria-valuetext={`Bar ${bar}`}
            aria-disabled={!marker.movable || controls.disabled}
            onFocus={() => {
              if (i) controls.select(marker.id);
            }}
            onKeyDown={(e) => {
              if (!marker.movable || controls.disabled || !["ArrowLeft", "ArrowRight"].includes(e.key))
                return;
              e.preventDefault();
              e.stopPropagation();
              controls.move(marker.id, bar + (e.key === "ArrowLeft" ? -1 : 1));
            }}
            onPointerDown={(e) => {
              e.stopPropagation();
              if (!marker.movable || controls.disabled || !e.isPrimary || e.button !== 0) return;
              e.preventDefault();
              controls.select(marker.id);
              pointer.current = { id: marker.id, pointer: e.pointerId, origin: x, x: pointerX(e) ?? x };
              e.currentTarget.focus();
              e.currentTarget.setPointerCapture(e.pointerId);
              setDrag({ id: marker.id, bar });
            }}
            onPointerMove={(e) => {
              if (pointer.current?.pointer !== e.pointerId) return;
              e.stopPropagation();
              const value = at(e);
              if (value !== null) setDrag({ id: marker.id, bar: value });
            }}
            onPointerUp={(e) => finish(e, true)}
            onPointerCancel={(e) => finish(e, false)}
            onLostPointerCapture={(e) => finish(e, false)}
          >
            <title>
              {marker.name} · Bar {bar}
            </title>
            <rect x={-leftHit} y={0} width={leftHit + rightHit} height={44} rx={4} fill="transparent" />
            <path d="M0 2h12L8 8l4 5H2v24H0z" />
            {label && (
              <text x={nearEnd ? -5 : 15} y={14} textAnchor={nearEnd ? "end" : "start"}>
                {drag?.id === marker.id ? `${marker.name} · ${bar}` : marker.name}
              </text>
            )}
          </g>
        );
      })}
    </g>
  );
}

export function ChartRuler({ controls }: { controls: MarkerControls }) {
  const [zoom, setZoom] = useState(1);
  const [left, setLeft] = useState(1);
  const visible = Math.max(1, controls.total / zoom);
  const max = Math.max(1, controls.total + 1 - visible);
  const start = Math.min(left, max);
  const surface = useRef<SVGSVGElement>(null);
  const [width, setWidth] = useState(800);
  useLayoutEffect(() => {
    const element = surface.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(1, entry.contentRect.width)));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  const selected = controls.markers.find(m => m.id === controls.selected);
  const priorSelection = useRef<{ id?: string; bar?: number }>({});
  useLayoutEffect(() => {
    const changed = priorSelection.current.id !== selected?.id || priorSelection.current.bar !== selected?.bar;
    priorSelection.current = { id: selected?.id, bar: selected?.bar };
    if (changed && selected && zoom > 1 && (selected.bar < start || selected.bar >= start + visible))
      setLeft(Math.max(1, selected.bar - visible / 2));
  }, [selected?.id, selected?.bar, start, visible, zoom]);
  const xAt = (bar: number) => ((bar - start) / visible) * width;
  const step = Math.max(1, Math.ceil(visible / Math.max(2, Math.floor(width / 64))));
  const labels = Array.from(
    { length: Math.ceil(visible / step) + 1 },
    (_, i) => 1 + (Math.ceil((start - 1) / step) + i) * step,
  ).filter((bar) => bar <= controls.total);
  return (
    <div className="chart-ruler">
      <WaveformZoom
        zoom={zoom}
        onChange={(value) => {
          const focus = controls.markers.find((m) => m.id === controls.selected)?.bar ?? 1;
          setLeft(Math.max(1, focus - controls.total / value / 2));
          setZoom(value);
        }}
      />
      <svg
        ref={surface}
        viewBox={`0 0 ${width} 64`}
        role="group"
        aria-label="Song bar ruler"
        preserveAspectRatio="none"
      >
        {labels.map((bar) => (
          <g key={bar}>
            <line x1={xAt(bar)} x2={xAt(bar)} y1="32" y2="61" />
            <text x={xAt(bar) + 3} y="53">
              Bar {bar}
            </text>
          </g>
        ))}
        <SectionMarkerHandles
          controls={controls}
          xAt={xAt}
          barAt={(x) => Math.max(1, Math.min(controls.total, Math.round(start + (x * visible) / width)))}
          width={width}
        />
      </svg>
      {max > 1 && (
        <label>
          Scroll timeline
          <input
            type="range"
            min={1}
            max={max}
            value={start}
            step="any"
            onChange={(e) => setLeft(e.target.valueAsNumber)}
          />
        </label>
      )}
    </div>
  );
}
