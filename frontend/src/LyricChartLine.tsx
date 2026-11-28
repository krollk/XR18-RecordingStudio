import { Fragment } from "react";
import type { ChordEntry, LyricChartRow } from "./lyric-timeline";

export function ChartChord({
  entry,
  activeChord,
  showUntimed,
}: {
  entry: ChordEntry;
  activeChord: string | null;
  showUntimed?: boolean;
}) {
  return (
    <span
      className="showtime-chord-chip"
      aria-current={entry.id === activeChord || undefined}
      title={
        entry.start === null
          ? "Chord timing unavailable"
          : entry.chord.timing_basis === "estimated"
            ? "Estimated timing"
            : "Chart timing"
      }
    >
      <strong>{entry.chord.chord}</strong>
      {showUntimed && entry.start === null && <small>Untimed</small>}
    </span>
  );
}

export function ChordGap({
  chords,
  activeChord,
}: {
  chords: ChordEntry[];
  activeChord: string | null;
}) {
  if (!chords.length) return null;
  return (
    <span
      className="lyric-chord-gap"
      role="group"
      aria-label="Chords between lyrics"
    >
      <span className="lyric-word-chords">
        {chords.map((entry) => (
          <ChartChord key={entry.id} entry={entry} activeChord={activeChord} />
        ))}
      </span>
    </span>
  );
}

export function LyricChartLine({
  row,
  active,
  activeChord,
}: {
  row: LyricChartRow;
  active: boolean;
  activeChord: string | null;
}) {
  const { line, words, changes } = row;
  if (words.length)
    return (
      <p className="showtime-lyric-row" aria-current={active || undefined}>
        <span className="lyric-word-run">
          {words.map((word, index) => (
            <Fragment key={index}>
              {word.space}
              <ChordGap chords={word.before} activeChord={activeChord} />
              <span className="lyric-word">
                {word.chords.length > 0 && (
                  <span className="lyric-word-chords">
                    {word.chords.map((entry) => (
                      <ChartChord
                        key={entry.id}
                        entry={entry}
                        activeChord={activeChord}
                      />
                    ))}
                  </span>
                )}
                <span className="lyric-word-label">
                  <span className="showtime-lyric-sizing" aria-hidden="true">
                    {word.text}
                  </span>
                  <span className="lyric-word-text">{word.text}</span>
                </span>
              </span>
            </Fragment>
          ))}
        </span>
      </p>
    );
  return (
    <>
      {changes.length > 0 && (
        <div
          className="showtime-inline-chords"
          role="group"
          aria-label="Chords for this line"
        >
          {changes.map(({ entry, fraction }, index) => (
            <Fragment key={entry.id}>
              <span
                aria-hidden="true"
                style={{
                  flexGrow: fraction - (changes[index - 1]?.fraction ?? 0),
                }}
              />
              <ChartChord entry={entry} activeChord={activeChord} />
            </Fragment>
          ))}
          <span
            aria-hidden="true"
            style={{ flexGrow: 1 - changes[changes.length - 1].fraction }}
          />
        </div>
      )}
      <p className="showtime-lyric-row" aria-current={active || undefined}>
        <span className="showtime-lyric-sizing" aria-hidden="true">
          {line.line.text}
        </span>
        <span>{line.line.text ?? "Lyric text unavailable"}</span>
      </p>
    </>
  );
}
