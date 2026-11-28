import { Fragment, memo, useEffect, useMemo, useRef, useState } from "react";
import type { Song } from "./song-types";
import { sectionLyricChart, type LyricTimeline } from "./lyric-timeline";
import { ChordGap, LyricChartLine } from "./LyricChartLine";

export const SongLyrics = memo(function SongLyrics({
  song,
  timeline,
  runId,
  lineId,
  chordId,
  sectionId,
  initialFollow = true,
}: {
  song: Song;
  timeline: LyricTimeline;
  runId?: string;
  lineId: string | null;
  chordId: string | null;
  sectionId: string;
  initialFollow?: boolean;
}) {
  const sections = useMemo(() => (song.arrangement?.sections ?? []).map(section => ({
    section, chart: sectionLyricChart(timeline, section.id, true),
  })), [timeline, song]);
  const [follow, setFollow] = useState(initialFollow);
  const pane = useRef<HTMLDivElement>(null);
  const nodes = useRef(new Map<string, HTMLElement>());
  const lastTarget = useRef("");
  const lastSection = useRef("");
  useEffect(() => {
    if (!follow || !runId || !pane.current) return;
    const sectionChanged = lastSection.current !== sectionId;
    lastSection.current = sectionId;
    const target =
      lineId ||
      (sectionChanged || !lastTarget.current
        ? `section:${sectionId}`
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
  }, [sectionId, lineId, follow, runId]);
  function resume() {
    lastTarget.current = "";
    lastSection.current = "";
    setFollow(true);
  }
  const missing = timeline.lines.some(
    (line) => line.line.text?.trim() && line.start === null,
  );
  const activeChord = runId
    ? timeline.timedChords.find((c) => c.id === chordId)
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
        {sections.map(({section, chart}) => (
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
                        className={`song-chord${runId && entry.id === chordId ? " is-current" : ""}`}
                        aria-current={
                          runId && entry.id === chordId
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
              chart.rows.map(row => {
                const entry = row.line;
                return <Fragment key={entry.id}>
                  <ChordGap chords={row.before} activeChord={runId ? chordId : null}/>
                  <div
                    ref={(node) => {
                      if (node) nodes.current.set(entry.id, node);
                      else nodes.current.delete(entry.id);
                    }}
                    className={`song-lyric-line${runId && entry.id === lineId ? " is-current" : ""}`}
                    aria-current={
                      runId && entry.id === lineId ? "true" : undefined
                    }
                  >
                    <LyricChartLine row={row} active={!!runId && entry.id === lineId}
                      activeChord={runId ? chordId : null}/>
                    {entry.start === null && <small>Timing unavailable</small>}
                    {entry.line.timing_review && <small>{entry.line.timing_review.status === 'unresolved' ? 'Needs review: ' + entry.line.timing_review.reasons.join(' ') : 'Researched timing · estimate'}</small>}
                    {entry.start !== null && song.audio_quality?.lyric_measurements
                      ?.some(item => item.index === (entry.line.line_number ?? 0) - 1 && item.status !== "corroborated") &&
                      <small>Timing needs review</small>}
                    {entry.start !== null && song.audio_quality?.lyrics?.some(item => item.line_number === entry.line.line_number && item.status === 'source_estimate') &&
                      <small>Source timing · not confirmed by audio</small>}
                  </div>
                </Fragment>;
              })
            ) : (
              <p className="hint song-instrumental">Instrumental</p>
            )}
            <ChordGap chords={chart.tail} activeChord={runId ? chordId : null}/>
          </section>
        ))}
        {!song.arrangement?.sections.length && (
          <p className="hint">Add sections and timed lyrics in Sections.</p>
        )}
      </div>
    </section>
  );
});
