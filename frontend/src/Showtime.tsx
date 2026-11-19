import {
  Fragment,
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
  type ChordEntry,
  type LyricEntry,
} from "./lyric-timeline";
import {
  referenceLyricPosition,
  referenceSongPosition,
  type ReferenceInfo,
} from "./useReferencePlayback";
import { SongLyrics } from "./SongLyrics";
import type { SongPosition } from "./song-types";

function revealCurrentCue(viewport: HTMLElement) {
  const row =
    viewport
      .querySelector('.showtime-lyric-row[aria-current="true"]')
      ?.closest(".showtime-lyric-entry") ??
    viewport.querySelector('.showtime-chord-chip[aria-current="true"]');
  if (!row) return;
  const bounds = viewport.getBoundingClientRect();
  const { top, bottom, height } = row.getBoundingClientRect();
  if (top < bounds.top || (bottom > bounds.bottom && height >= bounds.height)) {
    viewport.scrollTop += top - bounds.top;
  } else if (bottom > bounds.bottom) {
    viewport.scrollTop += bottom - bounds.bottom;
  }
}

type ShowtimeChord = { entry: ChordEntry; position: string };
type ShowtimeLyricRow = {
  line: LyricEntry;
  chords: { entry: ChordEntry; fraction: number }[];
};

function ShowtimeChordChip({
  entry,
  position,
  current,
}: {
  entry: ChordEntry;
  position?: string;
  current: boolean;
}) {
  const basis =
    entry.chord.timing_basis === "estimated"
      ? "Estimated timing"
      : "Chart timing";
  return (
    <span
      className="showtime-chord-chip"
      aria-current={current || undefined}
      title={entry.start === null ? "Chord timing unavailable" : basis}
    >
      <strong>{entry.chord.chord}</strong>
      {position && <small>{position}</small>}
    </span>
  );
}

function ShowtimeSectionChart({
  rows,
  sectionChords,
  activeLine,
  activeChord,
  position,
}: {
  rows: ShowtimeLyricRow[];
  sectionChords: ShowtimeChord[];
  activeLine?: string;
  activeChord: string | null;
  position: SongPosition | null;
}) {
  const reading = useRef<HTMLElement>(null);
  const lyrics = useRef<HTMLDivElement>(null);
  const [overflowing, setOverflowing] = useState(false);

  useLayoutEffect(() => {
    const viewport = reading.current;
    const section = lyrics.current;
    if (!viewport || !section) return;
    const measure = () => {
      section.style.removeProperty("--showtime-lyric-size");
      if (viewport.scrollHeight > viewport.clientHeight) {
        const max = parseFloat(getComputedStyle(section).fontSize);
        const min = parseFloat(
          getComputedStyle(document.documentElement).fontSize,
        );
        let low = Math.min(min, max);
        let high = max;
        while (high - low > 1) {
          const size = (low + high) / 2;
          section.style.setProperty("--showtime-lyric-size", `${size}px`);
          if (viewport.scrollHeight > viewport.clientHeight) high = size;
          else low = size;
        }
        section.style.setProperty("--showtime-lyric-size", `${low}px`);
      }
      setOverflowing(viewport.scrollHeight > viewport.clientHeight);
      revealCurrentCue(viewport);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(viewport);
    let mounted = true;
    void document.fonts.ready.then(() => {
      if (mounted) measure();
    });
    return () => {
      mounted = false;
      observer.disconnect();
    };
  }, [rows, sectionChords]);

  useLayoutEffect(() => {
    if (reading.current) revealCurrentCue(reading.current);
  }, [activeLine, activeChord]);

  const instrumental = rows.length === 0;
  const sectionProgress =
    instrumental &&
    position?.phase === "song" &&
    position.section_bars > 0 &&
    position.beats > 0
      ? position.section_bar - 1 + (position.beat - 1) / position.beats
      : null;

  return (
    <main
      ref={reading}
      className="showtime-reading"
      aria-label={instrumental ? "Instrumental progression" : "Section lyrics"}
      tabIndex={overflowing ? 0 : undefined}
    >
      <div ref={lyrics} className="showtime-section-lyrics">
        {rows.map(({ line, chords }) => (
          <div key={line.id} className="showtime-lyric-entry">
            {chords.length > 0 && (
              <div
                className="showtime-inline-chords"
                role="group"
                aria-label="Chords for this line"
              >
                {chords.map(({ entry, fraction }, index) => (
                  <Fragment key={entry.id}>
                    <span
                      aria-hidden="true"
                      style={{
                        flexGrow: fraction - (chords[index - 1]?.fraction ?? 0),
                      }}
                    />
                    <ShowtimeChordChip
                      entry={entry}
                      current={entry.id === activeChord}
                    />
                  </Fragment>
                ))}
                <span
                  aria-hidden="true"
                  style={{ flexGrow: 1 - (chords.at(-1)?.fraction ?? 0) }}
                />
              </div>
            )}
            <p
              className="showtime-lyric-row"
              aria-current={line.id === activeLine || undefined}
            >
              {/* Reserve room for bold text so cues cannot move or rewrap the other rows. */}
              <span className="showtime-lyric-sizing" aria-hidden="true">
                {line.line.text}
              </span>
              <span>{line.line.text}</span>
            </p>
          </div>
        ))}
        {instrumental && sectionChords.length > 0 && (
          <section className="showtime-instrumental">
            <h2>Instrumental chords</h2>
            {sectionProgress !== null && position && (
              <progress
                aria-label="Instrumental section progress"
                value={sectionProgress}
                max={position.section_bars}
              />
            )}
            <div className="showtime-chord-sequence">
              {sectionChords.map(({ entry, position }) => (
                <ShowtimeChordChip
                  key={entry.id}
                  entry={entry}
                  position={position}
                  current={entry.id === activeChord}
                />
              ))}
            </div>
          </section>
        )}
      </div>
    </main>
  );
}

export function Showtime({
  song,
  feed,
  runId,
  offsetMs,
  bypassSectionBpm,
  reference,
  referenceAtFrame,
  timingStatus,
  staleTimingStatus,
  connectionError,
  completed,
  controls,
  trailingControls,
  tabletControls,
  tabletSidebar = true,
  transportPaused,
  onExit,
}: {
  song: Song;
  feed: Pick<SongClockFeed, "read" | "readDelayed">;
  runId?: string;
  offsetMs: number;
  bypassSectionBpm: boolean;
  reference?: ReferenceInfo | null;
  referenceAtFrame?: () => ReferenceInfo | null;
  timingStatus?: string;
  staleTimingStatus?: string;
  connectionError: boolean;
  completed: boolean;
  controls?: ReactNode;
  trailingControls?: ReactNode;
  tabletControls?: (sectionId: string | undefined, browseAction: { label: string; toggle: () => void }) => ReactNode;
  tabletSidebar?: boolean;
  transportPaused?: boolean;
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
  const root = useRef<HTMLDivElement>(null);
  const latest = useRef({ reference, referenceAtFrame, connectionError });
  latest.current = { reference, referenceAtFrame, connectionError };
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
      const ref = latest.current.referenceAtFrame ? latest.current.referenceAtFrame() : latest.current.reference;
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
      const mappedClockRequired = !latest.current.referenceAtFrame || !ref?.position || ref.position.pending;
      const stale = !!runId && (latest.current.connectionError || (!audible && mappedClockRequired));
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
  const playbackSectionId =
    p?.phase === "song" && !completed ? p.section_id : null;
  const cue = completed ? null : sample.lyricCue;
  const cueLine = timeline.lines.find((line) => line.id === cue?.id);
  // Keep an early pickup's section on screen through any rest before its downbeat.
  const earlyPickup =
    cueLine &&
    playbackSectionId &&
    timeline.sections.findIndex(
      (span) => span.section.id === cueLine.sectionId,
    ) >
      timeline.sections.findIndex(
        (span) => span.section.id === playbackSectionId,
      );
  const sectionId =
    cueLine && (cue?.active || earlyPickup)
      ? cueLine.sectionId
      : playbackSectionId;
  const sectionLines = useMemo(
    () =>
      timeline.lines.filter(
        (line) => line.sectionId === sectionId && line.line.text?.trim(),
      ),
    [timeline, sectionId],
  );
  const { rows, sectionChords } = useMemo(() => {
    const inlineIds = new Set<string>();
    const rows = sectionLines.map((line): ShowtimeLyricRow => {
      const { start, end } = line;
      if (start === null || end === null || end <= start)
        return { line, chords: [] };
      // Show a sustained chord once. Later lines need a badge only for a change.
      const chords = [];
      for (const entry of chordsForLine(timeline, line)) {
        if (entry.start === null || inlineIds.has(entry.id)) continue;
        inlineIds.add(entry.id);
        // Allocate the space between badges by the fraction of the lyric's time elapsed.
        const fraction = Math.max(
          0,
          Math.min(1, (entry.start - start) / (end - start)),
        );
        chords.push({ entry, fraction });
      }
      return { line, chords };
    });
    if (rows.length) return { rows, sectionChords: [] };
    const span = timeline.sections.find(
      (item) => item.section.id === sectionId,
    );
    const sectionChords = timeline.chords
      .filter((chord) => chord.sectionId === sectionId)
      .sort((a, b) => (a.start ?? Infinity) - (b.start ?? Infinity))
      .map((entry) => {
        if (!span || entry.start === null)
          return { entry, position: "Untimed" };
        const offset = entry.start - span.start;
        const bar = Math.floor(offset);
        const beat = Number(((offset - bar) * span.pulses + 1).toFixed(2));
        return { entry, position: `Bar ${bar + 1} · Beat ${beat}` };
      });
    return { rows, sectionChords };
  }, [timeline, sectionId, sectionLines]);
  const hasUntimed = sectionLines.some((l) => l.start === null);
  const hasTimed = sectionLines.some((l) => l.start !== null);
  const lyricNote = hasUntimed
    ? hasTimed
      ? "Some lines are untimed"
      : "Line timing unavailable"
    : sectionLines.some(
          (line) => line.line.timing_review?.status === "unresolved",
        )
      ? "Some lyric timings need review"
      : sectionLines.some((line) => line.line.timing_review)
        ? "Researched lyric timing · estimate"
        : null;
  const chord = timeline.timedChords.find((c) => c.id === sample.chord);
  const nextChord = chord
    ? timeline.timedChords[timeline.timedChords.indexOf(chord) + 1]
    : undefined;
  const state = completed
    ? "Completed"
    : !runId
      ? "Ready"
      : (transportPaused ?? reference?.position?.paused)
        ? "Paused"
        : p?.phase === "count-in"
          ? "Count-in"
          : p?.phase === "completed"
            ? "Completed"
            : "Playing";
  const browseAction = { label: browse ? "Resume following" : "Browse lyrics", toggle: () => setBrowse(!browse) };
  return createPortal(
    <div
      ref={root}
      tabIndex={-1}
      role="dialog"
      aria-modal="true"
      aria-label="Showtime"
      className={`showtime-stage${tabletControls ? " showtime-stage-tablet" : ""}${tabletControls && tabletSidebar ? " showtime-stage-sidebar" : ""}`}
      onKeyDown={(e) => {
        if (e.defaultPrevented || (e.target instanceof Element && e.target.closest("dialog"))) return;
        if (e.key === "Escape") {
          e.preventDefault();
          if (document.fullscreenElement === root.current)
            void toggleFullscreen();
          else onExit();
        }
        if (e.key === "Tab") {
          const nodes = root.current?.querySelectorAll<HTMLElement>(
            'button:not(:disabled), input:not(:disabled), select:not(:disabled), a[href], [tabindex="0"]',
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
        {p?.bpm ? <span>{Number(p.bpm.toFixed(1))} BPM · {p.meter}</span> : null}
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
          ? staleTimingStatus || "Timing updates lost — holding last position"
          : connectionError
            ? "Connection unavailable"
            : fullscreenError
              ? "Could not change fullscreen mode"
              : p?.cue || timingStatus || " "}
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
      ) : rows.length || sectionChords.length ? (
        <ShowtimeSectionChart
          key={sectionId}
          rows={rows}
          sectionChords={sectionChords}
          activeLine={cue?.active ? cue.id : undefined}
          activeChord={sample.chord}
          position={p}
        />
      ) : (
        <main className="showtime-reading">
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
        {tabletControls ? tabletControls(p?.section_id, browseAction) : <>
          {controls}
          <button type="button" onClick={browseAction.toggle}>{browseAction.label}</button>
          <button onClick={onExit}>Exit Showtime</button>
          {trailingControls}
        </>}
        {!browse && lyricNote && (
          <small className="showtime-lyric-note">{lyricNote}</small>
        )}
      </footer>
    </div>,
    document.body,
  );
}
