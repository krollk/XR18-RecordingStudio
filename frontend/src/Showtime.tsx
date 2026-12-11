import { useToast } from "./Feedback";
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
import type { Song, SongPosition } from "./song-types";
import type { SongClockFeed } from "./song-clock";
import {
  lyricTimeline,
  lyricCueAt,
  chordCueAt,
  sectionPulses,
} from "./lyric-timeline";
import {
  referenceLyricPosition,
  referenceSongPosition,
  type ReferenceInfo,
} from "./useReferencePlayback";
import { PlaybackChart } from "./PlaybackChart";
import { PlaybackArrangement, type PracticeJump } from "./PlaybackArrangement";
import "./playback-stage.css";
type MeterBeat = Pick<SongPosition, "beat" | "beats" | "meter">;

const idleSample = {
  position: null,
  verifiedBeat: null,
  lyricCue: null,
  chord: null,
  chordRemaining: 0,
  stale: false,
  songStarted: false,
  openingLeadBars: 0,
};

export function Showtime({
  song,
  feed,
  runId,
  bypassSectionBpm,
  reference,
  referenceAtFrame,
  readMeterBeat,
  timingStatus,
  staleTimingStatus,
  connectionError,
  completed,
  controls,
  trailingControls,
  headerActions,
  phone = false,
  allowFullscreen = true,
  tabletControls,
  practiceJump,
  transportPaused,
  transportStatus,
  queueStatus,
  openingPending = false,
  leadInBars,
  onExit,
}: {
  song: Song;
  feed: Pick<SongClockFeed, "read">;
  runId?: string;
  bypassSectionBpm: boolean;
  reference?: ReferenceInfo | null;
  referenceAtFrame?: () => ReferenceInfo | null;
  readMeterBeat?: () => MeterBeat | null;
  timingStatus?: string;
  staleTimingStatus?: string;
  connectionError: boolean;
  completed: boolean;
  controls?: ReactNode;
  trailingControls?: ReactNode;
  headerActions?: ReactNode;
  phone?: boolean;
  allowFullscreen?: boolean;
  tabletControls?: (sectionId: string | undefined, browseAction: { label: string; toggle: () => void }) => ReactNode;
  practiceJump?: PracticeJump;
  transportPaused?: boolean;
  transportStatus?: string;
  queueStatus?: string;
  openingPending?: boolean;
  leadInBars?: number;
  onExit: () => void;
}) {
  const timeline = useMemo(
    () => lyricTimeline(song, bypassSectionBpm),
    [song, bypassSectionBpm],
  );
  const [browse, setBrowse] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const { show } = useToast();
  const [sample, setSample] = useState<{
    position: SongPosition | null;
    verifiedBeat: MeterBeat | null;
    lyricCue: ReturnType<typeof lyricCueAt>;
    chord: string | null;
    chordRemaining: number;
    stale: boolean;
    songStarted: boolean;
    openingLeadBars: number;
  }>(idleSample);
  const root = useRef<HTMLDivElement>(null);
  const latest = useRef({ reference, referenceAtFrame, readMeterBeat, connectionError });
  latest.current = { reference, referenceAtFrame, readMeterBeat, connectionError };
  useEffect(() => {
    const syncFullscreen = () => {
      setFullscreen(document.fullscreenElement === root.current);
    };
    document.addEventListener("fullscreenchange", syncFullscreen);
    return () =>
      document.removeEventListener("fullscreenchange", syncFullscreen);
  }, []);
  async function toggleFullscreen() {
    const stage = root.current;
    if (!stage) return;
    try {
      if (document.fullscreenElement === stage) await document.exitFullscreen();
      else await stage.requestFullscreen();
    } catch {
      show("Could not change fullscreen mode.", "error");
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
  useLayoutEffect(() => {
    let frame = 0;
    setBrowse(false);
    setSample(idleSample);
    if (!runId) return;
    const instrumentalSections = new Set(
      timeline.sections
        .filter(({ section }) => !section.lyrics.some((line) => line.text?.trim()))
        .map(({ section }) => section.id),
    );
    const tick = () => {
      const ref = latest.current.referenceAtFrame ? latest.current.referenceAtFrame() : latest.current.reference;
      const audible = reference !== undefined
        ? referenceSongPosition(song, ref ?? null)
        : feed.read(runId);
      const mappedPosition =
        reference !== undefined
          ? referenceLyricPosition(song, ref ?? null)
          : audible;
      const chordCue = mappedPosition && chordCueAt(timeline, mappedPosition);
      const mappedClockRequired = !latest.current.referenceAtFrame || !ref?.position || ref.position.pending;
      const stale = latest.current.connectionError || (!audible && mappedClockRequired);
      const meterBeat = latest.current.readMeterBeat?.();
      setSample((old) => {
        const next = stale
            ? { ...old, stale: true }
            : {
                verifiedBeat: meterBeat ? {beat: meterBeat.beat, beats: meterBeat.beats, meter: meterBeat.meter} : old.verifiedBeat,
                position: audible
                  ? { ...audible, beat_fraction: undefined }
                  : null,
                lyricCue: mappedPosition ? lyricCueAt(timeline, mappedPosition) : null,
                chord: chordCue?.id ?? null,
                chordRemaining:
                  chordCue && instrumentalSections.has(chordCue.sectionId)
                    ? chordCue.remaining
                    : 0,
                stale: false,
                songStarted: old.songStarted || audible?.phase === "song",
                openingLeadBars: audible?.phase === "count-in" && !ref?.position?.count_in?.isolated &&
                  (!audible.section_id || audible.section_id === song.arrangement?.sections[0]?.id)
                  ? audible.count_in_bars : old.openingLeadBars,
              };
        return JSON.stringify(old) === JSON.stringify(next) ? old : next;
      });
      frame = requestAnimationFrame(tick);
    };
    tick();
    return () => cancelAnimationFrame(frame);
  }, [song, timeline, feed, runId, reference !== undefined]);
  const p = sample.position;
  const sections = song.arrangement?.sections;
  const counting = p?.phase === "count-in";
  const opening = !completed && (!runId || counting || (!p && !sample.songStarted));
  const openingSection = (counting && sections?.find(s => s.id === p.section_id)) || sections?.[0];
  const playbackSectionId =
    p?.phase === "song" && !completed ? p.section_id : opening ? openingSection?.id : null;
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
  const sectionLines = timeline.lines.filter(line => line.sectionId === sectionId && line.line.text?.trim());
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
    : opening ? timeline.timedChords.find(c => c.sectionId === openingSection?.id) : undefined;
  const state = queueStatus ?? (completed
    ? "Completed"
    : !runId
      ? "Ready"
      : (transportPaused ?? reference?.position?.paused)
        ? "Paused"
        : p?.phase === "count-in"
          ? "Count-in"
          : p?.phase === "completed"
            ? "Completed"
            : "Playing");
  const notice = transportStatus || (sample.stale ? staleTimingStatus ?? "Timing updates lost — holding last position"
    : connectionError ? staleTimingStatus ?? "Connection unavailable"
    : p?.cue || timingStatus || (reference !== undefined ? "Reference playback" : "Live band"));
  const currentSpan = timeline.sections.find(s => s.section.id === p?.section_id) ?? timeline.sections[0];
  const meter = readMeterBeat ? sample.verifiedBeat : p;
  const displaySection = opening ? openingSection : currentSpan?.section;
  const signature = meter?.meter || displaySection?.meter || song.meter;
  const openingBeats = sections?.length ? sectionPulses(song, sections[0]) : 0;
  const pulses = meter?.beats || currentSpan?.pulses || openingBeats;
  const beat = !completed && p?.phase !== "completed" ? meter?.beat ?? 0 : 0;
  const firstBeat = Math.floor(Math.max(0, beat - 1) / 4) * 4 + 1;
  const headerSection = opening ? openingSection?.name : p?.section_name;
  const bpm = p?.bpm || (opening ? (!bypassSectionBpm && openingSection?.bpm) || song.bpm : null);
  const nextSection = counting ? openingSection?.name : p?.upcoming || (sections && playbackSectionId
    ? sections[sections.findIndex(s => s.id === playbackSectionId) + 1]?.name : null);
  const browseAction = { label: browse ? "Resume following" : "Browse lyrics", toggle: () => setBrowse(!browse) };
  return createPortal(
    <div
      ref={root}
      tabIndex={-1}
      role="dialog"
      aria-modal="true"
      aria-label={practiceJump ? "Practice" : "Showtime"}
      className={`showtime-stage playback-stage${tabletControls ? " showtime-stage-tablet" : ""}${phone ? " showtime-phone" : ""}`}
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
      <header className="playback-header">
        <div className="playback-identity"><h1 title={song.title}>{song.title}</h1>
          <div className="playback-subline"><span>{state}</span><span aria-hidden="true">·</span>
            <span className="showtime-notice" role="status" title={notice}>{notice}</span></div>
        </div>
        <div className="playback-meter" role="img" aria-label={beat ? `${signature || ""}, beat ${beat} of ${pulses}` : "Awaiting beat"}>
          <b>{signature || "—"}</b>
          {Array.from({length: Math.max(0, Math.min(4, pulses - firstBeat + 1))}, (_, i) => firstBeat+i).map(n =>
            <span key={n} className={n === beat ? "is-beat" : undefined} data-downbeat={n === 1}>{n}</span>)}
        </div>
        <div className="playback-section-meta">
          <div><strong>{counting ? "Lead-in" : headerSection || (opening ? "" : "Awaiting song position")}</strong>
            {p?.phase === "song" ? <span>Bar {p.section_bar}/{p.section_bars}</span> :
              opening && !counting && !!openingSection?.bars && <span>{openingSection.bars} bars</span>}</div>
          <div className="playback-subline">{!!bpm && <span>{Number(bpm.toFixed(1))} BPM</span>}
            {nextSection && <span title={nextSection}>Next: {nextSection}</span>}</div>
        </div>
      </header>
      {sections?.length ? <PlaybackArrangement sections={sections} position={p} completed={completed}
        leadInBars={sample.openingLeadBars || leadInBars || 0} openingBeats={openingBeats}
        practiceJump={practiceJump && { available: practiceJump.available, jump: id => { practiceJump.jump(id); setBrowse(false); } }}/> : null}
      {openingPending ? <main className="showtime-reading"><p role="status">Loading opening chart…</p></main>
      : (sectionId || browse) && !completed && p?.phase !== "completed" ? (
        <PlaybackChart timeline={timeline} sections={sections} sectionId={sectionId ?? null} activeLine={cue?.active ? cue.id : null}
          showSectionStart={opening && !cue?.active}
          cueLineId={cue?.id ?? null} activeChord={sample.chord} chordRemaining={sample.chordRemaining}
          following={!browse} onBrowse={() => setBrowse(true)}/>
      ) : (
        <main className="showtime-reading"><div className="showtime-fallback">
          <h2>{completed || p?.phase === "completed" ? "Song complete" : !runId ? "Ready to play"
            : "Timing unavailable"}</h2>
          {runId && <small>Follow the section and beat indicators</small>}
        </div></main>
      )}
      <footer className="playback-footer">
        <button className="playback-follow" type="button" aria-label={browse ? "Resume following" : "Pause following"} aria-pressed={!browse} onClick={browseAction.toggle}>
          {browse ? "Resume following" : "Following"}</button>
        <div className="showtime-controls">
          {tabletControls ? tabletControls(p?.section_id, browseAction) : <>
            {controls}<button onClick={onExit}>Exit Showtime</button>{trailingControls}
          </>}
        </div>
        <div className="playback-footer-side">
          <div className="showtime-chords"><span>Chord <strong>{chord?.chord.chord || "—"}</strong></span>
            <span>Next <strong>{nextChord?.chord.chord || "—"}</strong></span></div>
        {allowFullscreen && document.fullscreenEnabled && (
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
        {headerActions}
        </div>
        {(lyricNote || chord?.chord.timing_review?.status === "unresolved" || chord?.chord.timing_basis === "estimated") &&
          <small className="showtime-lyric-note">{[lyricNote, chord?.chord.timing_review?.status === "unresolved" ? "Chord needs review"
            : chord?.chord.timing_basis === "estimated" ? "Estimated chord alignment" : null].filter(Boolean).join(" · ")}</small>}
      </footer>
    </div>,
    document.body,
  );
}
