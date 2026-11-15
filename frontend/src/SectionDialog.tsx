import { useState, type FormEvent } from "react";
import { Modal } from "./Modal";
import { TimeField } from "./TimeField";
import { formatTime } from "./timecode";
import type { Annotations, Loop } from "./types";

// Capture the base document when opening. Never silently rebase an open draft.
export function SectionDialog({
  base,
  index,
  range,
  duration,
  position,
  disabled,
  onSave,
  onSeek,
  onClose,
  onCutAudio,
}: {
  base: Annotations;
  index: number | null;
  range: Loop;
  duration: number;
  position: number;
  disabled: boolean;
  onSave: (a: Annotations) => Promise<boolean>;
  onSeek: (n: number) => Promise<void>;
  onClose: () => void;
  onCutAudio?: (start: number, end: number) => void;
}) {
  const existing = index === null ? null : base.markers[index];
  const [name, setName] = useState(existing?.name || ""),
    [start, setStart] = useState(
      existing?.seconds ??
        (range.enabled
          ? range.start
          : Math.min(position, Math.max(0, duration - 0.05))),
    ),
    [end, setEnd] = useState(
      existing?.end_seconds ??
        (range.enabled ? range.end : Math.min(position + 5, duration)),
    );
  const [point, setPoint] = useState(
      !!existing && existing.end_seconds === undefined,
    ),
    [error, setError] = useState(""),
    [deleting, setDeleting] = useState(false);
  async function save(e: FormEvent) {
    e.preventDefault();
    if (
      !name.trim() ||
      start < 0 ||
      start > duration ||
      (!point && (end - start < 0.05 || end > duration))
    ) {
      setError(
        "Enter a name and keep the end at least 50 ms after the start, within this take.",
      );
      return;
    }
    const marker = {
      name: name.trim(),
      seconds: start,
      ...(point ? {} : { end_seconds: end }),
    };
    const markers =
      index === null
        ? [...base.markers, marker]
        : base.markers.map((m, i) => (i === index ? marker : m));
    if (await onSave({ ...base, markers })) onClose();
    else
      setError(
        "Changes were not saved. Your draft is still here; check the notification before retrying.",
      );
  }
  return (
    <Modal
      title={index === null ? "Add section" : "Edit section"}
      onClose={onClose}
    >
      <form onSubmit={save} className="section-dialog">
        <label>
          Section name
          <input
            autoFocus
            required
            maxLength={80}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        <div className="marker-boundaries">
          <div>
            <TimeField
              label="Start"
              value={start}
              max={duration}
              disabled={disabled}
              onChange={setStart}
            />
            <button
              type="button"
              disabled={disabled}
              onClick={() => setStart(Math.min(position, duration))}
            >
              Set start at playhead
            </button>
          </div>
          <div>
            <TimeField
              label="End / stop"
              value={end}
              max={duration}
              disabled={disabled || point}
              onChange={setEnd}
            />
            <button
              type="button"
              disabled={disabled || point}
              onClick={() => setEnd(Math.min(position, duration))}
            >
              Set end at playhead
            </button>
          </div>
        </div>
        <label className="check">
          <input
            type="checkbox"
            checked={point}
            onChange={(e) => setPoint(e.target.checked)}
          />
          Point marker only
        </label>
        <div className="section-playhead">
          <label>
            Playhead · {formatTime(position)}
            <input
              type="range"
              aria-label="Section dialog playhead"
              min={0}
              max={Math.max(0, duration - 0.001)}
              step={0.01}
              value={position}
              disabled={disabled}
              onChange={(e) => void onSeek(+e.target.value)}
            />
          </label>
          <p className="hint">
            Move the playhead here, or capture its current position during
            playback. Saving edits does not start playback.
          </p>
        </div>
        {error && (
          <p className="error-text" role="alert">
            {error}
          </p>
        )}
        {deleting && (
          <p role="alert">
            Remove the marker for “{existing?.name}”? You can undo this from the top panel.
          </p>
        )}
        <div className="actions">
          <button className="primary" disabled={disabled}>
            Save section
          </button>
          <button type="button" onClick={onClose}>
            Cancel
          </button>
          {existing && !point && onCutAudio && (
            <button type="button" disabled={disabled || end <= start}
              onClick={() => onCutAudio(start, end)}>Cut this audio…</button>
          )}
          {index !== null && (
            <button
              type="button"
              className="danger"
              disabled={disabled}
              onClick={async () => {
                if (!deleting) {
                  setDeleting(true);
                  return;
                }
                if (
                  await onSave({
                    ...base,
                    markers: base.markers.filter((_, i) => i !== index),
                  })
                )
                  onClose();
              }}
            >
              {deleting ? "Confirm removal" : "Remove marker"}
            </button>
          )}
        </div>
      </form>
    </Modal>
  );
}
