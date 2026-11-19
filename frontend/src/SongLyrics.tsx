import { memo, useEffect, useMemo, useRef, useState } from "react";
import type { Song } from "./song-types";
import type { SongClockFeed } from "./song-clock";
import { referenceLyricPosition, type ReferenceInfo } from './useReferencePlayback';
import {
  advanceLyricPosition,
  lyricAt,
  lyricTimeline,
  chordAt,
  chordsForLine,
} from "./lyric-timeline";

export const SongLyrics = memo(function SongLyrics({
  song,
  feed,
  runId,
  offsetMs = 0,
  bypassSectionBpm = false,
  reference,
  initialFollow = true,
}: {
  song: Song;
  feed: Pick<SongClockFeed, "read" | "readDelayed">;
  runId?: string;
  offsetMs?: number;
  bypassSectionBpm?: boolean;
  reference?: ReferenceInfo|null;
  initialFollow?: boolean;
}) {
  const timeline = useMemo(() => lyricTimeline(song, bypassSectionBpm), [song, bypassSectionBpm]);
  const rows = useMemo(
    () =>
      new Map(
        timeline.lines.map((line) => [line.id, chordsForLine(timeline, line)]),
      ),
    [timeline],
  );
  const [follow, setFollow] = useState(initialFollow);
  const [current, setCurrent] = useState<{
    line: string | null;
    section: string;
    phase: string;
    chord: string | null;
  }>({ line: null, section: "", phase: "", chord: null });
  const pane = useRef<HTMLDivElement>(null);
  const nodes = useRef(new Map<string, HTMLElement>());
  const lastTarget = useRef("");
  const lastSection = useRef("");
  const referenceState=useRef(reference);
  referenceState.current=reference;
  const useReference=reference!==undefined;
  useEffect(() => {
    if (!runId) return;
    let animation = 0,
      key = "";
    const tick = () => {
      const audible = useReference ? referenceLyricPosition(song,referenceState.current||null) : feed.read(runId);
      const position =
        useReference ? referenceLyricPosition(song,referenceState.current||null,offsetMs) : offsetMs > 0
          ? feed.readDelayed(runId, offsetMs)
          : audible && advanceLyricPosition(timeline, audible, -offsetMs);
      // Keep the last confirmed lyric on a stale connection; do not run ahead.
      if (position || audible || useReference) {
        const line = position ? lyricAt(timeline, position) : null;
        const chord = audible ? chordAt(timeline, audible) : null;
        const next = JSON.stringify([
          line,
          position?.section_id ?? "",
          position?.phase ?? "",
          chord,
        ]);
        if (next !== key) {
          key = next;
          setCurrent({
            line,
            section: position?.section_id ?? "",
            phase: position?.phase ?? "",
            chord,
          });
        }
      }
      animation = requestAnimationFrame(tick);
    };
    tick();
    return () => cancelAnimationFrame(animation);
  }, [feed, runId, timeline, offsetMs, useReference, song]);
  useEffect(() => {
    if (!follow || !runId || !pane.current) return;
    const sectionChanged = lastSection.current !== current.section;
    lastSection.current = current.section;
    const target =
      current.line ||
      (sectionChanged || !lastTarget.current
        ? `section:${current.section}`
        : "");
    if (!target || target === lastTarget.current) return;
    const element = nodes.current.get(target);
    if (!element) return;
    lastTarget.current = target;
    const box = pane.current,
      rect = element.getBoundingClientRect(),
      outer = box.getBoundingClientRect();
    box.scrollTo({
      top: Math.max(
        0,
        box.scrollTop +
          rect.top -
          outer.top -
          box.clientHeight * 0.35 +
          rect.height / 2,
      ),
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
        ? "auto"
        : "smooth",
    });
  }, [current, follow, runId]);
  function resume() {
    lastTarget.current = "";
    lastSection.current = "";
    setFollow(true);
  }
  const missing = timeline.lines.some(
    (line) => line.line.text?.trim() && line.start === null,
  );
  const activeChord = runId
    ? timeline.timedChords.find((c) => c.id === current.chord)
    : undefined;
  const nextChord = activeChord
    ? timeline.timedChords[timeline.timedChords.indexOf(activeChord) + 1]
    : undefined;
  return (
    <section className="song-lyrics-panel" aria-label="Song lyrics">
      <header className="song-lyrics-toolbar">
        <span className="eyebrow">LYRICS + CHORDS</span>
        <button
          aria-pressed={follow}
          onClick={() => (follow ? setFollow(false) : resume())}
        >
          {follow ? "Auto-scroll on" : "Resume auto-scroll"}
        </button>
      </header>
      {timeline.chords.length > 0 && (
        <div className="song-chord-now" aria-label="Chord playback">
          <span>{activeChord ? "Now" : "Chords"}</span>
          <strong>{activeChord?.chord.chord ?? "—"}</strong>
          {nextChord && (
            <span>
              Next <b>{nextChord.chord.chord}</b>
            </span>
          )}
          <small>
            Chord timing follows the click ·{" "}
            {activeChord?.chord.timing_basis === "transcription"
              ? "Chart timing"
              : "Estimated alignment"}
          </small>
        </div>
      )}
      {timeline.sections.length !==
        (song.arrangement?.sections.length ?? 0) && (
        <p className="notice">
          Some section lengths are unknown. Lyrics and chords remain visible;
          highlighting requires a complete playable arrangement.
        </p>
      )}
      {missing && (
        <p className="hint">
          Lines without timing remain visible and won’t highlight.
        </p>
      )}
      {song.audio_quality && <p className="hint">
        Audio checked · uncertain cues are marked below. Chord timing remains estimated where the audio checks did not agree.
      </p>}
      <div
        ref={pane}
        className="song-live-lyrics"
        tabIndex={0}
        role="region"
        aria-label="Scrolling lyrics"
        onWheel={() => setFollow(false)}
        onTouchStart={() => setFollow(false)}
        onPointerDown={() => setFollow(false)}
        onKeyDown={(event) => {
          if (
            [
              "ArrowUp",
              "ArrowDown",
              "PageUp",
              "PageDown",
              "Home",
              "End",
              " ",
            ].includes(event.key)
          )
            setFollow(false);
        }}
      >
        {(song.arrangement?.sections || []).map((section) => (
          <section key={section.id} className="song-lyric-section">
            <h4
              ref={(node) => {
                if (node) nodes.current.set(`section:${section.id}`, node);
                else nodes.current.delete(`section:${section.id}`);
              }}
              className="eyebrow"
            >
              {section.name}
            </h4>
            {!!section.chords?.length && (
              <details
                className="song-chord-chart"
                open={!section.lyrics.length}
              >
                <summary>
                  Section chords ·{" "}
                  {section.chords.some((c) => c.timing_basis === "estimated")
                    ? "estimated alignment"
                    : "chart timing"}
                </summary>
                <div className="song-chord-strip">
                  {timeline.chords
                    .filter((c) => c.sectionId === section.id)
                    .map((entry) => (
                      <span
                        key={entry.id}
                        className={`song-chord${runId && entry.id === current.chord ? " is-current" : ""}`}
                        aria-current={
                          runId && entry.id === current.chord
                            ? "true"
                            : undefined
                        }
                      >
                        <b>{entry.chord.chord}</b>
                        <small>
                          {entry.chord.bar !== null
                            ? `Bar ${entry.chord.bar}${entry.chord.beat !== null ? ` · beat ${Number(entry.chord.beat.toFixed(2))}` : ""}`
                            : entry.chord.start_seconds !== null
                              ? `${entry.chord.start_seconds.toFixed(2)} s`
                              : "Timing unknown"}
                        </small>
                      </span>
                    ))}
                </div>
              </details>
            )}
            {section.lyrics.length ? (
              timeline.lines
                .filter((line) => line.sectionId === section.id)
                .map((entry) => (
                  <div
                    key={entry.id}
                    ref={(node) => {
                      if (node) nodes.current.set(entry.id, node);
                      else nodes.current.delete(entry.id);
                    }}
                    className={`song-lyric-line${runId && entry.id === current.line ? " is-current" : ""}`}
                    aria-current={
                      runId && entry.id === current.line ? "true" : undefined
                    }
                  >
                    {!!rows.get(entry.id)?.length && (
                      <div
                        className="song-line-chords"
                        aria-label="Chords during this line"
                      >
                        {rows.get(entry.id)!.map((chord) => (
                          <span
                            key={chord.id}
                            className={`song-chord${runId && chord.id === current.chord ? " is-current" : ""}`}
                            aria-current={
                              runId && chord.id === current.chord
                                ? "true"
                                : undefined
                            }
                            title={`${chord.chord.timing_basis === "estimated" ? "Estimated" : "Chart"} alignment; ${chord.chord.bar !== null ? `section bar ${chord.chord.bar}, beat ${chord.chord.beat ?? "unknown"}` : "recording timestamp"}`}
                          >
                            {chord.chord.chord}
                          </span>
                        ))}
                      </div>
                    )}
                    <p>{entry.line.text ?? "Lyric text unavailable"}</p>
                    {entry.start === null && <small>Timing unavailable</small>}
                    {entry.line.timing_review && <small>{entry.line.timing_review.status === 'unresolved' ? 'Needs review: ' + entry.line.timing_review.reasons.join(' ') : 'Researched timing · estimate'}</small>}
                    {entry.start !== null && song.audio_quality?.lyric_measurements
                      ?.some(item => item.index === (entry.line.line_number ?? 0) - 1 && item.status !== "corroborated") &&
                      <small>Timing needs review</small>}
                    {entry.start !== null && song.audio_quality?.lyrics?.some(item => item.line_number === entry.line.line_number && item.status === 'source_estimate') &&
                      <small>Source timing · not confirmed by audio</small>}
                  </div>
                ))
            ) : (
              <p className="hint song-instrumental">Instrumental</p>
            )}
          </section>
        ))}
        {!song.arrangement?.sections.length && (
          <p className="hint">Add sections and timed lyrics in Sections.</p>
        )}
      </div>
    </section>
  );
});
