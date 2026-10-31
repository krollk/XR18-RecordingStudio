import { useState, type FormEvent } from "react";
import { Flag, Pencil, Plus, Repeat2, X } from "lucide-react";
import { time } from "./api";
import { TimeField } from "./TimeField";
import type { Annotations, Loop, Marker } from "./types";

export function markerTime(seconds: number) {
  const milliseconds = Math.round(seconds * 1000);
  return `${time(milliseconds / 1000)}.${(milliseconds % 1000).toString().padStart(3, "0")}`;
}

type Draft = { index: number | null; name: string; start: string; end: string };

export function Markers({
  annotations,
  duration,
  position,
  disabled,
  onSave,
  onSeek,
  onLoop,
}: {
  annotations: Annotations;
  duration: number;
  position: number;
  disabled: boolean;
  onSave: (value: Annotations) => Promise<boolean>;
  onSeek: (seconds: number) => Promise<void>;
  onLoop: (loop: Loop) => Promise<void>;
}) {
  const [draft, setDraft] = useState<Draft | null>(null);
  const [error, setError] = useState("");
  function edit(index: number | null) {
    const marker = index === null ? null : annotations.markers[index];
    const start =
      marker?.seconds ?? Math.min(position, Math.max(0, duration - 0.001));
    setDraft({
      index,
      name: marker?.name ?? "",
      start: String(start),
      end: String(marker?.end_seconds ?? Math.min(start + 5, duration)),
    });
    setError("");
  }
  async function save(e: FormEvent) {
    e.preventDefault();
    if (!draft) return;
    const start = Number(draft.start),
      end = Number(draft.end);
    if (
      !draft.name.trim() ||
      !draft.start.trim() ||
      !draft.end.trim() ||
      !Number.isFinite(start) ||
      !Number.isFinite(end) ||
      start < 0 ||
      end <= start ||
      end > duration
    ) {
      setError(
        "Enter a name and an end point after the start, within this take.",
      );
      return;
    }
    const marker: Marker = {
      name: draft.name.trim(),
      seconds: start,
      end_seconds: end,
    };
    const markers =
      draft.index === null
        ? [...annotations.markers, marker]
        : annotations.markers.map((m, i) => (i === draft.index ? marker : m));
    if (await onSave({ ...annotations, markers })) {
      setDraft(null);
      setError("");
    }
  }
  return (
    <section className="marker-panel">
      <div className="section-heading">
        <h2>
          <Flag size={18} />
          Markers <span>{annotations.markers.length}</span>
        </h2>
        <button
          disabled={disabled || draft !== null}
          onClick={() => edit(null)}
        >
          <Plus size={16} />
          Add marker
        </button>
      </div>
      <p className="hint">
        Mark a section with start and end points. Click a waveform to position
        the playhead, then capture either boundary.
      </p>
      {draft && (
        <form className="marker-editor" onSubmit={save}>
          <label>
            Marker name
            <input
              required
              autoFocus
              maxLength={80}
              value={draft.name}
              onChange={(e) => setDraft({ ...draft, name: e.target.value })}
            />
          </label>
          <div className="marker-boundaries">
            <div>
              <TimeField
                label="Start"
                value={Number(draft.start)}
                max={duration}
                disabled={disabled}
                onChange={(n) => setDraft({ ...draft, start: String(n) })}
              />
              <button
                type="button"
                disabled={disabled}
                onClick={() => setDraft({ ...draft, start: String(position) })}
              >
                Set start at playhead
              </button>
            </div>
            <div>
              <TimeField
                label="End"
                value={Number(draft.end)}
                max={duration}
                disabled={disabled}
                onChange={(n) => setDraft({ ...draft, end: String(n) })}
              />
              <button
                type="button"
                disabled={disabled}
                onClick={() => setDraft({ ...draft, end: String(position) })}
              >
                Set end at playhead
              </button>
            </div>
          </div>
          {error && (
            <p className="error-text" role="alert">
              {error}
            </p>
          )}
          <div className="actions">
            <button className="primary" disabled={disabled}>
              {draft.index === null ? "Save marker" : "Save changes"}
            </button>
            <button
              type="button"
              onClick={() => {
                setDraft(null);
                setError("");
              }}
            >
              Cancel
            </button>
          </div>
        </form>
      )}
      <div className="marker-list">
        {annotations.markers.map((m, i) => (
          <article className="marker-item" key={`${i}-${m.seconds}`}>
            <button
              className="marker-jump"
              disabled={disabled}
              onClick={() => onSeek(m.seconds)}
            >
              <Flag size={15} />
              <span>
                <strong>{m.name}</strong>
                <small>
                  {markerTime(m.seconds)}
                  {m.end_seconds !== undefined
                    ? ` — ${markerTime(m.end_seconds)}`
                    : " · point marker"}
                </small>
              </span>
            </button>
            <div className="actions">
              {m.end_seconds !== undefined && (
                <button
                  title="Set A–B to this section and enable looping"
                  disabled={disabled || m.end_seconds - m.seconds < 0.05}
                  onClick={() =>
                    onLoop({
                      enabled: true,
                      start: m.seconds,
                      end: m.end_seconds!,
                    })
                  }
                >
                  <Repeat2 size={14} />
                  Loop section
                </button>
              )}
              <button
                className="icon"
                aria-label={`Edit marker ${m.name}`}
                disabled={disabled || draft !== null}
                onClick={() => edit(i)}
              >
                <Pencil size={15} />
              </button>
              <button
                className="icon"
                aria-label={`Delete marker ${m.name}`}
                disabled={disabled || draft !== null}
                onClick={() =>
                  onSave({
                    ...annotations,
                    markers: annotations.markers.filter((_, j) => j !== i),
                  })
                }
              >
                <X size={15} />
              </button>
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}
