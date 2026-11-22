import { useContext, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type ClipboardEvent, type KeyboardEvent, type MouseEvent, type PointerEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { ArrowLeftToLine, ArrowRightToLine, Minus, Pause, Pencil, Play, Plus, Square } from "lucide-react";
import { api } from "./api";
import type { SongLibrary, SongOptions } from "./song-types";
import { useTimelineMixer, type ListeningRange } from "./useTimelineMixer";
import { StemButtons, StemLevelControls } from "./StemControls";
import { TransportIconButton } from "./PlaybackButtons";
import { TimelineSaveTarget } from "./TimelineDialog";
import {
  addChord,
  captureChordPattern,
  chordSpan,
  formatChordProgression,
  parseChordProgression,
  previewChordCopy,
  previewChordPattern,
  previewUnplacedMarker,
  applyChordCopy,
  moveMarker,
  placementIssue,
  musicalLabel,
  musicalPosition,
  recordingTime,
  removeChord,
  selectChordRange,
  snapTime,
  type ChordPattern,
  type TimelineChord,
  type TimelineData,
  type TimelineDraft,
  type TimelineLyric,
  type UnplacedMarker,
} from "./timing-timeline";
import "./timing-timeline.css";

type SavedTimeline = Omit<TimelineData, "audio" | "start_seconds" | "end_seconds" | "peaks">;
export type TimelineDraftChange = (dirty: boolean, discard?: () => void) => void;

const markerLanes = {
  chords: { top: 195, height: 70 },
  lyrics: { top: 295, height: 60 },
};

function isNativeEditing(target: EventTarget) {
  if (!(target instanceof Element)) return false;
  if (target instanceof HTMLInputElement) return !["button", "checkbox", "radio", "range", "reset", "submit"].includes(target.type);
  return !!target.closest('textarea, [contenteditable]:not([contenteditable="false"])');
}

function chordKey(chord: TimelineChord) {
  return JSON.stringify([chord.chord, chord.start?.toFixed(7), chord.end?.toFixed(7), chord.note]);
}

function carryChordDraft(draft: TimelineChord[], baseline: TimelineChord[], saved: TimelineChord[]) {
  if (JSON.stringify(draft) === JSON.stringify(baseline)) return saved;
  const matches = new Map<string, TimelineChord[]>();
  const savedIds = new Set(saved.map(chord => chord.id));
  for (const chord of saved) {
    const key = chordKey(chord);
    const group = matches.get(key);
    if (group) group.push(chord);
    else matches.set(key, [chord]);
  }
  const originals = new Map(baseline.map(chord => [chord.id, chord]));
  const updated = new Map(baseline.map(chord => [chord.id, matches.get(chordKey(chord))?.shift()]));
  return draft.map(chord => {
    const original = originals.get(chord.id);
    const canonical = updated.get(chord.id);
    if (canonical && original && chordKey(chord) === chordKey(original)) return canonical;
    const id = canonical?.id ?? (savedIds.has(chord.id) ? `draft-${crypto.randomUUID()}` : chord.id);
    return id === chord.id ? chord : { ...chord, id };
  });
}

export function TimingTimeline({
  jobId,
  sectionId,
  revision,
  disabled,
  initialData,
  onSaved,
  onClose,
  onDraftChange,
  renderResearch,
  mixerOptions,
  mixerStemsReady,
  initialLane = "chords",
}: {
  jobId: string;
  sectionId: string;
  revision: string;
  disabled: boolean;
  initialData?: TimelineData;
  onSaved: (library: SongLibrary) => void;
  onClose?: () => void;
  onDraftChange?: TimelineDraftChange;
  renderResearch?: (draftChanged: boolean, locked: boolean) => ReactNode;
  mixerOptions?: SongOptions;
  mixerStemsReady?: boolean;
  initialLane?: "chords" | "lyrics";
}) {
  const identity = `${jobId}:${sectionId}:${revision}`;
  const [loaded, setLoaded] = useState<{ identity: string; data: TimelineData } | null>(null);
  const ownSave = useRef<string | null>(null);
  // Never mount a new-revision draft using the previous request's proposals.
  // Effects run after render; clearing data only in the effect is too late.
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const initial = attempt === 0 ? initialData : undefined;
  const data = loaded?.identity === identity ? loaded.data : initial ?? null;
  useEffect(() => {
    if (initial || ownSave.current === `${identity}:${attempt}`) return;
    let stopped = false;
    setLoaded(null);
    setError("");
    api<TimelineData>("songs", {
      action: "timing-repair-timeline",
      id: jobId,
      section_id: sectionId,
      revision,
    })
      .then((v) => {
        if (!stopped) setLoaded({ identity, data: v });
      })
      .catch((e) => {
        if (!stopped) setError(String(e));
      });
    return () => {
      stopped = true;
    };
  }, [jobId, sectionId, revision, attempt, initial]);
  return (
    <div
      className="timing-workbench"
      role="region"
      aria-label="Waveform listening review"
    >
      <div className="tw-heading">
        <strong>Listening workbench{data ? ` · ${data.name}` : ""}</strong>
        {onClose && <button onClick={onClose}>Close timeline</button>}
      </div>
      {error ? (
        <p role="alert">
          {error}{" "}
          <button onClick={() => setAttempt((n) => n + 1)}>
            Retry waveform
          </button>
        </p>
      ) : !data ? (
        <p role="status">Preparing the recording waveform…</p>
      ) : (
        <Workbench
          key={`${jobId}:${sectionId}`}
          data={data}
          jobId={jobId}
          revision={revision}
          disabled={disabled}
          onSaved={(saved, timeline) => {
            const nextIdentity = `${jobId}:${sectionId}:${saved.revision}`;
            ownSave.current = `${nextIdentity}:${attempt}`;
            setLoaded({identity: nextIdentity, data: {...data, ...timeline}});
            onSaved(saved);
          }}
          initialLane={initialLane}
          onDraftChange={onDraftChange}
          renderResearch={renderResearch}
          mixerOptions={mixerOptions}
          mixerStemsReady={mixerStemsReady}
        />
      )}
    </div>
  );
}

function Workbench({
  data,
  jobId,
  revision,
  disabled,
  onSaved,
  initialLane,
  onDraftChange,
  renderResearch,
  mixerOptions,
  mixerStemsReady,
}: {
  data: TimelineData;
  jobId: string;
  revision: string;
  disabled: boolean;
  onSaved: (v: SongLibrary, timeline: SavedTimeline) => void;
  onDraftChange?: TimelineDraftChange;
  renderResearch?: (draftChanged: boolean, locked: boolean) => ReactNode;
  mixerOptions?: SongOptions;
  mixerStemsReady?: boolean;
  initialLane: "chords" | "lyrics";
}) {
  const saveTarget = useContext(TimelineSaveTarget);
  const discardWarningId = useId();
  const cacheKey = `xr18-timeline-v2:${jobId}:${data.section_id}:${revision}`;
  const initial: TimelineDraft = useMemo(
    () => ({ chords: data.chords, lyrics: data.lyrics }),
    [data],
  );
  const [draft, setDraft] = useState<TimelineDraft>(() => {
    try {
      const cached = JSON.parse(localStorage.getItem(cacheKey) || "null");
      if (
        cached &&
        (cached.chords === null || Array.isArray(cached.chords)) &&
        (cached.lyrics === null || (Array.isArray(cached.lyrics) && cached.lyrics.length === data.lyrics.length))
      )
        return { chords: cached.chords ?? initial.chords, lyrics: cached.lyrics ?? initial.lyrics };
    } catch {
      /* Storage can be unavailable. */
    }
    return initial;
  });
  const [past, setPast] = useState<TimelineDraft[]>([]),
    [future, setFuture] = useState<TimelineDraft[]>([]);
  const [selected, setSelected] = useState(
    (initialLane === "lyrics" ? draft.lyrics[0]?.id : draft.chords[0]?.id) ||
      draft.chords[0]?.id ||
      draft.lyrics[0]?.id ||
      "",
  );
  const chordSymbol = useRef<HTMLInputElement>(null);
  const inlineSymbol = useRef<HTMLInputElement>(null);
  const [inlineChordId, setInlineChordId] = useState<string>();
  const [rangeStart, setRangeStart] = useState<string>();
  const [markerNotice, setMarkerNotice] = useState("");
  const [placementNotice, setPlacementNotice] = useState("");
  const [seekBar, setSeekBar] = useState("1");
  const [seekPulse, setSeekPulse] = useState("1");
  const [chordFocusRequest, setChordFocusRequest] = useState(0);
  useLayoutEffect(() => {
    const input = chordSymbol.current;
    if (!chordFocusRequest || !input || input.disabled) return;
    input.focus();
    input.select();
  }, [chordFocusRequest]);
  useLayoutEffect(() => {
    if (!inlineChordId) return;
    inlineSymbol.current?.focus({ preventScroll: true });
    inlineSymbol.current?.select();
  }, [inlineChordId]);
  const [snap, setSnap] = useState("free"),
    [zoom, setZoom] = useState(1),
    [offset, setOffset] = useState(0);
  const [position, setPosition] = useState(data.start_seconds),
    [browserPlaying, setPlaying] = useState(false);
  const [browserOutput, setBrowserOutput] = useState(false);
  const [mixerError, setMixerError] = useState("");
  const mixer = useTimelineMixer(jobId, data.section_id, revision, mixerOptions, !!mixerStemsReady, setPosition, setMixerError);
  const mixerOutput = !!mixerOptions && !browserOutput;
  const canMixStems = mixerOutput && (mixer.active ? mixer.stemsAvailable : mixerStemsReady);
  const playing = mixerOutput ? mixer.playing : browserPlaying;
  const [loop, setLoop] = useState<{ start: number; end: number } | null>(null),
    [looping, setLooping] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [copySourceId, setCopySourceId] = useState("");
  const [copyBar, setCopyBar] = useState(1);
  const [paste, setPaste] = useState<{ pattern: ChordPattern; offset: number }>();
  const copySource = data.copy_sources?.find(s => s.id === copySourceId);
  const copyPreview = useMemo(() => paste ? previewChordPattern(paste.pattern, data, paste.offset)
    : copySource ? previewChordCopy(copySource, data, copyBar) : null, [paste, copySource, data, copyBar]);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const [drag, setDrag] = useState<{
    id?: string;
    edge: "start" | "end";
    origin: number;
    value: number;
    before: TimelineDraft;
  } | null>(null);
  const dragRef = useRef<typeof drag>(null),
    audio = useRef<HTMLAudioElement>(null);
  const cardGesture = useRef<{
    marker: UnplacedMarker;
    button: HTMLButtonElement;
    pointerId: number;
    x: number;
    y: number;
    moved: boolean;
  } | null>(null);
  const suppressCardClick = useRef(false);
  const [cardPreview, setCardPreview] = useState<{
    marker: UnplacedMarker;
    result: ReturnType<typeof previewUnplacedMarker> | null;
  } | null>(null);
  const [hoveredLyric, setHoveredLyric] = useState<string>();
  const [focusedLyric, setFocusedLyric] = useState<string>();
  const waveform = useRef<SVGSVGElement>(null);
  const auditionEnd = useRef<number | null>(null);
  const shortcutsId = useId();
  const panelId = useId();
  const clipboardRequest = useRef(0);
  const [width, setWidth] = useState(1000);
  useEffect(() => {
    const element = waveform.current;
    if (!element) return;
    const observer = new ResizeObserver((entries) =>
      setWidth(Math.max(1, entries[0].contentRect.width)),
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  const locked = busy || disabled;
  useLayoutEffect(() => () => { clipboardRequest.current++; }, [locked, revision]);
  useLayoutEffect(() => {
    if (cardGesture.current) cancelCardDrag();
  }, [locked, revision]);
  const duration = data.end_seconds - data.start_seconds,
    span = duration / zoom;
  const start = data.start_seconds + Math.min(offset, duration - span),
    end = start + span;
  const x = (t: number) => ((t - start) / span) * width;
  const ticks = useMemo(
    () => [...new Set(data.segments.flatMap((s) => [s.from, s.to]))].flatMap((pos) => {
      const t = recordingTime(pos, data.segments);
      return t !== null && t >= data.start_seconds && t <= data.end_seconds ? [{ pos, t }] : [];
    }),
    [data.segments, data.start_seconds, data.end_seconds],
  );
  const activeChord = draft.chords.find((c) => c.id === selected),
    activeLyric = draft.lyrics.find((l) => l.id === selected);
  const active = activeChord || activeLyric;
  const unplacedChords = useMemo(() => draft.chords.filter(c => !chordSpan(c, data)), [draft.chords, data]);
  const unplacedChordIds = useMemo(() => new Set(unplacedChords.map(c => c.id)), [unplacedChords]);
  const activeUnplaced = activeChord ? unplacedChordIds.has(activeChord.id) : activeLyric?.start === null;
  const unplacedLyrics = draft.lyrics.filter(l => l.start === null);
  const lyricTip = unplacedLyrics.find(line => line.id === (hoveredLyric ?? focusedLyric));
  const inlineChord = inlineChordId ? draft.chords.find(c => c.id === inlineChordId) : undefined;
  const selectedChords = useMemo(() => selectChordRange(draft.chords, rangeStart ?? selected, selected),
    [draft.chords, rangeStart, selected]);
  const rangeIds = useMemo(() => rangeStart ? new Set(selectedChords.map(c => c.id)) : null,
    [rangeStart, selectedChords]);
  const changed = useMemo(
    () => JSON.stringify(draft) !== JSON.stringify(initial),
    [draft, initial],
  );
  useEffect(() => {
    onDraftChange?.(changed, changed ? () => localStorage.removeItem(cacheKey) : undefined);
    return () => onDraftChange?.(false);
  }, [changed, cacheKey, onDraftChange]);
  const acceptedChords = !!data.accepted?.chords && JSON.stringify(draft.chords) === JSON.stringify(initial.chords);
  const acceptedLyrics = !!data.accepted?.lyrics && JSON.stringify(draft.lyrics) === JSON.stringify(initial.lyrics);
  const pendingChords = !acceptedChords || unplacedChords.length > 0;
  useEffect(() => {
    try {
      localStorage.setItem(cacheKey, JSON.stringify(draft));
    } catch {
      /* Keep the in-memory draft. */
    }
  }, [cacheKey, draft]);
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (changed) {
        event.preventDefault();
        event.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [changed]);
  useEffect(() => {
    if (locked) audio.current?.pause();
  }, [locked]);
  useEffect(() => {
    if (!browserPlaying) return;
    let frame = 0,
      lastDraw = 0;
    const tick = (now: number) => {
      const player = audio.current;
      if (!player) return;
      let t = data.start_seconds + player.currentTime;
      if (auditionEnd.current !== null && t >= auditionEnd.current) {
        player.pause();
        seek(auditionEnd.current);
        return;
      }
      if (auditionEnd.current === null && looping && loop && (t >= loop.end || t < loop.start - 0.03)) {
        player.currentTime = loop.start - data.start_seconds;
        t = loop.start;
      }
      if (now - lastDraw >= 33) {
        setPosition(t);
        lastDraw = now;
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [browserPlaying, looping, loop, data.start_seconds]);
  function commit(value: TimelineDraft, before = draft) {
    if (locked || JSON.stringify(value) === JSON.stringify(before)) return;
    setPast((p) => [...p.slice(-99), before]);
    setFuture([]);
    setDraft(value);
    setError("");
    setPlacementNotice("");
  }
  function commitPlacement(value: TimelineDraft, before = draft) {
    const issue = placementIssue(before, value, data);
    if (issue) {
      setPlacementNotice(issue);
      return false;
    }
    commit(value, before);
    return true;
  }
  function placeMarker(id: string, edge: "start" | "end", time: number, before = draft) {
    commitPlacement(moveMarker(before, id, edge, time, data), before);
  }
  function undo() {
    const value = past.at(-1);
    if (!value || locked) return;
    setFuture((f) => [draft, ...f]);
    setPast((p) => p.slice(0, -1));
    setDraft(value);
    setPlacementNotice("");
    setMarkerNotice("");
  }
  function redo() {
    const value = future[0];
    if (!value || locked) return;
    setPast((p) => [...p, draft]);
    setFuture((f) => f.slice(1));
    setDraft(value);
    setPlacementNotice("");
    setMarkerNotice("");
  }
  function listeningRange(repeat: { start: number; end: number } | null): ListeningRange {
    return repeat ? { ...repeat, loop: true } : { start: data.start_seconds, end: data.end_seconds, loop: false };
  }
  function seek(t: number, repeat = looping ? loop : null) {
    if (mixerOutput && mixer.busy) return;
    auditionEnd.current = null;
    setPlacementNotice("");
    const value = Math.max(data.start_seconds, Math.min(data.end_seconds, t));
    setPosition(value);
    if (audio.current) audio.current.currentTime = value - data.start_seconds;
    if (mixerOutput) {
      const insideLoop = repeat && value >= repeat.start && value < repeat.end;
      if (repeat && !insideLoop) setLooping(false);
      void mixer.move(value, listeningRange(insideLoop ? repeat : null));
    }
  }
  function showTime(t: number) {
    setOffset(Math.max(0, Math.min(duration - span, t - data.start_seconds - span / 2)));
  }
  function seekBeat(direction: -1 | 1) {
    const current = playing && audio.current ? data.start_seconds + audio.current.currentTime : position;
    const candidates = ticks.filter(({ t }) => (t - current) * direction > 1e-4);
    const beat = direction === 1 ? candidates[0] : candidates.at(-1);
    if (!beat) return;
    seekInView(beat.t);
  }
  function seekInView(time: number) {
    if (looping && loop && (time < loop.start || time >= loop.end)) setLooping(false);
    seek(time);
    if (time < start || time > end) showTime(time);
  }
  function goToBeat() {
    if (locked) return;
    const bar = Number(seekBar), beat = Number(seekPulse);
    if (!seekBar.trim() || !Number.isInteger(bar) || bar < 0 || bar > data.bars ||
        !Number.isFinite(beat) || beat < 1 || beat >= data.pulses + 1) {
      setPlacementNotice(`Enter a section bar from 1 to ${data.bars} (0 for a mapped pickup) and a beat within the bar.`);
      return;
    }
    const target = recordingTime(bar - 1 + (beat - 1) / data.pulses, data.segments);
    if (target === null || !data.segments.some(segment => segment.start <= target && target < segment.end)) {
      setPlacementNotice("That beat has no reference timing. Choose another bar or beat.");
      return;
    }
    seekInView(target);
    waveform.current?.focus();
  }
  async function play() {
    if (locked || mixer.busy) return;
    if (mixerOutput) {
      const range = listeningRange(looping ? loop : null);
      const at = position >= range.start && position < range.end - .001 ? position : range.start;
      await mixer.toggle(at, range);
      return;
    }
    const player = audio.current;
    if (!player) return;
    if (!player.paused) {
      player.pause();
      return;
    }
    if (looping && loop && (position < loop.start || position >= loop.end))
      seek(loop.start);
    try {
      await player.play();
    } catch {
      setError("The recording could not play. Try Play again.");
    }
  }
  const snapped = (t: number) => snapTime(t, data.segments, data.pulses, snap);
  const playheadTime = snapped(position);
  const occupiedChord = draft.chords.find(c => c.start !== null && Math.abs(c.start - playheadTime) < 0.001);
  const addChordLabel = occupiedChord
    ? `Edit ${occupiedChord.chord || "chord"} at playhead`
    : "Add chord at playhead";
  function renameChord(id: string, chord: string) {
    commit({ ...draft, chords: draft.chords.map(c => c.id === id ? { ...c, chord } : c) });
  }
  function selectMarker(id: string) {
    setSelected(id);
    setPlacementNotice("");
    if (!locked && draft.chords.some(chord => chord.id === id)) {
      setChordFocusRequest(request => request + 1);
    }
  }
  function selectUnplaced(id: string) {
    setRangeStart(undefined);
    setPlacementNotice("");
    setSelected(id);
  }
  function nextUnplaced() {
    const index = draft.chords.findIndex(c => c.id === selected);
    const next = draft.chords.slice(index + 1).find(c => unplacedChordIds.has(c.id)) ?? unplacedChords[0];
    if (next) selectUnplaced(next.id);
  }
  function copySelection() {
    const pattern = captureChordPattern(selectedChords, data);
    if (!pattern || pattern.chords.some(({ chord }) => !chord.trim() || chord.trim() === "?" || chord.trim().length > 32)) {
      setMarkerNotice("Choose named chords with complete timing and no overlapping regions.");
      return null;
    }
    return formatChordProgression(pattern);
  }
  function reportCopy() {
    setMarkerNotice(`Copied ${selectedChords.length} ${selectedChords.length === 1 ? "chord" : "chords"} to the clipboard.`);
  }
  function previewPaste(text: string, time: number) {
    setPaste(undefined);
    setCopySourceId("");
    const pattern = parseChordProgression(text);
    if (!pattern) {
      setMarkerNotice("The clipboard does not contain a timed XR18 chord progression.");
      return;
    }
    const offset = musicalPosition(time, data.segments);
    if (offset === null) {
      setMarkerNotice("Move the playhead to a mapped beat before pasting.");
      return;
    }
    setMarkerNotice("");
    setPaste({ pattern, offset });
  }
  function copyShortcut(event: ClipboardEvent<HTMLElement>) {
    if (locked || dragRef.current || cardGesture.current || !selectedChords.length || event.defaultPrevented ||
        isNativeEditing(event.target) || document.getSelection()?.isCollapsed === false) return;
    const text = copySelection();
    if (text === null) return;
    event.clipboardData.setData("text/plain", text);
    event.preventDefault();
    reportCopy();
  }
  function pasteShortcut(event: ClipboardEvent<HTMLElement>) {
    if (locked || dragRef.current || cardGesture.current || event.defaultPrevented || isNativeEditing(event.target) ||
        document.getSelection()?.isCollapsed === false) return;
    event.preventDefault();
    clipboardRequest.current++;
    previewPaste(event.clipboardData.getData("text/plain"), playheadTime);
  }
  async function copyProgression() {
    const text = copySelection();
    if (text === null) return;
    try {
      await navigator.clipboard.writeText(text);
      reportCopy();
    } catch {
      setMarkerNotice("Use Ctrl+C or ⌘C with the waveform focused to copy.");
    }
  }
  async function pasteFromClipboard() {
    const request = ++clipboardRequest.current;
    try {
      const text = await navigator.clipboard.readText();
      if (request === clipboardRequest.current) previewPaste(text, playheadTime);
    } catch {
      if (request === clipboardRequest.current) {
        setMarkerNotice("Use Ctrl+V or ⌘V with the waveform focused to paste.");
      }
    }
  }
  function historyShortcut(event: KeyboardEvent<HTMLElement>) {
    if (locked || dragRef.current || cardGesture.current || event.defaultPrevented || event.nativeEvent.isComposing ||
        isNativeEditing(event.target) || event.altKey || event.ctrlKey === event.metaKey) return;
    const key = event.key.toLowerCase();
    const action = key === "z" ? (event.shiftKey ? redo : undo) :
      key === "y" && event.ctrlKey && !event.shiftKey ? redo : null;
    if (!action) return;
    event.preventDefault();
    if (!event.repeat) action();
  }
  function applyPreview() {
    if (locked || !copyPreview || copyPreview.error) return;
    const id = `copy-${crypto.randomUUID()}`;
    const copied = applyChordCopy(draft, copyPreview, id);
    if (copied.chords.length > 512) {
      setMarkerNotice("Use at most 512 chord changes.");
      return;
    }
    if (!commitPlacement(copied)) return;
    setSelected(`${id}-0`);
    setRangeStart(undefined);
    setCopySourceId("");
    setPaste(undefined);
    setMarkerNotice("Progression applied to the draft. Use Undo edit to revert it.");
  }
  function selectThrough(id: string) {
    setRangeStart(rangeStart ?? activeChord?.id ?? id);
    setSelected(id);
    waveform.current?.focus({ preventScroll: true });
  }
  function audition(marker: TimelineChord | TimelineLyric) {
    if (locked || mixer.busy || (!mixerOutput && !audio.current) || marker.start === null) return;
    const onset = marker.start;
    const sectionEnd = recordingTime(data.bars, data.segments) ?? data.end_seconds;
    const finish = "chord" in marker ? marker.end :
      Math.min(sectionEnd, ...draft.lyrics.flatMap(line => line.start !== null && line.start > onset ? [line.start] : []));
    if (finish === null || finish <= onset) {
      setPlacementNotice("This marker needs a playable start and end.");
      return;
    }
    setPlacementNotice("");
    setSelected(marker.id);
    setLooping(false);
    const ending = Math.min(finish, data.end_seconds);
    if (onset < start || onset > end) showTime(onset);
    if (mixerOutput) {
      void mixer.listen(onset, { start: onset, end: ending, loop: false });
      return;
    }
    seek(onset);
    auditionEnd.current = ending;
    void audio.current?.play().catch(() => setPlacementNotice("The recording could not play. Try again."));
  }
  function contextMenu(e: MouseEvent<SVGSVGElement>) {
    if (locked || e.button !== 2 || (e.target as Element).closest("input")) return;
    const id = (e.target as Element).closest("[data-marker]")?.getAttribute("data-marker");
    const rect = e.currentTarget.getBoundingClientRect();
    const y = (e.clientY - rect.top) * 360 / rect.height;
    const t = pointerTime(e);
    let marker: TimelineChord | TimelineLyric | undefined;
    if (id) marker = draft.chords.find(c => c.id === id) ?? draft.lyrics.find(l => l.id === id);
    else if (y >= 195 && y <= 265) {
      marker = draft.chords.find(c => c.start !== null && c.end !== null && c.start <= t && t < c.end);
    } else if (y >= 295) {
      let latest = -Infinity;
      for (const line of draft.lyrics) {
        if (line.start === null || line.start > t || line.start <= latest) continue;
        latest = line.start;
        marker = line;
      }
    }
    if (!marker) return;
    e.preventDefault();
    setRangeStart(undefined);
    waveform.current?.focus({ preventScroll: true });
    audition(marker);
  }
  function pointerTime(e: MouseEvent<SVGSVGElement>) {
    const rect = e.currentTarget.getBoundingClientRect();
    return Math.max(
      data.start_seconds,
      Math.min(
        data.end_seconds,
        start + ((e.clientX - rect.left) / rect.width) * span,
      ),
    );
  }
  function cardDropPreview(marker: UnplacedMarker, clientX: number, clientY: number) {
    const svg = waveform.current;
    if (!svg?.contains(document.elementFromPoint(clientX, clientY))) return null;
    const screen = svg.getScreenCTM();
    if (!screen) return null;
    const point = new DOMPoint(clientX, clientY).matrixTransform(screen.inverse());
    const lane = markerLanes[marker.lane];
    if (point.x < 0 || point.x > width || point.y < lane.top || point.y > lane.top + lane.height) return null;
    return previewUnplacedMarker(draft, marker, snapped(start + (point.x / width) * span), data);
  }
  function startCardDrag(event: PointerEvent<HTMLButtonElement>, marker: UnplacedMarker) {
    if (locked || event.button !== 0 || !event.isPrimary || cardGesture.current || dragRef.current) return;
    const button = event.currentTarget;
    suppressCardClick.current = false;
    cardGesture.current = { marker, button, pointerId: event.pointerId, x: event.clientX, y: event.clientY, moved: false };
    button.focus({ preventScroll: true });
    button.setPointerCapture(event.pointerId);
  }
  function moveCardDrag(event: PointerEvent<HTMLButtonElement>) {
    const gesture = cardGesture.current;
    if (!gesture || gesture.pointerId !== event.pointerId || locked) return;
    if (!gesture.moved && Math.hypot(event.clientX - gesture.x, event.clientY - gesture.y) < 6) return;
    if (!gesture.moved) setPlacementNotice("");
    gesture.moved = true;
    suppressCardClick.current = true;
    setCardPreview({ marker: gesture.marker, result: cardDropPreview(gesture.marker, event.clientX, event.clientY) });
  }
  function cancelCardDrag() {
    const gesture = cardGesture.current;
    cardGesture.current = null;
    setCardPreview(null);
    if (gesture?.button.hasPointerCapture(gesture.pointerId)) gesture.button.releasePointerCapture(gesture.pointerId);
  }
  function finishCardDrag(event: PointerEvent<HTMLButtonElement>) {
    const gesture = cardGesture.current;
    if (!gesture || gesture.pointerId !== event.pointerId) return;
    cancelCardDrag();
    if (!gesture.moved || locked) return;
    const { marker } = gesture;
    const result = cardDropPreview(marker, event.clientX, event.clientY);
    if (!result?.draft) {
      setPlacementNotice(result?.error || `Drop this card on the ${marker.lane === "chords" ? "Chords" : "Lyrics"} lane.`);
      return;
    }
    selectUnplaced(marker.id);
    waveform.current?.focus({ preventScroll: true });
    commit(result.draft);
  }
  function markerCard(marker: UnplacedMarker, label: string, accessibleName: string) {
    const lyric = marker.lane === "lyrics";
    return <button key={marker.id} type="button" className="tw-marker-card" aria-label={accessibleName}
      aria-pressed={selected === marker.id} disabled={locked}
      onClick={event => {
        if (!suppressCardClick.current || event.detail === 0) selectUnplaced(marker.id);
      }}
      onPointerDown={event => startCardDrag(event, marker)}
      onPointerMove={moveCardDrag}
      onPointerUp={finishCardDrag}
      onPointerCancel={event => { if (cardGesture.current?.pointerId === event.pointerId) cancelCardDrag(); }}
      onLostPointerCapture={event => { if (cardGesture.current?.pointerId === event.pointerId) cancelCardDrag(); }}
      onPointerEnter={lyric ? event => { if (event.pointerType !== "touch") setHoveredLyric(marker.id); } : undefined}
      onPointerLeave={lyric ? () => setHoveredLyric(undefined) : undefined}
      onFocus={lyric ? () => setFocusedLyric(marker.id) : undefined}
      onBlur={lyric ? () => setFocusedLyric(undefined) : undefined}>
      <span>{label}</span>
    </button>;
  }
  function down(e: PointerEvent<SVGSVGElement>) {
    if (locked || cardGesture.current || e.button !== 0 || (e.target as Element).closest("input")) return;
    if (inlineChordId) {
      waveform.current?.focus({ preventScroll: true });
      return;
    }
    const marker = (e.target as Element).closest("[data-marker]");
    const value = pointerTime(e),
      id = marker?.getAttribute("data-marker") || undefined;
    if (e.shiftKey && id && draft.chords.some(chord => chord.id === id)) {
      e.preventDefault();
      selectThrough(id);
      return;
    }
    if (id) setRangeStart(undefined);
    if (id) setSelected(id);
    else waveform.current?.focus({ preventScroll: true });
    dragRef.current = {
      id,
      edge: marker?.getAttribute("data-edge") === "end" ? "end" : "start",
      origin: value,
      value,
      before: draft,
    };
    setDrag(dragRef.current);
    e.currentTarget.setPointerCapture(e.pointerId);
    e.preventDefault();
  }
  function move(e: PointerEvent<SVGSVGElement>) {
    if (!dragRef.current) return;
    const d = { ...dragRef.current, value: pointerTime(e) };
    dragRef.current = d;
    setDrag(d);
  }
  function up(e: PointerEvent<SVGSVGElement>) {
    const d = dragRef.current;
    dragRef.current = null;
    setDrag(null);
    if (!d || locked) return;
    const value = pointerTime(e);
    if (Math.abs(value - d.origin) < span * 0.003) {
      if (d.id) selectMarker(d.id);
      else seek(value);
      return;
    }
    if (d.id)
      placeMarker(d.id, d.edge, snapped(value), d.before);
    else {
      const a = snapped(Math.min(d.origin, value)),
        b = snapped(Math.max(d.origin, value));
      if (b - a > 0.05) {
        setLoop({ start: a, end: b });
        setLooping(true);
        seek(a, { start: a, end: b });
      }
    }
  }
  const shown = drag?.id
    ? moveMarker(drag.before, drag.id, drag.edge, snapped(drag.value), data)
    : draft;
  const cardLane = cardPreview && markerLanes[cardPreview.marker.lane];
  const previewMarker = cardPreview?.result?.draft?.[cardPreview.marker.lane].find(item => item.id === cardPreview.marker.id);
  function loopBar() {
    const pos = musicalPosition(position, data.segments);
    if (pos === null) {
      setError("Choose a mapped beat to loop a bar.");
      return;
    }
    const a = recordingTime(Math.floor(pos + 1e-8), data.segments),
      b = recordingTime(Math.floor(pos + 1e-8) + 1, data.segments);
    if (a === null || b === null) {
      setError(
        "This bar is not fully mapped. Drag a listening range on the waveform.",
      );
      return;
    }
    setLoop({ start: a, end: b });
    setLooping(true);
    seek(a, { start: a, end: b });
  }
  function add(symbol?: string) {
    if (occupiedChord) {
      if (symbol) renameChord(occupiedChord.id, symbol);
      selectMarker(occupiedChord.id);
      return;
    }
    const id = `new-${crypto.randomUUID()}`;
    if (!commitPlacement(addChord(draft, id, symbol ?? "C", playheadTime, data))) return;
    setSelected(id);
    setChordFocusRequest(request => request + 1);
  }
  async function apply(lanes: "both" | "chords" | "lyrics") {
    const saveChords = lanes !== "lyrics", saveLyrics = lanes !== "chords";
    const placedChords = draft.chords.filter(chord => !unplacedChordIds.has(chord.id));
    const issue = placementIssue(initial, {
      chords: saveChords ? placedChords : initial.chords,
      lyrics: saveLyrics ? draft.lyrics : initial.lyrics,
    }, data);
    if (issue) {
      setError(issue);
      return;
    }
    setBusy(true);
    setError("");
    audio.current?.pause();
    try {
      await mixer.stop();
      const {library: saved, timeline} = await api<{library: SongLibrary; timeline: SavedTimeline}>("songs", {
        action: "timing-repair-timeline-apply",
        id: jobId,
        section_id: data.section_id,
        revision,
        include_timeline: true,
        ...(saveChords ? { chords: placedChords } : {}),
        ...(saveLyrics ? { lyrics: draft.lyrics } : {}),
      });
      const chordDraft = data.preserve_other_lane ? draft.chords : placedChords;
      const chordBaseline = data.preserve_other_lane ? initial.chords : initial.chords.filter(chord => chordSpan(chord, data));
      const nextChords = saveChords ? timeline.chords : carryChordDraft(chordDraft, chordBaseline, timeline.chords);
      // Keep any unaccepted edits under the canonical revision.
      if (
        saveChords !== saveLyrics
      ) {
        try {
          localStorage.setItem(
            `xr18-timeline-v2:${jobId}:${data.section_id}:${saved.revision}`,
            JSON.stringify({ chords: saveChords ? null : nextChords, lyrics: saveLyrics ? null : draft.lyrics }),
          );
        } catch {
          /* No durable browser storage. */
        }
      }
      try {
        localStorage.removeItem(cacheKey);
      } catch {
        /* No durable browser storage. */
      }
      setDraft({chords: nextChords,
        lyrics: saveLyrics ? timeline.lyrics : draft.lyrics});
      if (activeChord) {
        const canonical = nextChords.find(chord => chord.chord === activeChord.chord &&
          chord.start === activeChord.start && chord.end === activeChord.end);
        setSelected(canonical?.id ?? "");
      }
      setRangeStart(undefined);
      setPast([]); setFuture([]);
      onSaved(saved, timeline);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  const visibleTicks = ticks.filter(({ t }) => t >= start && t <= end);
  // Keep the overview legible on narrow screens. Grid lines and snapping
  // retain every beat; labels appear only when there is room for them.
  const tickLabels = new Map<number, string>();
  const occupied: { left: number; right: number }[] = [];
  for (const barsOnly of [true, false]) {
    for (const { pos, t } of visibleTicks) {
      const bar = Math.abs(pos - Math.round(pos)) < 1e-6;
      if (bar !== barsOnly || (!bar && zoom < 2)) continue;
      const label = bar
        ? pos < 0 ? "Pickup" : `Bar ${Math.round(pos) + 1}`
        : `${Number((1 + (pos - Math.floor(pos)) * data.pulses).toFixed(1))}`;
      const left = x(t) + 3, right = left + label.length * 8;
      if (right > width || occupied.some((r) => left < r.right + 8 && right + 8 > r.left)) continue;
      tickLabels.set(pos, label);
      occupied.push({ left, right });
    }
  }
  function labelWidth(rows: { start: number | null }[], index: number) {
    const origin = rows[index].start!;
    const next = Math.min(end, ...rows.flatMap((row, i) =>
      i % 2 === index % 2 && row.start !== null && row.start > origin ? [row.start] : []));
    return Math.max(0, x(next) - x(origin) - 10);
  }
  const loopShown =
    drag && !drag.id
      ? {
          start: Math.min(drag.origin, drag.value),
          end: Math.max(drag.origin, drag.value),
        }
      : loop;
  const wave = useMemo(
    () =>
      data.peaks
        .map((p, i) => {
          const t = data.start_seconds + (i / data.peaks.length) * duration;
          return t >= start && t <= end
            ? `M${(((t - start) / span) * width).toFixed(2)},${(100 - p * 40).toFixed(2)}v${(p * 80).toFixed(2)}`
            : "";
        })
        .join(" "),
    [data, duration, start, end, span, width],
  );
  const describedBy = unplacedChords.length > 0 ? discardWarningId : undefined;
  const saveActions = (
    <div className="tw-accept" role="group" aria-label="Save timeline">
      {(pendingChords || !acceptedLyrics) && (
        <div className="tw-tools tw-save-buttons">
          {pendingChords && !acceptedLyrics && (
            <button type="button" className="primary" disabled={locked || mixer.busy} aria-label="Accept and save both lanes"
              aria-describedby={describedBy} onClick={() => apply("both")}>Save both lanes</button>
          )}
          {pendingChords && (
            <button type="button" className={acceptedLyrics ? "primary" : undefined} disabled={locked || mixer.busy}
              aria-label="Accept and save chords" aria-describedby={describedBy}
              onClick={() => apply("chords")}>Save chords</button>
          )}
          {!acceptedLyrics && (
            <button type="button" className={!pendingChords ? "primary" : undefined} disabled={locked || mixer.busy}
              aria-label="Accept and save lyrics" aria-describedby={data.preserve_other_lane ? undefined : describedBy}
              onClick={() => apply("lyrics")}>Save lyrics</button>
          )}
        </div>
      )}
      <div className="tw-save-feedback">
        <p role="status">{busy ? "Saving to the song…" :
          acceptedChords && acceptedLyrics ? "Both lanes accepted and saved." :
          `${acceptedChords ? "Chords accepted and saved. Lyric lane awaiting acceptance." :
            acceptedLyrics ? "Chord lane awaiting acceptance. Lyrics accepted and saved." :
            "Chords and lyrics pending."}${changed ? " Unsaved edits." : ""}`}</p>
        {unplacedChords.length > 0 && (
          <p className="hint" id={discardWarningId}>{data.preserve_other_lane ? "Saving chords discards" : "Any save here discards"}{" "}
            {unplacedChords.length} unplaced {unplacedChords.length === 1 ? "chord" : "chords"} in this section.</p>
        )}
        {!acceptedLyrics && unplacedLyrics.length > 0 && (
          <p className="hint">Unplaced lyrics: {unplacedLyrics.length}. Accepting saves these lines without an onset.</p>
        )}
        {error && <p role="alert">Not saved: {error}</p>}
      </div>
    </div>
  );
  return (
    <div onCopy={copyShortcut} onPaste={pasteShortcut} onKeyDown={historyShortcut} onKeyDownCapture={event => {
      if (event.key !== "Escape" || !cardGesture.current) return;
      event.preventDefault();
      event.stopPropagation();
      suppressCardClick.current = true;
      cancelCardDrag();
    }}>
      {saveTarget ? createPortal(saveActions, saveTarget) : saveActions}
      <p className="hint">
        {data.meter} · {data.bpm} BPM · {data.pulses} click beats per bar
      </p>
      {!mixerOutput && <audio
        ref={audio}
        src={data.audio}
        preload="auto"
        onLoadedMetadata={(event) => {
          event.currentTarget.currentTime = position - data.start_seconds;
          event.currentTarget.playbackRate = speed;
        }}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={() => {
          if (looping && loop) {
            seek(loop.start);
            void audio.current
              ?.play()
              .catch(() => setError("Press Play to continue the loop."));
          } else setPlaying(false);
        }}
        onError={() =>
          setError(
            "The recording excerpt could not load. Close and reopen the timeline to retry.",
          )
        }
      />}
      <svg
        ref={waveform}
        className="tw-wave"
        viewBox={`0 0 ${width} 360`}
        preserveAspectRatio="none"
        aria-label="Recording waveform with chord and lyric markers"
        aria-describedby={shortcutsId}
        aria-keyshortcuts="Space ArrowLeft ArrowRight Control+C Meta+C Control+V Meta+V Control+Z Meta+Z Control+Y Control+Shift+Z Meta+Shift+Z"
        role="img"
        tabIndex={0}
        onKeyDown={(event) => {
          if (locked || dragRef.current || event.target !== event.currentTarget || event.defaultPrevented ||
              event.nativeEvent.isComposing || event.altKey || event.shiftKey || event.ctrlKey || event.metaKey) return;
          if (event.key === " ") {
            event.preventDefault();
            if (!event.repeat) void play();
          } else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
            event.preventDefault();
            seekBeat(event.key === "ArrowLeft" ? -1 : 1);
          }
        }}
        onPointerDown={down}
        onContextMenu={contextMenu}
        onPointerMove={move}
        onPointerUp={up}
        onPointerCancel={() => {
          dragRef.current = null;
          setDrag(null);
        }}
      >
        <rect width={width} height="360" className="tw-unmapped" />
        {data.segments.map((s, i) => (
          <rect
            key={i}
            x={x(s.start)}
            width={Math.max(0, x(s.end) - x(s.start))}
            height="360"
            className="tw-mapped"
          />
        ))}
        {loopShown && (
          <rect
            x={x(loopShown.start)}
            width={Math.max(0, x(loopShown.end) - x(loopShown.start))}
            height="360"
            className="tw-loop"
          />
        )}
        {visibleTicks.map(({ pos, t }) => (
          <g key={pos}>
            <line
              x1={x(t)}
              x2={x(t)}
              y1="24"
              y2="360"
              className={
                Math.abs(pos - Math.round(pos)) < 1e-6 ? "tw-bar" : "tw-beat"
              }
            />
            {tickLabels.has(pos) && <text className="tw-tick-label" x={x(t) + 3} y="18">{tickLabels.get(pos)}</text>}
          </g>
        ))}
        <path d={wave} className="tw-peaks" />
        {cardPreview && cardLane && (
          <rect className={`tw-drop-lane ${cardPreview.marker.lane}${cardPreview.result?.error ? " is-invalid" : ""}`}
            width={width} y={cardLane.top} height={cardLane.height} />
        )}
        <text x="8" y="53" className="tw-lane-name">
          RECORDING
        </text>
        <text x="8" y="185" className="tw-lane-name">
          CHORDS
        </text>
        <text x="8" y="285" className="tw-lane-name">
          LYRICS
        </text>
        {[...data.chords, ...data.lyrics].map(
          (c) =>
            c.start !== null && (
              <line
                key={`original-${c.id}`}
                x1={x(c.start)}
                x2={x(c.start)}
                y1={"chord" in c ? 195 : 295}
                y2={"chord" in c ? 265 : 355}
                className="tw-original"
              />
            ),
        )}
        {shown.chords.map(
          (c, i) =>
            c.start !== null && (
              <g
                key={c.id}
                data-marker={c.id}
                className={`tw-marker tw-chord ${selected === c.id ? "is-selected" : ""}${rangeIds?.has(c.id) ? " is-in-range" : ""}`}
              >
                <rect
                  x={x(c.start)}
                  y="195"
                  width={Math.max(3, x(c.end ?? c.start) - x(c.start))}
                  height="70"
                  className="tw-chord-fill"
                />
                <rect
                  x={x(c.start) - 10}
                  y="195"
                  width="24"
                  height="70"
                  className="tw-hit"
                />
                <line x1={x(c.start)} x2={x(c.start)} y1="195" y2="265" />
                <svg x={x(c.start) + 5} y={i % 2 ? 233 : 203}
                  width={labelWidth(shown.chords, i)} height="20" className="tw-marker-label tw-chord-label"
                  onPointerDown={e => {
                    if (e.button !== 0 || locked) return;
                    e.stopPropagation();
                    if (e.shiftKey) selectThrough(c.id);
                    else {
                      setRangeStart(undefined);
                      if (e.pointerType === "mouse") {
                        setSelected(c.id);
                        waveform.current?.focus({ preventScroll: true });
                      } else selectMarker(c.id);
                    }
                  }}
                  onDoubleClick={e => {
                    if (locked || e.shiftKey) return;
                    e.preventDefault();
                    setInlineChordId(c.id);
                  }}>
                  <text x="0" y="14">{c.chord}</text>
                </svg>
                <title>
                  {c.chord} · {musicalLabel(c.start, data)} · {c.note}
                </title>
                {c.end !== null && (
                  <g data-marker={c.id} data-edge="end">
                    <rect
                      x={x(c.end) - 9}
                      y="235"
                      width="18"
                      height="24"
                      className="tw-hit"
                    />
                    <path d={`M${x(c.end) - 4} 250h8m-4 -9v18`} />
                  </g>
                )}
              </g>
            ),
        )}
        {paste && copyPreview && !copyPreview.error && (
          <rect className="tw-paste-range" x={x(copyPreview.start)} y="195" height="70"
            width={x(copyPreview.end) - x(copyPreview.start)} />
        )}
        {copyPreview && !copyPreview.error && copyPreview.chords.map((c, i) => (
          <g key={c.id} className="tw-ghost" aria-label={`Ghost chord ${c.chord}`}>
            <rect x={x(c.start!)} y="195" width={Math.max(1, x(c.end!) - x(c.start!))} height="70" />
            <svg x={x(c.start!) + 5} y={i % 2 ? 233 : 203}
              width={labelWidth(copyPreview.chords, i)} height="20" className="tw-marker-label">
              <text x="0" y="14">{c.chord}</text>
            </svg>
            <title>{c.chord} · preview from {paste?.pattern.name ?? copySource?.name} · {musicalLabel(c.start, data)}</title>
          </g>
        ))}
        {shown.lyrics.map(
          (l, i) =>
            l.start !== null && (
              <g
                key={l.id}
                data-marker={l.id}
                className={`tw-marker tw-lyric ${selected === l.id ? "is-selected" : ""}`}
              >
                <rect
                  x={x(l.start) - 10}
                  y="295"
                  width="24"
                  height="60"
                  className="tw-hit"
                />
                <line x1={x(l.start)} x2={x(l.start)} y1="295" y2="355" />
                <svg x={x(l.start) + 5} y={i % 2 ? 331 : 301}
                  width={labelWidth(shown.lyrics, i)} height="20" className="tw-marker-label">
                  <text x="0" y="14">{l.index + 1}. {l.text.slice(0, 30)}</text>
                </svg>
                <title>
                  {l.text} · {musicalLabel(l.start, data)}
                </title>
              </g>
            ),
        )}
        {previewMarker?.start != null && cardLane && cardPreview && (
          <g className={`tw-drop-preview ${cardPreview.marker.lane}`} aria-hidden="true">
            {"chord" in previewMarker && previewMarker.end !== null && (
              <rect x={x(previewMarker.start)} y={cardLane.top}
                width={Math.max(1, x(previewMarker.end) - x(previewMarker.start))} height={cardLane.height} />
            )}
            <line x1={x(previewMarker.start)} x2={x(previewMarker.start)}
              y1={cardLane.top} y2={cardLane.top + cardLane.height} />
            <text x={x(previewMarker.start) + 5} y={cardLane.top + 16}>
              {"chord" in previewMarker ? previewMarker.chord : previewMarker.text.slice(0, 30)}
            </text>
          </g>
        )}
        <line
          x1={x(position)}
          x2={x(position)}
          y1="24"
          y2="360"
          className="tw-playhead"
        />
        {inlineChord?.start != null && (
          <foreignObject key={inlineChord.id} className="tw-inline-chord"
            x={Math.max(0, Math.min(width - 132, x(inlineChord.start) + 5))}
            y={shown.chords.findIndex(c => c.id === inlineChord.id) % 2 ? 229 : 199}
            width={Math.min(132, width)} height="46">
            <input ref={inlineSymbol} aria-label="Edit chord on waveform" defaultValue={inlineChord.chord}
              maxLength={32} disabled={locked}
              onBlur={e => {
                renameChord(inlineChord.id, e.currentTarget.value);
                setInlineChordId(undefined);
              }}
              onKeyDown={e => {
                if (e.nativeEvent.isComposing || (e.key !== "Enter" && e.key !== "Escape")) return;
                e.preventDefault();
                e.stopPropagation();
                if (e.key === "Escape") e.currentTarget.value = inlineChord.chord;
                waveform.current?.focus({ preventScroll: true });
              }} />
          </foreignObject>
        )}
      </svg>
      {(unplacedChords.length > 0 || unplacedLyrics.length > 0) && (
        <section className="tw-panel tw-marker-tray" aria-labelledby={`${panelId}-unplaced`}>
          <h3 id={`${panelId}-unplaced`}>Unplaced markers</h3>
          <div className="tw-card-row chords" role="group" aria-label="Chords">
            <span className="tw-card-row-label" aria-hidden="true">Chords</span>
            <div className="tw-card-strip">
              {unplacedChords.length ? unplacedChords.map(chord => {
                const label = chord.chord || "Unnamed chord";
                return markerCard({ id: chord.id, lane: "chords" }, label, label);
              }) : <span className="hint">No unplaced chords</span>}
            </div>
          </div>
          <div className="tw-card-row lyrics" role="group" aria-label="Lyrics">
            <span className="tw-card-row-label" aria-hidden="true">Lyrics</span>
            <div className="tw-card-strip">
              {unplacedLyrics.length ? unplacedLyrics.map(line => {
                const label = line.text || "(blank line)";
                return markerCard({ id: line.id, lane: "lyrics" }, label, `${line.index + 1}. ${label}`);
              }) : <span className="hint">No unplaced lyrics</span>}
            </div>
          </div>
          {lyricTip && !cardPreview && (
            <div className="tw-card-tooltip" aria-hidden="true">{lyricTip.text || "(blank line)"}</div>
          )}
        </section>
      )}
      <p className="hint" id={shortcutsId}>
        Focus the waveform for <kbd>Space</kbd> to play or pause and <kbd>←</kbd> <kbd>→</kbd> to seek. Drag to loop or move markers.
        Double-click chord names to edit. Right-click chords or lyrics to listen.
      </p>
      {placementNotice && <p className="tw-placement" role="alert">{placementNotice}</p>}
      <div className="tw-panels">
        <section className="tw-panel" aria-labelledby={`${panelId}-playback`}>
          <h3 id={`${panelId}-playback`}>Playback and navigation</h3>
          <div className="tw-tools">
            <TransportIconButton icon={playing ? Pause : Play} label={playing ? "Pause" : "Play"}
              action={locked || mixer.busy ? undefined : play} />
            {mixerOutput && mixer.active && <TransportIconButton icon={Square} label="Stop"
              action={mixer.busy ? undefined : () => void mixer.stop().catch(error => setMixerError(String(error)))} />}
            {canMixStems && <StemButtons value={mixer.stemMix} onChange={mixer.changeMix} disabled={locked || mixer.busy} />}
          </div>
          {canMixStems && <details><summary>Stem levels</summary>
            <StemLevelControls value={mixer.stemMix} onChange={mixer.changeMix} disabled={locked || mixer.busy} />
          </details>}
          <div className="tw-tools">
            <button disabled={locked || mixer.busy} onClick={loopBar}>
              Loop this bar
            </button>
            <label>
              <input
                type="checkbox"
                checked={looping}
                disabled={!loop || locked || mixer.busy}
                onChange={(e) => {
                  const enabled = e.target.checked;
                  setLooping(enabled);
                  if (mixerOutput && mixer.active) {
                    const range = listeningRange(enabled ? loop : null);
                    const at = position >= range.start && position < range.end ? position : range.start;
                    seek(at, enabled ? loop : null);
                  }
                }}
              />
              Loop range
            </label>
            {mixerOptions && <label>
              Output
              <select aria-label="Listening output" value={mixerOutput ? "mixer" : "browser"}
                disabled={locked || mixer.busy}
                onChange={async event => {
                  const browser = event.currentTarget.value === "browser";
                  try {
                    await mixer.stop();
                    audio.current?.pause();
                    setMixerError("");
                    setBrowserOutput(browser);
                  } catch (error) {
                    setMixerError(String(error));
                  }
                }}>
                <option value="mixer">Mixer</option>
                <option value="browser">Browser</option>
              </select>
            </label>}
            {!mixerOutput && <label>
              Speed
              <select
                aria-label="Listening speed"
                value={speed}
                onChange={(e) => {
                  const v = +e.target.value;
                  setSpeed(v);
                  if (audio.current) audio.current.playbackRate = v;
                }}
              >
                {[0.5, 0.75, 1].map((v) => (
                  <option key={v} value={v}>
                    {v}×
                  </option>
                ))}
              </select>
            </label>}
            <label>
              Zoom
              <select value={zoom} onChange={(e) => setZoom(+e.target.value)}>
                {[1, 2, 4, 8, 16].map((v) => (
                  <option key={v} value={v}>
                    {v === 1 ? "Whole passage" : `${v}×`}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {mixerOutput && mixer.busy && <p role="status">Updating mixer playback…</p>}
          {mixerOutput && mixerError && <p role="alert">{mixerError}</p>}
          {mixerOutput && mixer.warnings.length > 0 && <details>
            <summary>Playback notices</summary>
            <ul>{mixer.warnings.map((warning, i) => <li key={i}>{warning}</li>)}</ul>
          </details>}
          <div className="tw-clock" aria-live="off">
            {musicalLabel(position, data)}{" "}
            <span>
              {position.toFixed(2)}s in recording
              {loop
                ? ` · Loop ${musicalLabel(loop.start, data)} → ${musicalLabel(loop.end, data)}`
                : ""}
            </span>
          </div>
          <details className="tw-seek">
            <summary>Go to bar and beat</summary>
            <div className="tw-tools" onKeyDown={event => {
              if (event.key !== "Enter" || event.nativeEvent.isComposing || !(event.target instanceof HTMLInputElement)) return;
              event.preventDefault();
              event.stopPropagation();
              goToBeat();
            }}>
              <label>Section bar <input type="number" min="0" max={data.bars} step="1"
                value={seekBar} disabled={locked} onChange={event => setSeekBar(event.target.value)} /></label>
              <label>Beat <input type="number" min="1" step="any"
                value={seekPulse} disabled={locked} onChange={event => setSeekPulse(event.target.value)} /></label>
              <button type="button" disabled={locked} onClick={goToBeat}>Go to beat</button>
            </div>
            <p className="hint">Use bar 0 for a mapped pickup. Decimals place the playhead between beats.</p>
          </details>
          {zoom > 1 && (
            <label className="tw-pan">
              Scroll passage
              <input
                type="range"
                min={0}
                max={duration - span}
                step={0.01}
                value={Math.min(offset, duration - span)}
                onChange={(e) => setOffset(+e.target.value)}
              />
              <button onClick={() => showTime(position)}>
                Show playhead
              </button>
            </label>
          )}
        </section>
        <section className="tw-panel tw-editor" aria-labelledby={`${panelId}-editing`}>
          <h3 id={`${panelId}-editing`}>Marker editing</h3>
          <div className="tw-field-actions">
            <label>
              Selected marker
              <select
                value={selected}
                onChange={(e) => selectMarker(e.target.value)}
              >
                <option value="">Choose a marker</option>
                <optgroup label="Chords">
                  {draft.chords.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.chord} · {unplacedChordIds.has(c.id) ? "Unplaced" : musicalLabel(c.start, data)}
                    </option>
                  ))}
                </optgroup>
                <optgroup label="Lyrics">
                  {draft.lyrics.map((l) => (
                    <option key={l.id} value={l.id}>
                      {l.index + 1}. {l.text || "(blank line)"} ·{" "}
                      {musicalLabel(l.start, data)}
                    </option>
                  ))}
                </optgroup>
              </select>
            </label>
            <button
              type="button"
              aria-label="Place start at playhead"
              title="Place start at playhead"
              disabled={locked || !activeUnplaced}
              onClick={() => active && placeMarker(active.id, "start", playheadTime)}
            >
              <ArrowLeftToLine size={18} aria-hidden="true" />
            </button>
            <button
              type="button"
              aria-label="Place chord end at playhead"
              title="Place chord end at playhead"
              disabled={locked || !activeUnplaced || activeChord?.start == null}
              onClick={() => activeChord && placeMarker(activeChord.id, "end", playheadTime)}
            >
              <ArrowRightToLine size={18} aria-hidden="true" />
            </button>
          </div>
          {active && (
            <p>{active.note} · {activeUnplaced
              ? "Drag its card to the matching lane or set its timing at the playhead."
              : `${musicalLabel(active.start, data)}${activeChord ? ` → ${musicalLabel(activeChord.end, data)}` : ""}`}</p>
          )}
          <div className="tw-field-actions">
            <label>
              Chord symbol
              <input
                ref={chordSymbol}
                value={activeChord?.chord ?? ""}
                maxLength={32}
                disabled={locked || !activeChord}
                onKeyDown={(event) => {
                  if (event.key !== "Enter" || event.nativeEvent.isComposing) return;
                  event.preventDefault();
                  event.stopPropagation();
                  waveform.current?.focus({ preventScroll: true });
                }}
                onChange={e => activeChord && renameChord(activeChord.id, e.target.value)}
              />
            </label>
            <button type="button" aria-label={addChordLabel} title={addChordLabel} disabled={locked} onClick={() => add()}>
              {occupiedChord ? <Pencil size={18} aria-hidden="true" /> : <Plus size={18} aria-hidden="true" />}
            </button>
            <button
              type="button"
              aria-label="Remove chord"
              title="Remove chord"
              disabled={locked || !activeChord}
              onClick={() => commitPlacement(removeChord(draft, selected, data))}
            >
              <Minus size={18} aria-hidden="true" />
            </button>
          </div>
          {activeLyric && (
            <>
              <p className="tw-lyric-text">{activeLyric.text}</p>
              <div className="tw-tools">
                <button disabled={locked || activeLyric.start === null} onClick={() => audition(activeLyric)}>
                  Play lyric
                </button>
                <button
                  disabled={locked || activeLyric.start === null}
                  onClick={() => commit({
                    ...draft,
                    lyrics: draft.lyrics.map((l) => l.id === selected ? { ...l, start: null } : l),
                  })}
                >
                  Unplace lyric
                </button>
              </div>
            </>
          )}
          <div className="tw-tools">
            <label>
              Snap to
              <select value={snap} onChange={(e) => setSnap(e.target.value)}>
                <option value="beat">Beat</option>
                <option value="half">Half beat</option>
                <option value="free">Free</option>
              </select>
            </label>
            <button disabled={locked || !past.length} onClick={undo} aria-keyshortcuts="Control+Z Meta+Z">
              Undo edit
            </button>
            <button disabled={locked || !future.length} onClick={redo} aria-keyshortcuts="Control+Y Control+Shift+Z Meta+Shift+Z">
              Redo edit
            </button>
          </div>
          {unplacedChords.length > 0 && (
            <div className="tw-tools">
              <button type="button" disabled={locked} onClick={nextUnplaced}>Next unplaced chord</button>
            </div>
          )}
        </section>
        <div className="tw-panel-stack">
          <section className="tw-panel" aria-labelledby={`${panelId}-progressions`}>
            <h3 id={`${panelId}-progressions`}>Progressions</h3>
            <p className="hint">Shift-click chords to select a range. Use Ctrl+C / Ctrl+V or ⌘C / ⌘V to copy and paste.</p>
            <div className="tw-tools tw-progression">
              <button disabled={locked || (!rangeStart && activeChord?.start == null)}
                onClick={() => setRangeStart(rangeStart ? undefined : activeChord?.id)}>
                {rangeStart ? "Clear range" : "Set range start"}
              </button>
              <button disabled={locked || !selectedChords.length} onClick={copyProgression} aria-keyshortcuts="Control+C Meta+C">
                Copy {selectedChords.length > 1 ? `${selectedChords.length} chords` : "chord"}
              </button>
              <button disabled={locked} onClick={pasteFromClipboard} aria-keyshortcuts="Control+V Meta+V">Paste at playhead</button>
            </div>
            {rangeStart && selectedChords.length === 1 && (
              <p className="hint">Choose the last chord in Selected marker, or Shift-click it on the waveform.</p>
            )}
            {markerNotice && <p role="status">{markerNotice}</p>}
            {paste && (
              <div className="tw-paste">
                <p role="status">{copyPreview?.error ?? `Replace chords from ${musicalLabel(copyPreview?.start ?? null, data)} to ${musicalLabel(copyPreview?.end ?? null, data)}?`}</p>
                <div className="tw-tools">
                  <button disabled={locked || !!copyPreview?.error} onClick={applyPreview}>Apply paste</button>
                  <button onClick={() => setPaste(undefined)}>Cancel paste</button>
                </div>
              </div>
            )}
            <details className="tw-copy">
              <summary>Copy chords from another section</summary>
              <label>Source section
                <select aria-label="Source section" value={copySourceId} disabled={locked} onChange={e => {
                  clipboardRequest.current++;
                  setCopySourceId(e.target.value);
                  setPaste(undefined);
                }}>
                  <option value="">Choose a section</option>
                  {(data.copy_sources || []).map(s => <option key={s.id} value={s.id}>
                    {s.name} · {s.bars} bars · {s.chords.length} placed chords
                  </option>)}
                </select>
              </label>
              <label>Start preview at
                <select aria-label="Start preview at" value={copyBar} disabled={locked} onChange={e => setCopyBar(+e.target.value)}>
                  {Array.from({ length: data.bars }, (_, i) => <option key={i} value={i + 1}>Bar {i + 1}</option>)}
                </select>
              </label>
              {copySource && <p className="hint">{copySource.skipped > 0 && `${copySource.skipped} unplaced source chords cannot be copied. `}
                {copyPreview?.error || `Purple ghosts preview bars ${copyBar}–${copyBar + copySource.bars - 1}. Apply replaces that range in your draft, then accept and save to keep it.`}</p>}
              <div className="tw-tools">
                <button disabled={locked || !copySource || !copyPreview || !!copyPreview.error} onClick={applyPreview}>Apply ghost chords</button>
                {copySource && <button onClick={() => setCopySourceId("")}>Clear preview</button>}
              </div>
            </details>
          </section>
          {renderResearch?.(changed, locked)}
        </div>
      </div>
      {data.suggestions.length > 0 && (
        <details>
          <summary>
            Suggestions without mapped timing ({data.suggestions.length})
          </summary>
          {data.suggestions.map((s, i) => (
            <p key={i}>
              {s.chord} · {s.reason}{" "}
              <button disabled={locked} onClick={() => add(s.chord)}>
                {occupiedChord ? `Replace ${occupiedChord.chord || "chord"} with ${s.chord}` : `Add ${s.chord} at playhead`}
              </button>
            </p>
          ))}
        </details>
      )}
      <p className="hint">
        The grid follows the saved reference alignment. Dashed markers show starting positions, and red shading marks unsupported timing.
        Listen to uncertain chords before saving. Undo edit restores a draft step. Use saved-song Undo after accepting a review.
      </p>
    </div>
  );
}
