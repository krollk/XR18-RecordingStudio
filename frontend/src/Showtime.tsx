import {
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { Maximize, Minimize } from "lucide-react";
import type { Song } from "./song-types";
import type { SongClockFeed } from "./song-clock";
import {
  lyricTimeline,
  lyricCueAt,
  chordAt,
  chordsForLine,
  advanceLyricPosition,
} from "./lyric-timeline";
import {
  referenceLyricPosition,
  referenceSongPosition,
  type ReferenceInfo,
} from "./useReferencePlayback";
import { SongLyrics } from "./SongLyrics";
import type { SongPosition } from "./song-types";

export function Showtime({
  song,
  feed,
  runId,
  offsetMs,
  bypassSectionBpm,
  reference,
  connectionError,
  completed,
  controls,
  onExit,
}: {
  song: Song;
  feed: SongClockFeed;
  runId?: string;
  offsetMs: number;
  bypassSectionBpm: boolean;
  reference?: ReferenceInfo | null;
  connectionError: boolean;
  completed: boolean;
  controls: ReactNode;
  onExit: () => void;
}) {
  const timeline = useMemo(
    () => lyricTimeline(song, bypassSectionBpm),
    [song, bypassSectionBpm],
  );
  const [browse, setBrowse] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const [fullscreenError, setFullscreenError] = useState(false);
  const [sample, setSample] = useState<{
    position: SongPosition | null;
    lyricCue: ReturnType<typeof lyricCueAt>;
    chord: string | null;
    stale: boolean;
  }>({ position: null, lyricCue: null, chord: null, stale: false });
  const reading = useRef<HTMLElement>(null);
  const [fit, setFit] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const latest = useRef({ reference, connectionError });
  latest.current = { reference, connectionError };
  useEffect(() => {
    const syncFullscreen = () => {
      setFullscreen(document.fullscreenElement === root.current);
      setFullscreenError(false);
    };
    document.addEventListener("fullscreenchange", syncFullscreen);
    return () =>
      document.removeEventListener("fullscreenchange", syncFullscreen);
  }, []);
  async function toggleFullscreen() {
    const stage = root.current;
    if (!stage) return;
    setFullscreenError(false);
    try {
      if (document.fullscreenElement === stage) await document.exitFullscreen();
      else await stage.requestFullscreen();
    } catch {
      setFullscreenError(true);
    }
  }
  useEffect(() => {
    const prior = document.activeElement as HTMLElement | null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    root.current?.focus();
    const siblings = Array.from(document.body.children).filter(
      (el) => el !== root.current && el instanceof HTMLElement,
    ) as HTMLElement[];
    const inert = siblings.map((el) => el.inert);
    siblings.forEach((el) => (el.inert = true));
    return () => {
      document.body.style.overflow = overflow;
      siblings.forEach((el, i) => (el.inert = inert[i]));
      prior?.focus({ preventScroll: true });
    };
  }, []);
  useEffect(() => {
    let frame = 0;
    setBrowse(false);
    setSample({ position: null, lyricCue: null, chord: null, stale: false });
    const tick = () => {
      const ref = latest.current.reference;
      const audible = !runId
        ? null
        : reference !== undefined
          ? referenceSongPosition(song, ref ?? null)
          : feed.read(runId);
      const lyric =
        reference !== undefined
          ? referenceLyricPosition(song, ref ?? null, offsetMs)
          : offsetMs > 0
            ? feed.readDelayed(runId, offsetMs)
            : audible && advanceLyricPosition(timeline, audible, -offsetMs);
      const chordPosition =
        reference !== undefined
          ? referenceLyricPosition(song, ref ?? null)
          : audible;
      const stale = !!runId && (latest.current.connectionError || !audible);
      setSample((old) => {
        const next = !runId
          ? { position: null, lyricCue: null, chord: null, stale: false }
          : stale
            ? { ...old, stale: true }
            : {
                position: audible
                  ? { ...audible, beat_fraction: undefined }
                  : null,
                lyricCue: lyric ? lyricCueAt(timeline, lyric) : null,
                chord: chordPosition ? chordAt(timeline, chordPosition) : null,
                stale: false,
              };
        return JSON.stringify(old) === JSON.stringify(next) ? old : next;
      });
      frame = requestAnimationFrame(tick);
    };
    tick();
    return () => cancelAnimationFrame(frame);
  }, [song, timeline, feed, runId, offsetMs, reference !== undefined]);
  const p = sample.position;
  const lines = timeline.lines.filter((l) => l.line.text?.trim());
  const sectionId = p?.phase === "song" && !completed ? p.section_id : null;
  const sectionLines = lines.filter((l) => l.sectionId === sectionId);
  const hasUntimed = sectionLines.some((l) => l.start === null);
  const hasTimed = sectionLines.some((l) => l.start !== null);
  const cue = lines.find((l) => l.id === sample.lyricCue?.id);
  const highlighted = !!cue && !!sample.lyricCue?.active && !completed;
  // A timed rest changes the highlight, while the reading window stays visible.
  // Use the section's own lyrics after a section change, except for active pickups.
  const displayLine =
    cue && (highlighted || cue.sectionId === sectionId)
      ? cue
      : hasTimed
        ? sectionLines[0]
        : undefined;
  const index = displayLine ? lines.indexOf(displayLine) : -1;
  useLayoutEffect(() => {
    const el = reading.current;
    if (!el) return;
    const measure = () => {
      el.dataset.fit = "0";
      let level = 0;
      while (el.scrollHeight > el.clientHeight + 1 && level < 3) {
        level++;
        el.dataset.fit = String(level);
      }
      setFit(level);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [displayLine, sectionId, browse]);
  const chord = timeline.timedChords.find((c) => c.id === sample.chord);
  const nextChord = chord
    ? timeline.timedChords[timeline.timedChords.indexOf(chord) + 1]
    : undefined;
  const state = completed
    ? "Completed"
    : !runId
      ? "Ready"
      : reference?.position?.paused
        ? "Paused"
        : p?.phase === "count-in"
          ? "Count-in"
          : p?.phase === "completed"
            ? "Completed"
            : "Playing";
  return createPortal(
    <div
      ref={root}
      tabIndex={-1}
      role="dialog"
      aria-modal="true"
      aria-label="Showtime"
      className="showtime-stage"
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.preventDefault();
          if (document.fullscreenElement === root.current)
            void toggleFullscreen();
          else onExit();
        }
        if (e.key === "Tab") {
          const nodes = root.current?.querySelectorAll<HTMLElement>(
            'button:not(:disabled), [tabindex="0"]',
          );
          if (!nodes?.length) return;
          const first = nodes[0],
            last = nodes[nodes.length - 1];
          if (
            e.shiftKey &&
            (document.activeElement === first ||
              document.activeElement === root.current)
          ) {
            e.preventDefault();
            last.focus();
          } else if (!e.shiftKey && document.activeElement === last) {
            e.preventDefault();
            first.focus();
          }
        }
      }}
    >
      <header className="showtime-heading">
        <h1>{song.title}</h1>
        <span>{state}</span>
        {document.fullscreenEnabled && (
          <button
            type="button"
            className="showtime-fullscreen"
            aria-label={
              fullscreen ? "Return to browser window" : "Enter fullscreen"
            }
            title={fullscreen ? "Return to browser window" : "Enter fullscreen"}
            onClick={() => void toggleFullscreen()}
          >
            {fullscreen ? (
              <Minimize size={20} aria-hidden="true" />
            ) : (
              <Maximize size={20} aria-hidden="true" />
            )}
          </button>
        )}
      </header>
      <div className="showtime-timing">
        <strong>
          {p?.phase === "count-in"
            ? `Count-in ${p.count_in_bar}/${p.count_in_bars}`
            : p?.section_name || "Awaiting song position"}
        </strong>
        <span>
          Bar {p?.section_bar || "—"} / {p?.section_bars || "—"} · Beat{" "}
          {p?.beat || "—"} / {p?.beats || "—"}
        </span>
        <span>Next: {p?.upcoming || "—"}</span>
        <progress
          aria-label="Song progress"
          max={p?.total_bars || 1}
          value={
            p?.phase === "completed"
              ? p.total_bars
              : p?.phase === "song"
                ? Math.min(
                    p.total_bars,
                    p.song_bar - 1 + (p.beat - 1) / p.beats,
                  )
                : 0
          }
        />
      </div>
      <div className="showtime-notice" role="status">
        {sample.stale
          ? "Timing updates lost — holding last position"
          : connectionError
            ? "Connection unavailable"
            : fullscreenError
              ? "Could not change fullscreen mode"
              : fit === 3
                ? "Long content — Browse lyrics for the full text"
                : p?.cue || " "}
      </div>
      {browse ? (
        <div className="showtime-browse">
          <SongLyrics
            initialFollow={false}
            song={song}
            feed={feed}
            runId={runId}
            offsetMs={offsetMs}
            bypassSectionBpm={bypassSectionBpm}
            reference={reference}
          />
        </div>
      ) : (
        <main ref={reading} data-fit={fit} className="showtime-reading">
          {displayLine ? (
            <>
              <p className="showtime-previous">{lines[index - 1]?.line.text}</p>
              <div className="showtime-current">
                <div className="showtime-line-chords">
                  {chordsForLine(timeline, displayLine).map((c) => (
                    <span key={c.id}>
                      {c.chord.chord}{" "}
                      <small>
                        {c.chord.timing_basis === "estimated"
                          ? "estimated"
                          : "chart"}
                        {c.chord.timing_review?.status === "unresolved"
                          ? " · needs review"
                          : ""}
                      </small>
                    </span>
                  ))}
                </div>
                <p aria-current={highlighted || undefined}>
                  {displayLine.line.text}
                </p>
                {displayLine.line.timing_review && (
                  <small>
                    {displayLine.line.timing_review.status === "unresolved"
                      ? "Lyric timing needs review"
                      : "Researched lyric timing · estimate"}
                  </small>
                )}
              </div>
              <p className="showtime-upcoming">{lines[index + 1]?.line.text}</p>
              <p className="showtime-upcoming showtime-second">
                {lines[index + 2]?.line.text}
              </p>
            </>
          ) : sectionLines.length ? (
            <div className="showtime-fallback">
              {sectionLines.slice(0, 4).map((l) => (
                <p key={l.id}>{l.line.text}</p>
              ))}
            </div>
          ) : (
            <div className="showtime-fallback">
              <h2>
                {completed || p?.phase === "completed"
                  ? "Song complete"
                  : !runId
                    ? "Ready to play"
                    : p?.phase === "count-in"
                      ? "Get ready"
                      : sectionId
                        ? "Instrumental / no lyrics"
                        : "Timing unavailable"}
              </h2>
              <small>
                {!runId
                  ? "Press Play when ready"
                  : "Follow the section and beat indicators"}
              </small>
            </div>
          )}
        </main>
      )}
      <div className="showtime-chords">
        <span>
          Chord <strong>{chord?.chord.chord || "—"}</strong>
        </span>
        <span>
          Next <strong>{nextChord?.chord.chord || "—"}</strong>
        </span>
        <small>
          {chord
            ? `${chord.chord.timing_basis === "estimated" ? "Estimated alignment" : "Chart timing"}${chord.chord.timing_review?.status === "unresolved" ? " · needs review" : ""}`
            : "No current timed chord"}
        </small>
      </div>
      <footer className="showtime-controls">
        {controls}
        <button onClick={() => setBrowse(!browse)}>
          {browse ? "Resume following" : "Browse lyrics"}
        </button>
        <button onClick={onExit}>Exit Showtime</button>
        {!browse && hasUntimed && (
          <small className="showtime-lyric-note">
            {hasTimed ? "Some lines are untimed" : "Line timing unavailable"}
          </small>
        )}
      </footer>
    </div>,
    document.body,
  );
}
