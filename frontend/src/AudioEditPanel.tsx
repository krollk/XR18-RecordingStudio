import { TimeField } from "./TimeField";
import { formatTime } from "./timecode";

export type AudioEdit = {
  operation: "trim" | "cut";
  start: number;
  end: number;
};

export function AudioEditPanel({
  edit,
  frames,
  rate,
  channels,
  position,
  disabled,
  playing,
  saving,
  onChange,
  onPreview,
  onStop,
  onSave,
  onClose,
}: {
  edit: AudioEdit;
  frames: number;
  rate: number;
  channels: number;
  position: number;
  disabled: boolean;
  playing: boolean;
  saving: boolean;
  onChange: (edit: AudioEdit) => void;
  onPreview: () => void;
  onStop: () => void;
  onSave: () => void;
  onClose: () => void;
}) {
  const duration = frames / rate;
  const maxDisplayTime = Math.ceil(duration * 1000) / 1000;
  const span = Math.round(edit.end * rate) - Math.round(edit.start * rate);
  const valid = span > 0 && span < frames;
  const trim = edit.operation === "trim";
  const kept = (trim ? span : frames - span) / rate;
  const startLabel = trim ? "Keep from" : "Cut from";
  const endLabel = trim ? "Keep through" : "Cut through";
  function setBoundary(key: "start" | "end", seconds: number) {
    onChange({ ...edit, [key]: Math.max(0, Math.min(duration, seconds)) });
  }

  return (
    <section className="audio-edit-panel" aria-labelledby="audio-edit-heading">
      <div className="timeline-toolbar">
        <h2 id="audio-edit-heading" tabIndex={-1}>
          Edit take audio
        </h2>
        <button type="button" disabled={saving} onClick={onClose}>
          Close editor
        </button>
      </div>
      <label>
        Edit type
        <select
          value={edit.operation}
          disabled={disabled}
          onChange={(event) =>
            onChange({
              ...edit,
              operation: event.target.value === "cut" ? "cut" : "trim",
            })
          }
        >
          <option value="trim">Trim beginning and end</option>
          <option value="cut">Cut a selected range</option>
        </select>
      </label>
      <p>
        {trim
          ? "Select the audio you want to keep. The audio before and after it will be trimmed."
          : "Select the audio you want to remove. The audio on either side will be joined."}
      </p>
      <div className="loop-points">
        <div>
          <TimeField
            label={startLabel}
            value={edit.start}
            max={maxDisplayTime}
            disabled={disabled}
            onChange={(n) => setBoundary("start", n)}
          />
          <button
            type="button"
            disabled={disabled}
            onClick={() => setBoundary("start", position)}
          >
            Set start at playhead
          </button>
        </div>
        <div>
          <TimeField
            label={endLabel}
            value={edit.end}
            max={maxDisplayTime}
            disabled={disabled}
            onChange={(n) => setBoundary("end", n)}
          />
          <button
            type="button"
            disabled={disabled}
            onClick={() => setBoundary("end", position)}
          >
            Set end at playhead
          </button>
        </div>
      </div>
      <p aria-live="polite">
        {valid ? (
          <>
            New length <strong>{formatTime(kept)}</strong> ·{" "}
            {formatTime(duration - kept)} removed from {channels} tracks.
          </>
        ) : (
          "Choose a range that removes some audio and keeps some audio."
        )}
      </p>
      <p className="hint">
        Save creates a new take alongside the original.{" "}
        {trim
          ? "Preview repeats the kept range."
          : "Open the edited take to listen to the join."}
      </p>
      <div className="actions">
        {trim && (
          <button
            type="button"
            disabled={disabled || !valid || span / rate < 0.05}
            onClick={onPreview}
          >
            Preview kept range
          </button>
        )}
        {playing && (
          <button type="button" disabled={disabled} onClick={onStop}>
            Stop playback to save
          </button>
        )}
        <button
          type="button"
          className="primary"
          disabled={disabled || playing || !valid}
          onClick={onSave}
        >
          {saving ? "Saving edited take…" : "Save as edited take"}
        </button>
      </div>
    </section>
  );
}
