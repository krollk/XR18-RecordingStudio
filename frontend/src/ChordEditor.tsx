import type { ChordEvent } from "./song-types";

export function ChordEditor({
  chords = [],
  onChange,
}: {
  chords?: ChordEvent[];
  onChange: (value: ChordEvent[]) => void;
}) {
  function update(index: number, change: Partial<ChordEvent>) {
    onChange(
      chords.map((chord, i) =>
        i === index
          ? { ...chord, ...change, repair_position: undefined, timing_review: undefined, timing_basis: "estimated" }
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
      {chords.map((chord, index) => (
        <div className="song-chord-edit-row" key={index}>
          <label>
            Chord {index + 1}
            <input
              aria-label={`Chord ${index + 1} symbol`}
              maxLength={32}
              value={chord.chord}
              onChange={(e) => update(index, { chord: e.target.value })}
            />
          </label>
          <label>
            Section bar
            <input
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
          </label>
          <label>
            Beat
            <input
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
          </label>
          <label>
            Hold (beats)
            <input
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
      ))}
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
