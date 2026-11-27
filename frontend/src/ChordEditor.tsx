import { useId } from "react";
import { invalidWholeBars } from "./song-draft";
import type { ChordEvent } from "./song-types";

export function ChordEditor({
  chords = [],
  onChange,
}: {
  chords?: ChordEvent[];
  onChange: (value: ChordEvent[]) => void;
}) {
  const fieldId = useId();
  function update(index: number, change: Partial<ChordEvent>) {
    onChange(
      chords.map((chord, i) =>
        i === index
          ? {
              ...chord,
              ...change,
              repair_position: undefined,
              boundary_group: undefined,
              timing_review: undefined,
              timing_basis: "estimated",
            }
          : chord,
      ),
    );
  }
  return (
    <details className="song-chord-editor">
      <summary>Chord changes · {chords.length}</summary>
      <p className="hint">
        Bars start at 1 within this section. Chords follow the click; lyric
        timing offsets affect the words only. Edited chords are marked as
        estimates.
      </p>
      {chords.map((chord, index) => {
        const prefix = `${fieldId}-${index}`;
        const errors = {
          symbol: chord.chord.trim() ? "" : "Enter a chord symbol.",
          bar:
            chord.bar != null && invalidWholeBars(chord.bar)
              ? "Use a whole bar from 1 to 10,000."
              : "",
          beat:
            chord.beat != null && chord.beat < 1
              ? "Use a beat of 1 or later."
              : "",
          duration:
            chord.duration_beats != null && chord.duration_beats <= 0
              ? "Use a positive duration or leave it blank."
              : "",
        };
        const fieldState = (field: keyof typeof errors) => ({
          "aria-invalid": !!errors[field] || undefined,
          "aria-describedby": errors[field] ? `${prefix}-${field}` : undefined,
        });
        const fieldError = (field: keyof typeof errors) =>
          errors[field] && (
            <small id={`${prefix}-${field}`} className="error-text">
              {errors[field]}
            </small>
          );
        return (
          <div className="song-chord-edit-row" key={index}>
            <label>
              Chord {index + 1}
              <input
                {...fieldState("symbol")}
                aria-label={`Chord ${index + 1} symbol`}
                maxLength={32}
                value={chord.chord}
                onChange={(e) => update(index, { chord: e.target.value })}
              />
              {fieldError("symbol")}
            </label>
            <label>
              Section bar
              <input
                {...fieldState("bar")}
                aria-label={`Chord ${index + 1} bar`}
                type="number"
                min={1}
                step={1}
                value={chord.bar ?? ""}
                onChange={(e) =>
                  update(index, {
                    bar: e.target.value ? Number(e.target.value) : null,
                    start_seconds: null,
                  })
                }
              />
              {fieldError("bar")}
            </label>
            <label>
              Beat
              <input
                {...fieldState("beat")}
                aria-label={`Chord ${index + 1} beat`}
                type="number"
                min={1}
                step={0.25}
                value={chord.beat ?? ""}
                onChange={(e) =>
                  update(index, {
                    beat: e.target.value ? Number(e.target.value) : null,
                    start_seconds: null,
                  })
                }
              />
              {fieldError("beat")}
            </label>
            <label>
              Hold (beats)
              <input
                {...fieldState("duration")}
                aria-label={`Chord ${index + 1} duration`}
                title="Blank holds until the next change or section end. Set a duration before an unknown gap."
                type="number"
                min={0.25}
                step={0.25}
                value={chord.duration_beats ?? ""}
                onChange={(e) =>
                  update(index, {
                    duration_beats: e.target.value
                      ? Number(e.target.value)
                      : null,
                  })
                }
              />
              {fieldError("duration")}
            </label>
            <label>
              Source URL
              <input
                aria-label={`Chord ${index + 1} source`}
                value={chord.source_url ?? ""}
                maxLength={2048}
                onChange={(e) =>
                  update(index, { source_url: e.target.value || null })
                }
              />
            </label>
            <button
              type="button"
              aria-label={`Remove chord ${index + 1}`}
              onClick={() => onChange(chords.filter((_, i) => i !== index))}
            >
              Remove
            </button>
          </div>
        );
      })}
      <button
        type="button"
        onClick={() =>
          onChange([
            ...chords,
            {
              chord: "E",
              bar: (chords.at(-1)?.bar ?? 0) + 1,
              beat: 1,
              start_seconds: null,
              source_url: null,
              timing_basis: "estimated",
              duration_beats: null,
            },
          ])
        }
      >
        Add chord change
      </button>
    </details>
  );
}
