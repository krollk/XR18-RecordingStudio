import { useToast, useToastNotice } from "./Feedback";
import { memo, useCallback, useEffect, useEffectEvent, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { Ref } from "react";
import { NavLink, useBlocker, useLocation, useNavigate } from "react-router-dom";
import {
  ArrowDown,
  ArrowLeft,
  ArrowUp,
  BookOpen,
  CircleAlert,
  Copy,
  Download,
  Disc3,
  LocateFixed,
  Music2,
  Plus,
  Search,
  Square,
  RotateCcw,
  Settings,
  Trash2,
  Upload,
  Volume2,
  X,
} from "lucide-react";
import { api, ApiError } from "./api";
import { useSongWorkspace } from "./useSongWorkspace";
import { MajorRevisionDialog, SongVersionHistory } from "./SongVersionHistory";
import { SongBookReview } from "./SongBookReview";
import { equalSongValue, invalidSongTempo, invalidWholeBars, songDifferences } from "./song-draft";
import type { Status } from "./types";
import { useApp } from "./store";
import { ResearchSong, lastResearchActivity, type ResearchEntry } from "./ResearchSong";
import { SongRepairButton } from "./SongRepair";
import { useResearchConnection } from "./useResearchConnection";
import { Modal } from "./Modal";
import { SongProgress, useSongPosition } from "./SongClock";
import { Showtime } from "./Showtime";
import { PlaybackButtons, TransportIconButton } from "./PlaybackButtons";
import { TimingRepair } from './TimingRepair';
import { TimelineDialog } from './TimelineDialog';
import { hasUnassignedLyrics, sectionTimingWarnings, songBookStatus, type TimingKind, type TimingWarnings, type UnplacedRow } from "./section-timing-warnings";
import { AlignmentWorkspace } from './AlignmentWorkspace';
import { ReferencePlayback } from './ReferencePlayback';
import { ReferenceStemSplit, useReferenceStems } from './ReferenceStems';
import { StemButtons, StemLevelControls } from './StemControls';
import { VolumeSlider } from "./VolumeSlider";
import { restoreStemMix, type StemMix } from './stem-mix';
import { useReferencePlayback, referenceSongPosition } from './useReferencePlayback';
import {
  id,
  meters,
  newSection,
  newSong,
  ranges,
  safeSource,
  type Arrangement,
  type SavedSongDetail,
  type Song,
  type SongAudioAvailability,
  type SongLibrary,
  type SongOptions,
  type SongSection,
  type SongSession,
} from "./song-types";
import "./songs.css";

const send = <T,>(payload: object) => api<T>("songs", payload);
const libraryPath = "/songs";
const songPath = (songId: string) => `${libraryPath}/${encodeURIComponent(songId)}`;
type SongLocation = { draftId?: string; fromLibrary?: boolean };

function displayBpm(bpm: number | null | undefined, fallback = "?") {
  return bpm == null ? fallback : Math.round(bpm);
}

function songIdFromPath(path: string) {
  const encoded = path.slice(libraryPath.length + 1);
  try {
    return decodeURIComponent(encoded);
  } catch {
    return null;
  }
}
type SongRecording = {
  session: string;
  channels: { input: number; name: string }[];
};
type SaveAttempt = { song: Song; original: Song | null };
type TransportAttempt = {
  operation: "start" | "stop";
  token?: string;
  reference_request_id?: string;
  recording?: boolean;
  runId?: string;
};
const outcomeUnknown = (error: unknown) =>
  !(error instanceof ApiError) || (error.status ?? 0) >= 500;
const number = (value: string) => (value === "" ? null : Number(value));
const sectionFieldId = (id: string, field: string) => `song-section-${encodeURIComponent(id)}-${field}`;
const defaults: SongOptions = {
  bypass_section_bpm: false,
  reference: false,
  reference_volume: 0.65,
  stop_at_end: false,
  record_tail_seconds: 5,
  announcement_style: "one-bar",
  count_in: "4",
  voice: true,
  voice_volume: 0.75,
  click: true,
  click_volume: 0.5,
  route: "mono",
};
function readOptions(): SongOptions {
  try {
    const saved = JSON.parse(localStorage.getItem("xr18-song-options") || "{}");
    return {
      ...defaults,
      ...saved,
      ...restoreStemMix(saved),
      bypass_section_bpm: saved?.bypass_section_bpm === true && !saved?.reference,
      announcement_style: "one-bar",
    };
  } catch {
    return { ...defaults, ...restoreStemMix() };
  }
}
function download(value: unknown, filename: string) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(value, null, 2)], { type: "application/json" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function summary(song?: Song) {
  return song
    ? {
        title: song.title,
        artist: song.artist,
        recording: song.recording,
        bpm: song.bpm,
        meter: song.meter,
        key: song.key,
        arrangement: song.arrangement,
      }
    : "Not present";
}

export function Songs() {
  const { show: notify, dismissScope } = useToast();
  const location = useLocation();
  const navigate = useNavigate();
  const songLocation = location.state as SongLocation | null;
  const linkedSong = location.pathname.length > libraryPath.length + 1;
  const linkedId = linkedSong ? songIdFromPath(location.pathname) : null;
  const routeId = linkedSong ? linkedId : songLocation?.draftId;
  const researchConnection = useResearchConnection();
  const { status, setStatus, connected, songClock, prefs } = useApp();
  const [library, setLibrary] = useState<SongLibrary | null>(null);
  const [draft, setDraft] = useState<Song | null>(null);
  const [dirty, setDirty] = useState(false);
  const [savedInVisit, setSavedInVisit] = useState<string>();
  const [historySong, setHistorySong] = useState<string>();
  const [majorSong, setMajorSong] = useState<string>();
  const [sectionTimelineDirty, setSectionTimelineDirty] = useState(false);
  const [toolsTimelineDirty, setToolsTimelineDirty] = useState(false);
  const discardSectionTimeline = useRef<() => void>(undefined);
  const discardToolsTimeline = useRef<() => void>(undefined);
  const onSectionTimelineDraft = useCallback((dirty: boolean, discard?: () => void) => {
    setSectionTimelineDirty(dirty); discardSectionTimeline.current = discard;
  }, []);
  const onToolsTimelineDraft = useCallback((dirty: boolean, discard?: () => void) => {
    setToolsTimelineDirty(dirty); discardToolsTimeline.current = discard;
  }, []);
  const [closeError, setCloseError] = useState("");
  const bypassClose = useRef(false);
  const requestMajorOnExit = useRef(false);
  const leavingAfterChoice = useRef(false);
  const draftBase = useRef<Song | null>(null);
  const [filter, setFilter] = useState("");
  const [sort, setSort] = useState("title");
  const view = routeId && draft?.id === routeId ? "detail" : "list";
  const linkedRecord = linkedId ? library?.songs.find(song => song.id === linkedId) : undefined;
  const openingSong = linkedSong && view === "list" && (!library || !!linkedRecord);
  const listElement = useRef<HTMLElement>(null);
  const detailHeading = useRef<HTMLHeadingElement>(null);
  const listReturn = useRef<{
    focus: HTMLElement | null;
    x: number;
    y: number;
  } | null>(null);
  const [captureOpen, setCaptureOpen] = useState(false);
  const [detailsSongId, setDetailsSongId] = useState<string>();
  const detailsButton = useRef<HTMLButtonElement>(null);
  const songDetailsOpen = view === "detail" && !!draft && draft.id === detailsSongId;
  const [playbackSettingsSongId, setPlaybackSettingsSongId] = useState<string>();
  const playbackSettingsOpen = view === "detail" && !!draft && draft.id === playbackSettingsSongId;
  const [alignmentSongId, setAlignmentSongId] = useState<string>();
  // Starting playback refreshes the reference and can remount the waveform.
  const [alignmentZoom, setAlignmentZoom] = useState(1);
  const [markerDirty, setMarkerDirty] = useState(false);
  const [alignmentSection, setAlignmentSection] = useState<{ sectionId: string; kind: TimingKind; recover: boolean }>();
  const alignmentButton = useRef<HTMLButtonElement>(null);
  const alignmentOpen = view === "detail" && !!draft && draft.id === alignmentSongId;
  const [timingToolsSong, setTimingToolsSong] = useState<string>();
  const [bookReviewId, setBookReviewId] = useState<string>();
  const bookReviewButton = useRef<HTMLButtonElement>(null);
  const [sectionReview, setSectionReview] = useState<{ songId: string; sectionId: string; kind: TimingKind }>();
  const [busy, setBusy] = useState("");
  const operationPending = useRef(false);
  const [uncertainSave, setUncertainSave] = useState<SaveAttempt | null>(null);
  const [uncertainTransport, setUncertainTransport] = useState<TransportAttempt | null>(null);
  const [error, setError] = useState("");
  const [catalogError, setCatalogError] = useState("");
  const [catalogRetry, setCatalogRetry] = useState(0);
  const [options, setOptions] = useState(readOptions);
  const openAlignment = useCallback((songId: string) => {
    setAlignmentSection(undefined);
    setAlignmentZoom(1);
    setAlignmentSongId(songId);
  }, []);
  function openTimingAlignment(songId: string, sectionId: string, kind: TimingKind, recover: boolean) {
    setAlignmentSection({ sectionId, kind, recover });
    setAlignmentZoom(1);
    setAlignmentSongId(songId);
  }
  function closeAlignment() {
    setAlignmentSongId(undefined);
    setAlignmentSection(undefined);
  }
  const [session, setSession] = useState<SongSession | null>(null);
  const [boundaries, setBoundaries] = useState<number[]>([1]);
  const captureKey = useRef("");
  const [captureReview, setCaptureReview] = useState<Arrangement | null>(null);
  const [captureSong, setCaptureSong] = useState<Song | null>(null);
  const [prepared, setPrepared] = useState<{
    token: string;
    warnings: string[];
    recording?: SongRecording;
  } | null>(null);
  const [research, setResearch] = useState<ResearchEntry | null>(null);
  const activityJob = lastResearchActivity();
  const [showtime, setShowtime] = useState(false);
  const [conflict, setConflict] = useState<SongLibrary | null>(null);
  const [imported, setImported] = useState<{
    songs: Song[];
    issues: Record<string, string[]>;
  } | null>(null);
  const upload = useRef<HTMLInputElement>(null);
  const running =
    status?.state === "songs" ||
    ((status?.state === "recording" || status?.state === "finalising") && !!status.active?.song_run_id);
  const mixerPreview = status?.state === "songs" && !!status.songs?.timeline_preview;
  const runId = mixerPreview ? undefined : status?.songs?.run_id;
  const [stoppedRun, setStoppedRun] = useState<string>();
  const warningRun = running && runId !== stoppedRun ? runId : undefined;
  useLayoutEffect(() => {
    if (warningRun) return () => dismissScope(warningRun);
  }, [warningRun, dismissScope]);
  const playingSession = running && session?.run_id === runId ? session : null;
  const playingSongId = running && !mixerPreview
    ? status?.songs?.song_id || playingSession?.song.id
    : undefined;
  const viewingRun = !!draft && running && draft.id === playingSongId;
  const playbackWarnings = viewingRun
    ? status?.songs?.warnings.filter(warning => warning !== "Unverified reference timing map") ?? []
    : [];
  const awaitingArrangement = viewingRun && !playingSession;
  const activeSong = viewingRun ? playingSession?.song ?? null : draft;
  const savedStemSong = view === "detail" ? library?.songs.find(song => song.id === draft?.id) : undefined;
  const split = useReferenceStems(savedStemSong?.id);
  const sourceHash = draft?.audio_quality?.source_manifest?.audio_sha256;
  const stemsReady = split.status
    ? split.status.available && (!split.status.generation || split.status.generation.audio_sha256 === sourceHash)
    : !!sourceHash && savedStemSong?._reference_stems?.audio_sha256 === sourceHash;
  const geometryOf = (item: Song) => [item.bpm, item.meter, item.pulse,
    item.audio_quality?.source_manifest?.audio_sha256,
    item.arrangement?.sections.map(section => [section.id, section.bars, section.bpm, section.meter])];
  const savedReferenceSong = draftBase.current?.id === draft?.id ? draftBase.current : null;
  const geometryDraft = !!(dirty && savedReferenceSong && draft &&
    JSON.stringify(geometryOf(savedReferenceSong)) !== JSON.stringify(geometryOf(draft)));
  const referenceSong = !viewingRun && geometryDraft ? savedReferenceSong : activeSong;
  const reference = useReferencePlayback(view === "detail" ? referenceSong : null,
    status?.state === "songs" && !mixerPreview ? "songs" : "idle", setSavedInVisit);
  const referenceBusy = reference.busy;
  const playbackLevelsLocked = referenceBusy || (running && !reference.position);
  const restoredReferenceRun = useRef("");
  useEffect(() => {
    const id = reference.position?.run_id;
    const liveOptions = reference.info?.live_options;
    if (id && id !== restoredReferenceRun.current && liveOptions) {
      restoredReferenceRun.current = id;
      const { reference_source, stems, ...transportOptions } = liveOptions;
      setOptions((previous) => ({ ...previous, ...transportOptions,
        ...(reference_source === "stems" || activeSong?._reference_stems ? restoreStemMix({ reference_source, stems }) : {}),
      }));
    }
  }, [reference.position?.run_id, reference.info?.live_options, activeSong?._reference_stems]);
  const tailing =
    viewingRun && status?.state === "recording" && !!status.engine.song_ending;
  const autoFinished =
    !running &&
    status?.state === "idle" &&
    !status.error &&
    !!status.engine.song_auto_finished &&
    status.engine.song_run_id === runId &&
    status.songs?.song_id === draft?.id;
  const audiblePosition = useSongPosition(
    songClock,
    view === "detail" && viewingRun ? runId : undefined,
  );
  const referenceMode = viewingRun
    ? !!(playingSession?.reference || status.songs?.reference)
    : options.reference;
  const playbackSource = showtime ? activeSong : null;
  const playbackOffset = referenceMode ? reference.info?.alignment?.offset_seconds : undefined;
  const playbackBpm = referenceMode ? reference.info?.alignment?.bpm : undefined;
  const mapRevision = reference.info?.status_revision;
  const [wordChart, setWordChart] = useState<{
    source: Song; song: Song; offset?: number; bpm?: number; revision?: string
  } | null>(null);
  useEffect(() => {
    if (!playbackSource?.audio_quality?.source_manifest?.audio_sha256) {
      setWordChart(null);
      return;
    }
    let open = true;
    const alignment = playbackOffset !== undefined && playbackBpm !== undefined
      ? {offset_seconds: playbackOffset, bpm: playbackBpm} : undefined;
    void send<Song["arrangement"]>({action: "playback-arrangement", song: playbackSource, alignment})
      .then(arrangement => {
        if (open) setWordChart({source: playbackSource, song: {...playbackSource, arrangement},
          offset: playbackOffset, bpm: playbackBpm, revision: mapRevision});
      }).catch(() => { if (open) setWordChart(null); });
    return () => { open = false; };
  }, [playbackSource, playbackOffset, playbackBpm, mapRevision]);
  const showtimeSong = wordChart && wordChart.source === activeSong && wordChart.offset === playbackOffset &&
    wordChart.bpm === playbackBpm && wordChart.revision === mapRevision ? wordChart.song : activeSong;
  const position = viewingRun
    ? referenceMode
      ? activeSong && referenceSongPosition(activeSong, reference.info)
      : audiblePosition || status?.engine.song_position
    : null;
  useToastNotice(error, "error");
  useToastNotice(closeError, "error");
  useToastNotice(linkedSong && library && !linkedRecord && view === "list"
    ? "This song could not be found in the saved library." : undefined, "warning");
  useToastNotice(options.reference || alignmentOpen ? reference.error : undefined, "error");
  useToastNotice(warningRun ? playbackWarnings.join(" ") : undefined, "warning", warningRun);
  useToastNotice(warningRun && status?.songs?.click_enabled === false
    ? "Click is off for this run. The song clock still advances. Stop, enable Click and press Play to hear it through the Aux return."
    : undefined, "warning", warningRun);
  useToastNotice(warningRun && position?.omitted_cues
    ? "Some speech could not fit or load and was omitted. Click and section tracking continue."
    : undefined, "warning", warningRun);
  const bypassSectionBpm = !referenceMode && (viewingRun ? !!playingSession?.bypass_section_bpm : options.bypass_section_bpm);
  const checkingTimingReference = !reference.info && !reference.error;
  const timingReferenceIssue = !reference.info
    ? reference.error || undefined
    : reference.info.asset !== "retained" && !reference.info.can_prepare_review
      ? "Prepare the retained reference recording before starting timing review."
      : reference.info.timing !== "unverified" && !reference.info.can_prepare_review
        ? "The current arrangement needs a matching timing map. Play with reference audio to prepare an estimated grid, then align it by ear and save the alignment."
        : reference.info.alignment_dirty
          ? "Save or revert the reference alignment before reviewing timing."
          : undefined;
  const timingWarnings = useMemo(
    () => activeSong ? sectionTimingWarnings(activeSong, bypassSectionBpm) : new Map<string, TimingWarnings>(),
    [activeSong, bypassSectionBpm],
  );
  const pendingReferenceEdits = markerDirty || sectionTimelineDirty || toolsTimelineDirty || !!reference.info?.alignment_dirty;
  const pendingSongEdits = dirty;
  const closeGuard = useBlocker(({ nextLocation }) => {
    if (bypassClose.current || view !== "detail" || !routeId) return false;
    const nextPath = nextLocation.pathname.replace(/\/$/, "");
    const nextId = nextPath.startsWith(`${libraryPath}/`) ? songIdFromPath(nextPath) :
      nextPath === libraryPath ? (nextLocation.state as SongLocation | null)?.draftId : undefined;
    if (nextId === routeId) return false;
    const prompt = requestMajorOnExit.current || pendingSongEdits || pendingReferenceEdits || savedInVisit === routeId || !!uncertainSave;
    requestMajorOnExit.current = false;
    return prompt;
  });
  useEffect(() => {
    if (closeGuard.state === "blocked") leavingAfterChoice.current = false;
  }, [closeGuard.state]);
  const entries = useMemo(() => activeSong ? ranges(activeSong) : [], [activeSong]);
  const total = entries.length ? entries[entries.length - 1].end : null;
  const activeIndex = entries.findIndex(
    (row) => row.section.id === position?.section_id,
  );
  const first = entries[0]?.section;
  const activeSection = entries[Math.max(0, activeIndex)]?.section;
  const sectionWorkspace = view === "detail" && !captureOpen && !showtime;
  const workspaceControls = useSongWorkspace(
    view === "detail",
    sectionWorkspace && connected && viewingRun && position?.phase === "song" &&
      !status?.songs?.capture && (!status?.songs?.preview || referenceMode)
      ? runId : undefined,
    position?.section_id,
  );
  const canStart = connected && status?.state === "idle" && !busy && !referenceBusy &&
    !uncertainTransport && !uncertainSave && !!draft;
  const playLabel = dirty ? "Play draft" : "Play song";
  const editedGrid = reference.info?.review?.edited_grid;
  const canPlayReference = canStart && !geometryDraft && (reference.info?.timing === "unverified" ||
    (reference.info?.timing === "missing" && !editedGrid));
  const canPlay = options.reference ? canPlayReference : canStart;
  const stopLabel = status?.state === "finalising" ? "Saving recording…" :
    status?.state === "recording" ? "Stop & save recording" : "Stop";
  const playingVersion = playingSession?.draft === undefined
    ? "Playing arrangement"
    : playingSession.draft ? "Playing draft" : "Playing saved song";
  const saveState = uncertainSave ? "Save unconfirmed" : dirty ? "Unsaved changes" : "Saved";
  const recording: SongRecording | undefined = prefs.selection?.session
    ? {
        session: prefs.selection.session,
        channels: [...new Set([...prefs.inputs, 17, 18])]
          .sort((a, b) => a - b)
          .map((input) => ({
            input,
            name:
              input >= 17
                ? `Click + cues ${input === 17 ? "L" : "R"}`
                : prefs.names[input] ||
                  status?.mixer.channels.find((c) => c.input === input)?.name ||
                  `Input ${input}`,
          })),
      }
    : undefined;
  const editingLocked = !!busy || !!uncertainSave || !!uncertainTransport;
  const blocked = editingLocked || !connected;
  const canSave = !blocked && !!library && !!draft && dirty;
  const canStop = !blocked && !referenceBusy && status?.state !== "finalising" &&
    (viewingRun || !!reference.position);
  const captureRunning = viewingRun && status?.songs?.capture;
  const sectionNavigation = viewingRun && status?.state === "songs" && entries.length > 0 &&
    !captureRunning && (!status.songs?.preview || referenceMode);
  const navigationBusy = blocked || referenceBusy || !!reference.position?.pending || !!status?.engine.song_jump_pending;
  const canJumpTo = (sectionId?: string) => !!sectionId && !navigationBusy &&
    (!referenceMode || !!reference.info?.anchors.some(anchor =>
      anchor.section_id === sectionId && anchor.bar === 1 && anchor.beat === 1 && anchor.seconds >= 0));
  const list = useMemo(() => (library?.songs || [])
    .filter((song) =>
      `${song.title} ${song.artist}`
        .toLowerCase()
        .includes(filter.trim().toLowerCase()),
    )
    .sort((a, b) => {
      const byTitle =
        a.title.localeCompare(b.title) || a.id.localeCompare(b.id);
      if (sort === "artist") return a.artist.localeCompare(b.artist) || byTitle;
      if (sort === "tempo")
        return (a.bpm ?? Infinity) - (b.bpm ?? Infinity) || byTitle;
      return byTitle;
    }), [library, filter, sort]);
  const bookStatuses = useMemo(() => new Map(library?.songs.map(song => [song.id, songBookStatus(song)] as const)), [library]);

  useLayoutEffect(() => {
    if (openingSong) return;
    if (view === "detail") {
      detailHeading.current?.focus({ preventScroll: true });
      window.scrollTo(0, 0);
    } else if (listReturn.current) {
      const { focus, x, y } = listReturn.current;
      if (focus?.isConnected && focus.getClientRects().length)
        focus.focus({ preventScroll: true });
      else listElement.current?.focus({ preventScroll: true });
      window.scrollTo(x, y);
    }
  }, [view, openingSong]);
  const loadCatalog = useEffectEvent((returningToList: boolean) => {
    const requestedRevision = library?.revision;
    let live = true;
    send<SongLibrary>({ action: "read", view: "catalog" })
      .then(value => {
        if (!live) return;
        setCatalogError("");
        setLibrary(current => {
          if (current?.revision !== requestedRevision) return current;
          if (returningToList && current?.revision === value.revision)
            return { ...current, reference_audio: value.reference_audio };
          return value;
        });
      })
      .catch(e => {
        if (live) setCatalogError(e.message || "Cannot read the song library.");
      });
    return () => { live = false; };
  });
  useEffect(() => {
    if (connected) return loadCatalog(false);
  }, [connected, catalogRetry, status?.storage_error]);
  const catalogRoute = !routeId;
  const wasInCatalog = useRef(catalogRoute);
  useEffect(() => {
    const returningToList = catalogRoute && !wasInCatalog.current;
    wasInCatalog.current = catalogRoute;
    if (connected && returningToList) return loadCatalog(true);
  }, [catalogRoute, connected]);
  useEffect(() => {
    if (!runId || !connected || !running) return;
    let live = true;
    send<SongSession | null>({ action: "session" })
      .then((value) => {
        if (live && value?.run_id === runId) setSession(value);
      })
      .catch((e) => {
        if (live) setError(e.message);
      });
    return () => {
      live = false;
    };
  }, [runId, connected, running]);
  useEffect(() => {
    if (!dirty) draftBase.current = draft;
  }, [draft, dirty]);
  const checkOutstanding = useEffectEvent(() => {
    if (uncertainTransport)
      void perform("Checking playback on the Pi", () => recoverTransport(uncertainTransport));
    else if (uncertainSave)
      void perform("Checking the saved song", () => recoverSave(uncertainSave));
  });
  useEffect(() => {
    if (connected) checkOutstanding();
  }, [connected]);
  useEffect(() => {
    setPrepared(null);
  }, [draft, options]);
  useEffect(() => {
    if (!dirty && !markerDirty && !reference.info?.alignment_dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty, markerDirty, reference.info?.alignment_dirty]);

  const edit = useCallback((next: Song) => {
    setDraft(next);
    setDirty(true);
  }, []);
  function canReplaceDraft() {
    return !editingLocked && (!dirty || window.confirm("Discard the unsaved song draft?"));
  }
  function openDetail(song: Song, reviewBook = false) {
    setBookReviewId(reviewBook ? song.id : undefined);
    if (routeId === song.id) return;
    if (view === "list") {
      listReturn.current = {
        focus:
          document.activeElement instanceof HTMLElement
            ? document.activeElement
            : null,
        x: window.scrollX,
        y: window.scrollY,
      };
    }
    const saved = library?.songs.some(entry => entry.id === song.id);
    const replacing = linkedSong || !!songLocation?.draftId;
    navigate(saved ? songPath(song.id) : libraryPath, {
      replace: replacing,
      state: {
        fromLibrary: songLocation?.fromLibrary || !replacing,
        draftId: saved ? undefined : song.id,
      } satisfies SongLocation,
    });
  }
  function backToSongs(replaceAfterRemoval = false) {
    if (replaceAfterRemoval) {
      bypassClose.current = true;
      navigate(libraryPath, { replace: true });
      bypassClose.current = false;
    } else if (songLocation?.fromLibrary) navigate(-1);
    else if (linkedSong || songLocation?.draftId) navigate(libraryPath, { replace: true });
  }
  function closeSongDetails() {
    setDetailsSongId(undefined);
    setTimingToolsSong(undefined);
  }
  function openDraft(song: Song) {
    if (!canReplaceDraft()) return false;
    if (draft?.id !== song.id)
      draftBase.current = library?.songs.find((saved) => saved.id === song.id) ?? null;
    edit(song);
    setPrepared(null);
    setError("");
    openSections();
    openDetail(song);
    return true;
  }
  function openSections() {
    setCaptureOpen(false);
    setAlignmentSongId(undefined);
  }
  async function fullLibrary() {
    if (library && !library.songs.some(song => song._catalog)) return library;
    const value = await send<SongLibrary>({action: "read"});
    setLibrary(value);
    return value;
  }
  function readSong(songId: string, catalogRevision: string | undefined) {
    return send<SavedSongDetail>({action: "read-song", song_id: songId, catalog_revision: catalogRevision});
  }
  function rememberDetail(detail: SavedSongDetail, requestedRevision: string | undefined) {
    setLibrary(current => {
      const base = current?.revision === detail.revision ? current :
        current?.revision === requestedRevision ? detail.catalog : undefined;
      if (!base) return current;
      return {...base, songs: base.songs.map(song => song.id === detail.song.id ? detail.song : song)};
    });
  }
  function choose(song: Song, reviewBook = false) {
    if (editingLocked) return;
    if (draft?.id === song.id && (dirty || !song._catalog)) {
      if (!dirty) setDraft(structuredClone(song));
      openSections();
      openDetail(song, reviewBook);
      return;
    }
    if (song._catalog) {
      if (!canReplaceDraft()) return;
      const revision = library?.revision;
      void perform("Opening song", async () => {
        const detail = await readSong(song.id, revision);
        rememberDetail(detail, revision);
        loadSavedSong(detail.song);
        openDetail(detail.song, reviewBook);
      });
      return;
    }
    const saved = library?.songs.find((entry) => entry.id === song.id);
    if (!saved) {
      openDraft(song);
      return;
    }
    if (!canReplaceDraft()) return;
    loadSavedSong(saved);
    openDetail(saved, reviewBook);
  }
  function loadSavedSong(saved: Song) {
    draftBase.current = saved;
    setDraft(structuredClone(saved));
    setDirty(false);
    openSections();
    setError("");
    setPrepared(null);
  }
  const openLinkedSong = useEffectEvent((saved: Song) => {
    if (draft?.id === saved.id) return;
    if (!canReplaceDraft()) {
      if (draft) {
        const existing = library?.songs.some(entry => entry.id === draft.id);
        navigate(existing ? songPath(draft.id) : libraryPath, {
          replace: true,
          state: { fromLibrary: songLocation?.fromLibrary, draftId: existing ? undefined : draft.id } satisfies SongLocation,
        });
      }
      return;
    }
    loadSavedSong(saved);
  });
  useEffect(() => {
    if (linkedRecord && !editingLocked && (linkedRecord._catalog || draft?.id !== linkedRecord.id)) {
      if (linkedRecord._catalog) {
        let live = true;
        const revision = library?.revision;
        readSong(linkedRecord.id, revision).then(detail => {
          if (!live) return;
          rememberDetail(detail, revision);
          openLinkedSong(detail.song);
        })
          .catch(error => { if (live) setError(String(error)); });
        return () => { live = false; };
      }
      openLinkedSong(linkedRecord);
    }
  }, [linkedRecord, editingLocked, library?.revision, draft?.id]);
  useEffect(() => {
    const draftId = songLocation?.draftId;
    // The first draft save gives the song a URL. Replacing it while the exit
    // dialog owns a navigation would cancel the pending return to the list.
    if (closeGuard.state !== "unblocked" || !draftId || !library?.songs.some(song => song.id === draftId)) return;
    navigate(songPath(draftId), { replace: true, state: { fromLibrary: songLocation.fromLibrary } satisfies SongLocation });
  }, [library, navigate, songLocation, closeGuard.state]);
  useEffect(() => {
    if (view === "list") {
      setShowtime(false);
      setPlaybackSettingsSongId(undefined);
      closeSongDetails();
    }
  }, [view]);
  async function perform(label: string, action: () => Promise<unknown>) {
    if (operationPending.current) return;
    operationPending.current = true;
    setBusy(label);
    setError("");
    try {
      await action();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The operation failed.");
    } finally {
      operationPending.current = false;
      setBusy("");
    }
  }
  function acceptSave(value: SongLibrary, attempt: SaveAttempt) {
    const saved = value.songs.find((song) => song.id === attempt.song.id);
    if (!saved) throw new Error("The Pi did not return the saved song. Your draft is kept.");
    setLibrary(value);
    setSavedInVisit(saved.id);
    setDraft(saved);
    draftBase.current = saved;
    setDirty(false);
    setConflict(null);
    closeSongDetails();
    notify("Song saved.");
  }
  async function recoverSave(attempt: SaveAttempt) {
    const { library: latest, saved } = await send<{ library: SongLibrary; saved: boolean }>({
      action: "save-recover", song: attempt.song, original: attempt.original,
    });
    if (saved) {
      if (!latest.revision) throw new Error("Save revision missing. Your draft is kept.");
      acceptSave(latest, attempt);
      setUncertainSave(null);
      return latest.revision;
    }
    setUncertainSave(null);
    setLibrary(latest);
    if (!equalSongValue(latest.songs.find((song) => song.id === attempt.song.id) ?? null, attempt.original)) {
      setConflict(latest);
      return;
    }
    notify("The Pi does not show this save. Your draft is kept. Choose Save song to try again.");
  }
  async function save(reviewed?: SongLibrary) {
    const base = reviewed ?? await fullLibrary();
    if (!draft || !base) return;
    if (!draft.title.trim()) {
      focusReviewField("song-title-input");
      throw new Error("Enter a song title before saving.");
    }
    const original = base.songs.find((song) => song.id === draft.id) ?? null;
    if (!reviewed && !equalSongValue(original, draftBase.current)) {
      setConflict(base);
      return;
    }
    const attempt = { song: draft, original };
    const songs = original
      ? base.songs.map((s) => (s.id === draft.id ? draft : s))
      : [...base.songs, draft];
    try {
      const value = await send<SongLibrary>({
        action: "save",
        revision: base.revision,
        songs,
      });
      const returned = value.songs.find(entry => entry.id === draft.id);
      // A changed payload may be valid server-side normalization. Re-read it
      // through save-recover, which compares normalized values without writing.
      if (!value.revision || value.revision === base.revision ||
          !equalSongValue(returned, JSON.parse(JSON.stringify(draft)))) {
        throw new Error("Waiting for confirmation of the song revision.");
      }
      acceptSave(value, attempt);
      return value.revision;
    } catch (e) {
      if (e instanceof ApiError && e.code === "edit_conflict") {
        const latest = await send<SongLibrary>({ action: "read" });
        setLibrary(latest);
        setConflict(latest);
      } else if (outcomeUnknown(e)) {
        setUncertainSave(attempt);
        setConflict(null);
        return await recoverSave(attempt);
      } else throw e;
    }
  }
  function leaveSong(proceed: () => void) {
    leavingAfterChoice.current = true;
    setSavedInVisit(undefined);
    setShowtime(false);
    setBookReviewId(undefined);
    setPlaybackSettingsSongId(undefined);
    closeSongDetails();
    setSectionReview(undefined);
    setCloseError("");
    proceed();
  }

  async function saveMajor(rows?: UnplacedRow[]) {
    if (!draft || operationPending.current || uncertainSave) return;
    const songId = draft.id;
    let saved = false;
    operationPending.current = true;
    setBusy("Saving major revision");
    setCloseError("");
    try {
      if (pendingReferenceEdits) {
        setCloseError("Choose Keep editing, then save or close the waveform draft and save or revert any alignment preview first.");
        return;
      }
      const revision = pendingSongEdits ? await save() : library?.revision;
      if (!revision) {
        setCloseError("The pending song edits were not confirmed. Keep editing to review the draft or resolve a conflict.");
        return;
      }
      saved = pendingSongEdits;
      const result = await send<{ id: string; library?: SongLibrary }>({ action: "version-major", song_id: songId, revision,
        ...(rows && { full_audio_review: true, expected_unplaced: rows }) });
      if (rows && !result.library) throw new Error("Studio did not confirm the full audio review. Reopen Version history to check the checkpoint.");
      if (result.library) {
        const reviewedSong = result.library.songs.find(song => song.id === songId);
        setLibrary(result.library);
        if (reviewedSong) setDraft(current => current?.id === songId ? reviewedSong : current);
      }
      setMajorSong(undefined);
      if (closeGuard.state === "blocked") leaveSong(closeGuard.proceed);
      else {
        setSavedInVisit(undefined);
        notify("Major revision saved.");
      }
    } catch (e) {
      const failure = e instanceof Error ? e.message : String(e);
      setCloseError(saved ? `The song edits were saved, but the major revision could not be confirmed: ${failure}` :
        `${pendingSongEdits ? "The song save" : "The major revision"} could not be confirmed: ${failure}`);
    } finally {
      operationPending.current = false;
      setBusy("");
    }
  }

  async function closeWithoutMajor(proceed: () => void) {
    if (operationPending.current || uncertainSave) return;
    if ((pendingSongEdits || pendingReferenceEdits) && !window.confirm("Close this song without saving the pending edits?")) return;
    operationPending.current = true;
    setBusy("Closing song");
    try {
      if (reference.info?.alignment_dirty) await reference.send("revert-alignment");
      discardSectionTimeline.current?.();
      discardToolsTimeline.current?.();
      setDraft(draftBase.current);
      setDirty(false);
      leaveSong(proceed);
    } catch (e) {
      setCloseError(`Could not discard the pending edits: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      operationPending.current = false;
      setBusy("");
    }
  }
  async function recoverTransport(attempt: TransportAttempt) {
    const { operation, recording, runId: attemptedRun, ...request } = attempt;
    const actual = await send<Status>({ action: "transport-recover", ...request });
    setStatus(actual);
    setUncertainTransport(null);
    if (operation === "start") {
      notify(actual.state === "idle"
        ? "The Pi is idle and the previous start cannot be replayed. Choose Play or Record to begin."
        : "Transport checked on the Pi. The current run is shown below.");
    } else if (actual.state === "idle" && !actual.error) {
      clearRunWarnings(attemptedRun);
      notify(recording
        ? "The Pi has stopped. Check the take in Library to confirm it was saved."
        : "Playback stopped.");
    } else if (actual.songs?.run_id === attemptedRun) {
      notify("The Pi still shows this run. Check its status before choosing Stop again.");
    }
  }
  function clearRunWarnings(endedRun?: string) {
    if (!endedRun) return;
    // A status update still describing the old run can arrive after Stop is confirmed.
    setStoppedRun(endedRun);
    dismissScope(endedRun);
  }
  async function transportCommand<T>(attempt: TransportAttempt, request: () => Promise<T>) {
    try {
      return await request();
    } catch (e) {
      if (!outcomeUnknown(e)) throw e;
      setPrepared(null);
      setUncertainTransport(attempt);
      await recoverTransport(attempt);
    }
  }
  async function start(token: string, recording?: SongRecording) {
    const value = await transportCommand({ operation: "start", token }, () => send<SongSession>({
      action: recording ? "record-start" : "start",
      token,
      recording,
    }));
    if (!value) return;
    setSession(value);
    captureKey.current = value.capture_key || "";
    setPrepared(null);
    setBoundaries([1]);
    if (value.capture) {
      setCaptureSong(structuredClone(value.song));
      setCaptureReview(null);
      setCaptureOpen(true);
    }
  }
  async function play(
    capture = false,
    preview = false,
    recording?: SongRecording,
  ) {
    if (!draft) return;
    if (options.reference && !capture && !preview && !recording) return playReference();
    const value = await send<{ token: string; warnings: string[] }>({
      action: "prepare",
      song: draft,
      options: {
        ...options,
        stop_at_end:
          options.stop_at_end && !!draft.arrangement?.sections.length,
      },
      capture,
      preview,
    });
    if (value.warnings.length && !capture) setPrepared({ ...value, recording });
    else await start(value.token, recording);
  }
  async function playReference() {
    if (!draft) return;
    const requestId = crypto.randomUUID();
    setPrepared(null);
    await transportCommand({ operation: "start", reference_request_id: requestId }, () =>
      send({ action: "reference-start", request_id: requestId, song: draft,
        options: { ...options, reference: true, bypass_section_bpm: false,
          reference_source: stemsReady ? options.reference_source : "master" },
        accept_unverified: true, use_bpm_grid: reference.info?.timing === "missing" }));
  }
  async function stop() {
    const recording = status?.state === "recording";
    const result = await transportCommand({ operation: "stop", recording, runId }, () =>
      send<{ok: boolean}>({ action: status?.songs?.reference || reference.position ? "reference-stop" : "stop", run_id: runId }));
    if (result?.ok) {
      clearRunWarnings(runId);
      notify(recording ? "Recording saved." : "Playback stopped.");
    }
    setPrepared(null);
  }
  async function capture(action: "mark" | "undo-mark" | "finish") {
    const value = await send<{
      boundaries: number[];
      arrangement?: Arrangement;
    }>({ action, run_id: runId, capture_key: captureKey.current });
    setBoundaries(value.boundaries);
    if (value.arrangement) {
      setCaptureReview(value.arrangement);
      notify(
        "Capture finished. Review and name the sections, then explicitly replace the arrangement.",
      );
    }
  }
  function option<K extends keyof SongOptions>(key: K, value: SongOptions[K]) {
    setOptions((previous) => ({ ...previous, [key]: value,
      ...(key === "reference" && value ? {bypass_section_bpm:false} : {}),
    }));
    if(reference.position && ['reference','click','voice','reference_volume','click_volume','voice_volume','route'].includes(key))
      reference.mix({[key]:value});
  }
  function stemMix(value: Required<StemMix>) {
    setOptions(previous => ({ ...previous, ...value }));
    if (reference.position) reference.mix(value);
  }
  const stemButtons = stemsReady && (!running || referenceMode) && (
    <StemButtons value={options} onChange={stemMix} disabled={blocked || referenceBusy || !!reference.position?.pending} />
  );

  function jumpTo(sectionId?: string) {
    if (!sectionNavigation || !sectionId || !canJumpTo(sectionId)) return;
    void perform("Moving to section", async () => {
      if (referenceMode) {
        await reference.send("jump-section", { section_id: sectionId });
      } else {
        await send({ action: "jump-section", run_id: runId, section_id: sectionId });
      }
    });
  }

  function sectionAction(sectionId?: string) {
    return sectionNavigation && canJumpTo(sectionId) ? () => jumpTo(sectionId) : undefined;
  }
  const referencePlaying = !!reference.position && !reference.position.paused;
  const referenceToggle = reference.position && !blocked && !referenceBusy && !reference.position.pending
    ? () => void perform(referencePlaying ? "Pausing song" : "Resuming song",
        () => reference.send(referencePlaying ? "pause" : "resume")) : undefined;
  const transport = {
    previous: sectionAction(entries[activeIndex - 1]?.section.id),
    next: activeIndex >= 0 ? sectionAction(entries[activeIndex + 1]?.section.id) : undefined,
    playPause: reference.position ? referenceToggle : canPlay ? () => void perform("Preparing song", () => play()) : undefined,
    playLabel: reference.position ? referencePlaying ? "Pause" : "Resume" : playLabel,
    playing: referencePlaying,
    stop: canStop ? () => void perform("Stopping song", stop) : undefined,
    stopLabel,
    primaryPlay: !running && !reference.position,
  };
  const restartSection = sectionNavigation && <TransportIconButton icon={RotateCcw}
    label="Restart section" action={sectionAction(entries[activeIndex]?.section.id)} />;

  const latestConflictSong = conflict?.songs.find((song) => song.id === draft?.id);
  const differences = useMemo(() => latestConflictSong && draft
    ? songDifferences(latestConflictSong, draft) : [], [latestConflictSong, draft]);
  const missingResearchFields = useMemo(() => {
    if (!draft?.source_map) return [];
    const fields: { label: string; id: string; section?: boolean }[] = [];
    if (invalidSongTempo(draft.bpm)) fields.push({ label: "Set the song tempo", id: "song-base-bpm" });
    if (!meters.includes(draft.meter ?? "")) fields.push({ label: "Choose the time signature", id: "song-base-meter" });
    for (const [index, section] of (draft.arrangement?.sections ?? []).entries()) {
      if (invalidWholeBars(section.bars)) fields.push({
        label: `Set bars for section ${index + 1}, ${section.name || "Unnamed section"}`,
        id: sectionFieldId(section.id, "bars"), section: true,
      });
    }
    return fields;
  }, [draft]);
  function applyTimingLibrary(value: SongLibrary) {
    setLibrary(value);
    const saved = value.songs.find(song => song.id === draft?.id);
    if (saved) {
      setSavedInVisit(saved.id);
      setDraft(current => equalSongValue(current, draft) ? saved : current);
    }
  }

  function applyAIRepair(value: SongLibrary) {
    applyTimingLibrary(value);
    notify("AI repair applied. You can recover the previous song from Version history.");
  }
  const aiRepairDisabled = blocked || running || pendingSongEdits || pendingReferenceEdits || !!busy;

  const reviewIndex = view === "detail" && draft?.id === sectionReview?.songId
    ? entries.findIndex(({ section }) => section.id === sectionReview?.sectionId)
    : -1;
  const reviewEntry = entries[reviewIndex];
  const reviewNeighbours = reviewIndex < 0 ? [] : entries
    .slice(Math.max(0, reviewIndex - 1), reviewIndex + 2)
    .filter(({ section }) => section.id !== reviewEntry.section.id && timingWarnings.has(section.id));
  const reviewScope = reviewEntry ? entries
    .filter(entry => entry === reviewEntry || reviewNeighbours.includes(entry))
    .map(({ section }) => section.id) : [];
  const openSectionTiming = useCallback((sectionId: string, kind: TimingKind) => {
    if (draft?.id) setSectionReview({ songId: draft.id, sectionId, kind });
  }, [draft?.id]);

  function focusReviewField(id: string, section?: boolean) {
    if (section) setCaptureOpen(false);
    else setDetailsSongId(draft?.id);
    requestAnimationFrame(() => {
      const field = document.getElementById(id);
      const details = field?.closest("details");
      if (details && !details.open) {
        if (section) details.querySelector("summary")?.click();
        else details.open = true;
      }
      requestAnimationFrame(() => field?.focus());
    });
  }
  const saveRecoveryNotice = uncertainSave && (
    <div className="notice" role="status">
      <p>The Pi has not confirmed the save. Your draft is still open.</p>
      <button disabled={!!busy || !connected}
        onClick={() => void perform("Checking the saved song", () => recoverSave(uncertainSave))}>
        Check the saved song
      </button>
    </div>
  );
  const transportRecoveryNotice = uncertainTransport && (
    <div className="notice" role="status">
      <p>The Pi has not confirmed what is playing. Check the transport before starting again.</p>
      <button disabled={!!busy || !connected}
        onClick={() => void perform("Checking playback on the Pi", () => recoverTransport(uncertainTransport))}>
        Check playback on the Pi
      </button>
    </div>
  );
  return (
    <div className="songs-page">
      {view === "detail" && draft && bookReviewId === draft.id && (
        <SongBookReview key={draft.id} song={draft}
          warnings={viewingRun ? sectionTimingWarnings(draft) : timingWarnings}
          locked={blocked || running || !!pendingReferenceEdits} dirty={dirty} onChange={edit}
          onDuplicate={(line, index, sectionId) => void perform("Marking duplicate lyric", async () => {
            const value = await send<SongLibrary>({ action: "version-lyric-duplicate", revision: library?.revision,
              song_id: draft.id, section_id: sectionId ?? null, index, lyric: line });
            applyTimingLibrary(value);
            notify("Lyric marked as a duplicate. The previous chart is in Version history.");
          })}
          restoreFocus={() => bookReviewButton.current ?? detailHeading.current}
          onClose={() => setBookReviewId(undefined)}
          onSave={() => { if (canSave) { setBookReviewId(undefined); void perform("Saving song", () => save()); } }}
          onTiming={(sectionId, kind) => { setBookReviewId(undefined); openSectionTiming(sectionId, kind); }} />
      )}
      {sectionReview && reviewEntry && draft && (
        <TimelineDialog
          title={`Timeline · section ${reviewIndex + 1}, ${reviewEntry.section.name || "Unnamed section"}`}
          onClose={() => setSectionReview(undefined)}
          restoreFocusFallback={() => document.getElementById(sectionFieldId(sectionReview.sectionId, "summary")) ?? detailHeading.current}
        >
          <TimingRepair
            key={reviewEntry.section.id}
            song={draft}
            library={library}
            sectionScope={{ sectionId: reviewEntry.section.id, combinedIds: reviewScope }}
            initialLane={sectionReview.kind}
            disabled={blocked || (running && !mixerPreview) || dirty}
            mixerOptions={options}
            mixerStemsReady={stemsReady}
            mixerPreview={mixerPreview}
            referenceIssue={timingReferenceIssue}
            referenceChecking={checkingTimingReference}
            canRecoverReference={reference.info?.asset === "retained" && !reference.info.alignment_dirty}
            sectionGaps={reference.info?.section_gaps}
            timelineDirty={sectionTimelineDirty}
            onOpenReference={(sectionId, recover) => {
              setSectionReview(undefined);
              openTimingAlignment(draft.id, sectionId, sectionReview.kind, recover);
            }}
            onSaved={applyTimingLibrary}
            onDraftChange={onSectionTimelineDraft}
            repairDisabled={aiRepairDisabled}
            onRepairSaved={applyAIRepair}
          />
        </TimelineDialog>
      )}
      {showtime && showtimeSong && <Showtime key={showtimeSong.id} song={showtimeSong} feed={songClock}
        runId={referenceMode ? reference.position?.run_id : viewingRun ? runId : undefined}
        leadInBars={!viewingRun && !reference.position ? Number(options.count_in) || 0 : undefined}
        bypassSectionBpm={bypassSectionBpm} reference={referenceMode?reference.info:undefined}
        connectionError={!connected || (referenceMode && !!reference.error)} completed={autoFinished} onExit={()=>setShowtime(false)}
        trailingControls={stemButtons}
        controls={<>
          <PlaybackButtons {...transport} />
          {restartSection}
        </>} />}

      <header className="songs-heading page-heading">
        <div>
          <span className="eyebrow">REHEARSE · ARRANGE · PERFORM</span>
          <h1>Songs</h1>
          <p>A shared library. One clock on your Pi.</p>
        </div>
        <div className="actions">
          {activityJob && <button onClick={() => setResearch({ kind: "activity", jobId: activityJob })}>
            Research activity
          </button>}
          <button onClick={() => setResearch(view === "detail" && draft
            ? { kind: "song", song: draft, reference: referenceSong?.id === draft.id ? reference.info : null }
            : { kind: "new" })}
            disabled={blocked || openingSong || !researchConnection.available}
            title={researchConnection.available ? "Research a song using the connected agent" : researchConnection.message}>
            <Search size={16} /> Research song
          </button>
          <button
            className="primary"
            disabled={blocked}
            onClick={() => openDraft(newSong())}
          >
            <Plus size={16} /> New song
          </button>
        </div>
      </header>
      {!researchConnection.available && <p className="hint">{researchConnection.message}{" "}
        <NavLink to="/setup?section=openai">Song lookup settings</NavLink></p>}
      {openingSong && !error && <p role="status">{connected ? "Opening saved song…" : "Waiting for the Pi to open this song…"}</p>}
      {busy && (view !== "detail" || showtime) && (
        <p className="hint" role="status">
          {busy}…
        </p>
      )}
      {!alignmentOpen && transportRecoveryNotice}
      {!songDetailsOpen && saveRecoveryNotice}
      {running && (view === "list" || !viewingRun) && (
        <section
          className="song-playing-banner"
          aria-label="Current song playback"
        >
          <div>
            <span className="eyebrow">
              {status?.state === "recording"
                ? "PLAYING · RECORDING"
                : "PLAYING ON THE PI"}
            </span>
            <strong>
              {playingSession?.song.title ||
                status?.songs?.title ||
                "Song playback"}
            </strong>
          </div>
          <div className="actions">
            <button
              disabled={!playingSession}
              onClick={() => {
                if (playingSession)
                  choose(
                    library?.songs.find(
                      (song) => song.id === playingSession.song.id,
                    ) || playingSession.song,
                  );
              }}
            >
              <Music2 size={16} /> Open playing song
            </button>
            <button
              disabled={blocked}
              onClick={() => void perform("Stopping song", stop)}
            >
              <Square size={16} />{" "}
              {status?.state === "recording" ? "Stop & save recording" : "Stop"}
            </button>
          </div>
        </section>
      )}
      <div className="songs-layout">
        <section
          className="song-catalog"
          hidden={view !== "list" || openingSong}
          ref={listElement}
          tabIndex={-1}
          aria-label="Song library"
        >
          <div className="section-heading">
            <div>
              <span className="eyebrow">SONG LIBRARY</span>
              <h2>
                All songs{" "}
                <span className="song-count">
                  {library?.songs.length ?? "—"}
                </span>
              </h2>
            </div>
            <div className="actions song-library-tools">
              <button
                disabled={blocked}
                onClick={() => upload.current?.click()}
              >
                <Upload size={15} /> Import JSON
              </button>
              <button
                disabled={!library}
                onClick={() => void perform("Exporting library", async () => {
                  const value = await fullLibrary();
                  download({version: 1, songs: value.songs}, "xr18-songs.json");
                })}
              >
                <Download size={15} /> Export library
              </button>
              <div className="actions">
                <button
                  disabled={
                    blocked || dirty || !library?.can_undo
                  }
                  onClick={() =>
                    void perform("Undoing library edit", async () => {
                      const value = await send<SongLibrary>({
                        action: "undo",
                        revision: library?.revision,
                      });
                      setLibrary(value);
                      setDraft(
                        (previous) =>
                          value.songs.find((s) => s.id === previous?.id) ||
                          null,
                      );
                    })
                  }
                >
                  Undo
                </button>
                <button
                  disabled={
                    blocked || dirty || !library?.can_redo
                  }
                  onClick={() =>
                    void perform("Redoing library edit", async () => {
                      const value = await send<SongLibrary>({
                        action: "redo",
                        revision: library?.revision,
                      });
                      setLibrary(value);
                      setDraft(
                        (previous) =>
                          value.songs.find((s) => s.id === previous?.id) ||
                          null,
                      );
                    })
                  }
                >
                  Redo
                </button>
              </div>
            </div>
          </div>
          {draft &&
            (dirty ||
              !library?.songs.some((song) => song.id === draft.id)) && (
              <div className="song-draft-banner">
                <div>
                  <strong>{draft.title}</strong>
                  <span>Unsaved changes stay here while you browse.</span>
                </div>
                <button onClick={() => openDetail(draft)}>Continue draft</button>
              </div>
            )}
          <div className="searchbar song-catalog-search">
            <Search size={17} aria-hidden="true" />
            <input
              aria-label="Search song library"
              placeholder="Find a song or artist…"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            />
            {filter && (
              <button
                className="icon"
                aria-label="Clear song search"
                onClick={() => setFilter("")}
              >
                <X size={16} />
              </button>
            )}
            <select
              aria-label="Sort songs"
              value={sort}
              onChange={(e) => setSort(e.target.value)}
            >
              <option value="title">Title</option>
              <option value="artist">Artist</option>
              <option value="tempo">Tempo</option>
            </select>
          </div>
          {catalogError || status?.storage_error ? (
            <div className="song-list-message" role="alert">
              <p>{catalogError || ("Song library unavailable. " + status?.storage_error)}</p>
              <button disabled={!connected} onClick={() => setCatalogRetry(n => n + 1)}>Retry library</button>
            </div>
          ) : !library ? (
            <p className="song-list-message" role="status">
              {error
                ? "The song library could not be loaded."
                : connected
                  ? "Reading songs…"
                  : "Connect to the Pi to load your songs."}
            </p>
          ) : !library.songs.length ? (
            <div className="song-empty">
              <BookOpen size={44} />
              <h2>Your next rehearsal starts here</h2>
              <p>Create a song, research a recording, or import a song map.</p>
              <button disabled={blocked} onClick={() => openDraft(newSong())}>
                Create your first song
              </button>
            </div>
          ) : !list.length ? (
            <div className="song-list-message" role="status">
              <p>No songs match “{filter}”.</p>
              <button onClick={() => setFilter("")}>Clear search</button>
            </div>
          ) : (
            <>
              <div className="table-scroll song-table">
                <table aria-label="Songs">
                  <thead>
                    <tr>
                      {["Song", "Artist", "BPM", "Meter", "Key", "Status"].map(
                        (heading) => (
                          <th scope="col" key={heading}>
                            {heading}
                          </th>
                        ),
                      )}
                    </tr>
                  </thead>
                  <tbody>
                    {list.map((song) => (
                      <tr
                        key={song.id}
                        className={draft?.id === song.id ? "chosen" : ""}
                        onClick={(event) => {
                          event.currentTarget
                            .querySelector("button")
                            ?.focus({ preventScroll: true });
                          choose(song);
                        }}
                      >
                        <td>
                          <button
                            aria-describedby={`song-row-audio-${encodeURIComponent(song.id)}`}
                            onClick={(event) => {
                              event.stopPropagation();
                              choose(song);
                            }}
                          >
                            <SongAudioIcon id={`song-row-audio-${encodeURIComponent(song.id)}`}
                              status={library.reference_audio?.[song.id]} />
                            <strong>{song.title}</strong>
                          </button>
                        </td>
                        <td>{song.artist || "Artist not set"}</td>
                        <td>{displayBpm(song.bpm, "—")}</td>
                        <td>{song.meter || "—"}</td>
                        <td>{song.key || "—"}</td>
                        <td><div className="song-status-cell">
                          <SongListStatus
                            bookStatus={bookStatuses.get(song.id)}
                            onOpenSections={review => choose(song, review)}
                            playing={playingSongId === song.id}
                            unsaved={
                              (draft?.id === song.id && dirty)
                            }
                            needsReview={!!library.issues[song.id]?.length}
                          />
                        </div></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="song-cards">
                {list.map((song) => (
                  <div
                    key={song.id}
                    className={`song-card ${draft?.id === song.id ? "chosen" : ""}`}
                  >
                    <button
                      className="song-card-open"
                      aria-labelledby={`song-card-title-${encodeURIComponent(song.id)}`}
                      aria-describedby={`song-card-details-${encodeURIComponent(song.id)} song-card-audio-${encodeURIComponent(song.id)}`}
                      onClick={() => choose(song)}
                    >
                      <span className="song-card-title" id={`song-card-title-${encodeURIComponent(song.id)}`}>
                        <SongAudioIcon id={`song-card-audio-${encodeURIComponent(song.id)}`}
                          status={library.reference_audio?.[song.id]} />
                        <strong>{song.title}</strong>
                      </span>
                      <span id={`song-card-details-${encodeURIComponent(song.id)}`}>
                        {song.artist || "Artist not set"} ·{" "}
                        {displayBpm(song.bpm, "—")} BPM · {song.meter || "Meter unknown"} ·{" "}
                        {song.key || "Key unknown"}
                      </span>
                    </button>
                    <SongListStatus
                      bookStatus={bookStatuses.get(song.id)}
                      onOpenSections={review => choose(song, review)}
                      playing={playingSongId === song.id}
                      unsaved={
                        (draft?.id === song.id && dirty)
                      }
                      needsReview={!!library.issues[song.id]?.length}
                    />
                  </div>
                ))}
              </div>
            </>
          )}
        </section>
        {view === "detail" && draft && (
          <section className="song-workspace" ref={workspaceControls.workspace}>
            <div className="song-back">
              <button onClick={() => backToSongs()}>
                <ArrowLeft size={17} aria-hidden="true" /> Back to songs
              </button>
              <button type="button" aria-haspopup="dialog" disabled={blocked} onClick={() => {
                requestMajorOnExit.current = true;
                backToSongs();
              }}>Save and exit</button>
              <div className="song-save-actions">
                <span className="song-save-state" role="status">{saveState}</span>
                <button className="primary" aria-disabled={!canSave}
                  onClick={() => { if (canSave) void perform("Saving song", () => save()); }}>
                  Save song
                  {draft.source_map ? " · accept reviewed map" : ""}
                </button>
              </div>
            </div>
            <>
              <header className="song-titlebar">
                <div>
                  <h2 ref={detailHeading} tabIndex={-1}>
                    {activeSong?.title ||
                      (awaitingArrangement
                        ? status?.songs?.title
                        : "Untitled song")}
                  </h2>
                  <p>
                    {activeSong?.artist || "Artist not set"} ·{" "}
                    {activeSong?.recording || "Recording not specified"}
                    {total ? ` · ${total} bars` : ""}
                  </p>
                </div>
                <div className="song-tags">
                  {library?.songs.some(song => song.id === draft.id) &&
                    <button disabled={editingLocked} onClick={() => setHistorySong(draft.id)}>Version history</button>}
                  {viewingRun && (
                    <span>
                      {awaitingArrangement
                        ? "Loading playing arrangement…"
                        : !connected
                          ? `Last confirmed: ${playingVersion.toLowerCase()}`
                          : playingVersion}
                    </span>
                  )}
                  <div className="song-title-actions">
                    {library?.songs.some(song => song.id === draft.id) && (
                      <SongRepairButton key={draft.id} songId={draft.id} revision={library.revision}
                        disabled={aiRepairDisabled || !draft.arrangement?.sections.length} onSaved={applyAIRepair} />
                    )}
                    {(timingWarnings.size > 0 || hasUnassignedLyrics(draft)) && (
                      <button ref={bookReviewButton} aria-haspopup="dialog" onClick={() => setBookReviewId(draft.id)}>
                        <CircleAlert size={16} aria-hidden="true" /> Review song book warnings
                      </button>
                    )}
                    <button ref={detailsButton} aria-haspopup="dialog" onClick={() => setDetailsSongId(draft.id)}>
                      Song details
                    </button>
                    <button
                      onClick={() => {
                        setShowtime(true);
                        setCaptureOpen(false);
                      }}
                    >
                      Showtime
                    </button>
                  </div>
                  <span>{displayBpm(activeSong?.bpm)} BPM</span>
                  <span>{activeSong?.meter || "?"}</span>
                  <span>{activeSong?.key || "Key ?"}</span>
                </div>
              </header>
              <div className="song-rehearsal" ref={workspaceControls.toolbar}>
                <p className="song-sr-status" role="status" aria-atomic="true">
                  {viewingRun && connected && !awaitingArrangement
                    ? position?.phase === "count-in"
                      ? `Count-in. ${playingVersion}.`
                      : `${playingVersion}.${activeIndex >= 0 && activeSection ? ` Section ${activeIndex + 1}, ${activeSection.name}.` : ""}`
                    : ""}
                </p>
                <div
                  className="song-play-actions song-transport"
                  role="group"
                  aria-label="Playback controls"
                >
                  <PlaybackButtons {...transport} keepFocus />
                  {restartSection}
                  <div className="song-toolbar-actions">
                    {!running && (
                      <button
                        type="button"
                        className="record-button transport-icon"
                        aria-label="Record song from beginning"
                        disabled={!canStart || !recording || referenceMode}
                        title={
                          referenceMode
                            ? "Recording with reference audio is not yet supported."
                            : "Record song from beginning"
                        }
                        onClick={() =>
                          void perform("Preparing recording and song", () =>
                            play(false, false, recording),
                          )
                        }
                      >
                        <Disc3 size={18} aria-hidden="true" />
                      </button>
                    )}
                    <ReferenceStemSplit key={draft.id} split={split}
                      disabled={blocked || referenceBusy || (running && !reference.position)} />
                    <button type="button" className="transport-icon" title="Playback settings"
                      aria-label="Playback settings" aria-haspopup="dialog"
                      onClick={() => setPlaybackSettingsSongId(draft.id)}>
                      <Settings size={19} aria-hidden="true" />
                    </button>
                  </div>
                  {sectionWorkspace && viewingRun && position?.phase === "song" && !awaitingArrangement && (
                    <button className="song-follow" aria-label="Jump to playing section" title="Jump to playing section" onClick={workspaceControls.jumpToSection}>
                      <LocateFixed className="song-follow-icon" size={17} aria-hidden="true" />
                      <span className="song-follow-label">Jump to playing section</span>
                      <span className="song-follow-short" aria-hidden="true">Jump to section</span>
                    </button>
                  )}
                  {busy && <span className="song-save-state" role="status">{busy}…</span>}
                  {stemButtons}
                </div>
              </div>
                <div
                  className="song-options song-quick-options"
                  role="group"
                  aria-label="Rehearsal options"
                >
                  <label>
                    Count-in
                    <select
                      disabled={running || referenceBusy}
                      value={options.count_in}
                      onChange={(e) => option("count_in", e.target.value)}
                    >
                      <option value="off">Off</option>
                      {[1, 2, 4].map((n) => (
                        <option key={n} value={String(n)}>
                          {n} {n === 1 ? "bar" : "bars"}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="song-toggle">
                    <input
                      type="checkbox"
                      checked={options.click}
                      disabled={
                        (running && !reference.position) || referenceBusy
                      }
                      onChange={(e) => option("click", e.target.checked)}
                    />{" "}
                    Click
                  </label>
                  <label className="song-toggle">
                    <input
                      type="checkbox"
                      checked={options.voice}
                      disabled={
                        (running && !reference.position) || referenceBusy
                      }
                      onChange={(e) => option("voice", e.target.checked)}
                    />{" "}
                    Spoken cues
                  </label>
                  <label className="song-toggle">
                    <input
                      type="checkbox"
                      checked={options.reference}
                      disabled={(running && !reference.position) || referenceBusy}
                      onChange={(e) => {
                        option("reference", e.target.checked);
                        setPrepared(null);
                      }}
                    />{" "}
                    Reference audio
                  </label>
                  {viewingRun && !referenceMode && !captureRunning && !status?.songs?.preview && (
                    <NavLink className="button" to="/record">
                      {status?.state === "recording" ? "View recording" : "Record with click"}
                    </NavLink>
                  )}
                </div>
              {prepared && (
                <div className="notice">
                  <strong>Timeline ready · review speech</strong>
                  {prepared.recording && (
                    <p>
                      New recording in {prepared.recording.session} ·{" "}
                      {prepared.recording.channels.length} tracks, including
                      17/18. The count-in is recorded.
                    </p>
                  )}
                  <ul>
                    {prepared.warnings.map((warning, i) => (
                      <li key={i}>{warning}</li>
                    ))}
                  </ul>
                  <div className="actions">
                    <button
                      disabled={!canStart}
                      className="primary"
                      onClick={() =>
                        void perform("Starting song", () =>
                          start(prepared.token, prepared.recording),
                        )
                      }
                    >
                      {prepared.recording
                        ? "Record song with available cues"
                        : "Start with available cues"}
                    </button>
                    <button onClick={() => setPrepared(null)}>
                      Back to editing
                    </button>
                  </div>
                </div>
              )}
              {missingResearchFields.length > 0 && (
                <div className="notice">
                  {missingResearchFields.length > 0 && (
                    <>
                      <strong>Missing research values</strong>
                      <ul className="song-review-links">
                        {missingResearchFields.map(({ id, label, section }) => (
                          <li key={id}><button disabled={editingLocked || viewingRun}
                            onClick={() => focusReviewField(id, section)}>{label}</button></li>
                        ))}
                      </ul>
                    </>
                  )}
                </div>
              )}
              {playbackSettingsOpen && (
                <Modal title="Playback settings" className="playback-settings-dialog"
                  onClose={() => setPlaybackSettingsSongId(undefined)}>
                  <fieldset className="playback-settings-group">
                    <legend>Levels</legend>
                    <VolumeSlider label="Click" name="Click volume" value={options.click_volume}
                      disabled={playbackLevelsLocked} onChange={value => option("click_volume", value)} />
                    <VolumeSlider label="Voice" name="Voice volume" value={options.voice_volume}
                      disabled={playbackLevelsLocked} onChange={value => option("voice_volume", value)} />
                    <VolumeSlider label="Reference" name="Reference volume" value={options.reference_volume}
                      disabled={playbackLevelsLocked || !options.reference} onChange={value => option("reference_volume", value)} />
                  </fieldset>
                  {stemsReady && <StemLevelControls value={options} onChange={stemMix} disabled={playbackLevelsLocked} />}
                  <fieldset className="playback-settings-group">
                    <legend>Timing and output</legend>
                    <label className="playback-settings-select">
                      <span>Output</span>
                      <select
                        value={options.route}
                        disabled={playbackLevelsLocked}
                        onChange={(e) =>
                          option(
                            "route",
                            e.target.value as SongOptions["route"],
                          )
                        }
                      >
                        <option value="mono">Mono · 17 + 18</option>
                        <option value="left">Left only · 17</option>
                        <option value="right">Right only · 18</option>
                      </select>
                    </label>
                    <label className="song-toggle">
                      <input
                        type="checkbox"
                        checked={options.bypass_section_bpm}
                        disabled={running || referenceBusy || options.reference}
                        onChange={(e) =>
                          option("bypass_section_bpm", e.target.checked)
                        }
                      />
                      Use song default BPM (bypass section tempos)
                    </label>
                    <label className="song-toggle">
                      <input
                        type="checkbox"
                        checked={
                          options.stop_at_end &&
                          !!draft.arrangement?.sections.length
                        }
                        disabled={
                          running ||
                          referenceBusy ||
                          options.reference ||
                          blocked ||
                          !draft.arrangement?.sections.length
                        }
                        onChange={(e) =>
                          option("stop_at_end", e.target.checked)
                        }
                      />
                      Stop at song end
                    </label>
                    <label className="playback-settings-select">
                      <span>Recording tail</span>
                      <select
                        aria-label="Recording tail"
                        value={options.record_tail_seconds}
                        disabled={
                          running ||
                          referenceBusy ||
                          options.reference ||
                          blocked ||
                          !options.stop_at_end ||
                          !draft.arrangement?.sections.length
                        }
                        onChange={(e) =>
                          option("record_tail_seconds", Number(e.target.value))
                        }
                      >
                        {Array.from({ length: 31 }, (_, n) => (
                          <option key={n} value={n}>
                            {n} {n === 1 ? "second" : "seconds"}
                          </option>
                        ))}
                      </select>
                    </label>
                  </fieldset>
                  <div className="actions">
                    <button type="button"
                      disabled={!canStart || options.reference || referenceBusy ||
                        !draft.arrangement?.sections.length || !options.voice}
                      onClick={() => {
                        setPlaybackSettingsSongId(undefined);
                        void perform("Preparing first cue preview", () => play(false, true));
                      }}>
                      <Volume2 size={16} aria-hidden="true" /> Preview cue
                    </button>
                    <button type="button" className="primary" onClick={() => setPlaybackSettingsSongId(undefined)}>
                      Done
                    </button>
                  </div>
                </Modal>
              )}
              {songDetailsOpen && (
                <Modal title="Song details" onClose={closeSongDetails} restoreFocusFallback={() => detailsButton.current}>
                  {saveRecoveryNotice}
                  <div className="song-editor song-details-form">
                    <fieldset
                      className="song-metadata song-section-content"
                      disabled={editingLocked || viewingRun}
                    >
                      <label>
                        Song title
                        <input
                          id="song-title-input"
                          aria-invalid={!draft.title.trim() || undefined}
                          aria-describedby={
                            !draft.title.trim() ? "song-title-error" : undefined
                          }
                          value={draft.title}
                          maxLength={240}
                          onChange={(e) =>
                            edit({ ...draft, title: e.target.value })
                          }
                        />
                        {!draft.title.trim() && (
                          <small id="song-title-error" className="error-text">
                            Enter a song title.
                          </small>
                        )}
                      </label>
                      <label>
                        Artist
                        <input
                          value={draft.artist}
                          maxLength={240}
                          onChange={(e) =>
                            edit({ ...draft, artist: e.target.value })
                          }
                        />
                      </label>
                      <label className="song-recording-field">
                        Recording version
                        <input
                          value={draft.recording}
                          maxLength={240}
                          placeholder="Album, performance or recording version"
                          onChange={(e) =>
                            edit({ ...draft, recording: e.target.value })
                          }
                        />
                      </label>
                      <label>
                        Base BPM
                        <input
                          id="song-base-bpm"
                          aria-label="Base BPM"
                          aria-invalid={
                            invalidSongTempo(draft.bpm) || undefined
                          }
                          aria-describedby={
                            invalidSongTempo(draft.bpm)
                              ? "song-bpm-error"
                              : undefined
                          }
                          type="number"
                          min={30}
                          max={300}
                          step="any"
                          value={draft.bpm ?? ""}
                          placeholder="Unknown"
                          onChange={(e) =>
                            edit({ ...draft, bpm: number(e.target.value) })
                          }
                        />
                        {invalidSongTempo(draft.bpm) && (
                          <small id="song-bpm-error" className="error-text">
                            Set 30–300 BPM before playing.
                          </small>
                        )}
                      </label>
                      <label>
                        Key
                        <input
                          value={draft.key || ""}
                          maxLength={80}
                          placeholder="Unknown"
                          onChange={(e) =>
                            edit({ ...draft, key: e.target.value })
                          }
                        />
                      </label>
                      <label>
                        Base meter
                        <select
                          id="song-base-meter"
                          aria-label="Base meter"
                          aria-invalid={
                            !meters.includes(draft.meter ?? "") || undefined
                          }
                          aria-describedby={
                            !meters.includes(draft.meter ?? "")
                              ? "song-meter-error"
                              : undefined
                          }
                          value={draft.meter || ""}
                          onChange={(e) =>
                            edit({ ...draft, meter: e.target.value || null })
                          }
                        >
                          <option value="">Unknown</option>
                          {meters.map((m) => (
                            <option key={m}>{m}</option>
                          ))}
                        </select>
                        {!meters.includes(draft.meter ?? "") && (
                          <small id="song-meter-error" className="error-text">
                            Choose a time signature before playing.
                          </small>
                        )}
                      </label>
                      <label>
                        Compound pulse
                        <select
                          value={draft.pulse}
                          onChange={(e) =>
                            edit({
                              ...draft,
                              pulse: e.target.value as Song["pulse"],
                            })
                          }
                        >
                          <option value="dotted">
                            Dotted quarter (6/8, 9/8, 12/8)
                          </option>
                          <option value="written">Each written beat</option>
                        </select>
                      </label>
                    </fieldset>
                    <div className="actions">
                      <button onClick={() => { setCaptureOpen(true); closeSongDetails(); }}>
                        Record structure
                      </button>
                      <button
                        disabled={blocked}
                        onClick={() =>
                          download(
                            { version: 1, songs: [draft] },
                            "xr18-song.json",
                          )
                        }
                      >
                        <Download size={15} /> Export song
                      </button>
                      <button
                        disabled={blocked || running}
                        onClick={() => {
                          const duplicate = structuredClone(draft);
                          duplicate.id = id();
                          duplicate.title += " (copy)";
                          if (openDraft(duplicate)) closeSongDetails();
                        }}
                      >
                        Duplicate song
                      </button>
                      <button
                        disabled={
                          blocked ||
                          running ||
                          !library?.songs.some((s) => s.id === draft.id)
                        }
                        onClick={() =>
                          void perform("Deleting song", async () => {
                            const current = await fullLibrary();
                            const value = await send<SongLibrary>({
                              action: "save",
                              revision: current.revision,
                              songs: current.songs.filter(
                                (s) => s.id !== draft.id,
                              ),
                            });
                            if (!value.revision || value.songs.some(song => song.id === draft.id))
                              throw new Error("Song removal was not confirmed. Your draft is kept.");
                            setLibrary(value);
                            setDraft(null);
                            setDirty(false);
                            backToSongs(true);
                            notify("Song removed. Undo restores it.");
                          })
                        }
                      >
                        <Trash2 size={15} /> Delete song
                      </button>
                    </div>
                  </div>
                  <details className="song-timing-details" onToggle={(event) => {
                    setTimingToolsSong(event.currentTarget.open ? draft.id : undefined);
                  }}>
                    <summary>Timing and sources</summary>
                  <div className="song-tool-body">
                    {library?.issues[draft.id]?.length ? (
                      <div className="notice">
                        <strong>Saved structure needs attention</strong>
                        <ul>
                          {library.issues[draft.id].map((issue, i) => (
                            <li key={i}>{issue}</li>
                          ))}
                        </ul>
                      </div>
                    ) : null}
                    <SourceNotes song={draft} />
                    <ReferencePlayback song={draft} info={reference.info} />
                    {draft.unresolved_structure?.length ? (
                      <div className="notice">
                        <ul>
                          {draft.unresolved_structure.map((note, index) => (
                            <li key={index}>{note}</li>
                          ))}
                        </ul>
                        <button
                          disabled={editingLocked || viewingRun}
                          onClick={() =>
                            edit({ ...draft, unresolved_structure: [] })
                          }
                        >
                          I have corrected these source bar conflicts
                        </button>
                      </div>
                    ) : null}
                    {draft.unresolved_timing_changes?.length ? (
                      <div className="notice">
                        <p>
                          These source changes need section boundaries or manual
                          correction.
                        </p>
                        <pre>
                          {JSON.stringify(
                            draft.unresolved_timing_changes,
                            null,
                            2,
                          )}
                        </pre>
                        <button
                          disabled={editingLocked || viewingRun}
                          onClick={() =>
                            edit({ ...draft, unresolved_timing_changes: [] })
                          }
                        >
                          I have applied these timing changes
                        </button>
                      </div>
                    ) : null}
                    {timingToolsSong === draft.id && (activeSong && library?.songs.some(song => song.id === activeSong.id) ? (
                      <TimingRepair
                        key={activeSong.id}
                        song={activeSong}
                        library={library}
                        disabled={blocked || (running && !mixerPreview) || dirty}
                        mixerOptions={options}
                        mixerStemsReady={stemsReady}
                        mixerPreview={mixerPreview}
                        referenceIssue={timingReferenceIssue}
                        referenceChecking={checkingTimingReference}
                        canRecoverReference={reference.info?.asset === "retained" && !reference.info.alignment_dirty}
                        sectionGaps={reference.info?.section_gaps}
                        timelineDirty={toolsTimelineDirty}
                        onOpenReference={(sectionId, recover) => {
                          closeSongDetails();
                          openTimingAlignment(draft.id, sectionId, "chords", recover);
                        }}
                        onSaved={applyTimingLibrary}
                        onDraftChange={onToolsTimelineDraft}
                        repairDisabled={aiRepairDisabled}
                        onRepairSaved={applyAIRepair}
                      />
                    ) : (
                      <p className="hint">
                        Save the song to research timing against its recording.
                      </p>
                    ))}
                  </div>
                  </details>
                  <div className="dialog-actions">
                    <button type="button" onClick={closeSongDetails}>Done</button>
                    <button type="button" className="primary" disabled={!canSave}
                      onClick={() => void perform("Saving song", () => save())}>
                      {busy === "Saving song" ? "Saving song…" : "Save song"}
                    </button>
                  </div>
                </Modal>
              )}
              <div className="song-performance" hidden={captureOpen}>
                <section className="song-stage">
                  <div className="song-stage-top">
                    <span className="eyebrow">ON STAGE</span>
                    <span className="song-status">
                      {uncertainTransport || !connected
                        ? "STATUS UNKNOWN"
                        : status?.state === "finalising" && viewingRun
                          ? "SAVING RECORDING"
                          : autoFinished
                            ? "FINISHED"
                            : tailing
                              ? "RECORDING TAIL"
                              : position?.phase === "count-in"
                                ? "COUNT-IN"
                                : position?.phase === "completed"
                                  ? "COMPLETE"
                                  : viewingRun
                                    ? reference.position?.paused
                                      ? "PAUSED"
                                      : "PLAYING"
                                    : "READY"}
                    </span>
                  </div>
                  <p className="eyebrow">
                    {autoFinished
                      ? "SONG FINISHED"
                      : position?.phase === "count-in"
                        ? `COUNT-IN ${position.count_in_bar} OF ${position.count_in_bars}`
                        : position?.phase === "completed"
                          ? "STRUCTURE COMPLETE"
                          : !viewingRun && options.count_in !== "off"
                            ? `START WITH ${options.count_in} COUNT-IN BARS`
                            : "CURRENT SECTION"}
                  </p>
                  <h3>
                    {autoFinished
                      ? status?.engine.song_recording
                        ? "Recording saved"
                        : "Song finished"
                      : tailing
                        ? "Capturing final notes"
                        : position?.phase === "completed"
                          ? "Keep the groove"
                          : reference.position && !position
                            ? "Audio-only passage"
                            : position?.section_name ||
                              first?.name ||
                              "Metronome"}
                  </h3>
                  <div className="song-bar-number">
                    {viewingRun && position?.phase === "song"
                      ? String(position.section_bar).padStart(2, "0")
                      : "—"}
                    <small> / {activeSection?.bars ?? "—"}</small>
                  </div>
                  <p className="song-bar-caption">
                    {autoFinished
                      ? "Ready for another take."
                      : tailing
                        ? `Click stopped · saving in ${(status?.engine.record_tail_remaining_seconds ?? 0).toFixed(1)} s`
                        : position?.phase === "completed"
                          ? "The click continues until you stop."
                          : `Song bar ${position?.song_bar || "—"}${total ? ` of ${total}` : ""}`}
                  </p>
                  <div
                    className="song-beats"
                    aria-label={`Beat ${position?.beat || 0}`}
                  >
                    {Array.from(
                      {
                        length:
                          position?.beats ||
                          (activeSong?.meter
                            ? Number(activeSong.meter.split("/")[0])
                            : 4),
                      },
                      (_, i) => (
                        <span
                          key={i}
                          className={
                            viewingRun && !tailing && position?.beat === i + 1
                              ? "lit"
                              : ""
                          }
                        >
                          {i + 1}
                        </span>
                      ),
                    )}
                  </div>
                  {referenceMode ? (
                    <progress
                      aria-label="Section progress"
                      max={activeSection?.bars || 1}
                      value={
                        position?.phase === "song"
                          ? position.section_bar -
                            1 +
                            (position.beat - 1) / position.beats
                          : 0
                      }
                    />
                  ) : (
                    <SongProgress
                      feed={songClock}
                      runId={viewingRun ? runId : undefined}
                      position={position}
                      bars={activeSection?.bars || 1}
                    />
                  )}
                  <div className="song-tempo">
                    <strong>
                      {displayBpm(position?.bpm ??
                        (bypassSectionBpm ? activeSong?.bpm : first?.bpm) ?? activeSong?.bpm)}
                      <small> BPM</small>
                    </strong>
                    <span>
                      {position?.meter || first?.meter || activeSong?.meter}
                    </span>
                    <button
                      aria-label="Reduce tempo by one BPM"
                      disabled={
                        referenceMode ||
                        blocked ||
                        !viewingRun ||
                        !!captureRunning ||
                        tailing
                      }
                      onClick={() =>
                        void perform("Scheduling tempo change", async () => {
                          await send({
                            action: "nudge",
                            run_id: runId,
                            delta: -1,
                          });
                        })
                      }
                    >
                      −
                    </button>
                    <span className="song-offset">
                      {(position?.offset || 0) >= 0 ? "+" : ""}
                      {position?.offset || 0}
                    </span>
                    <button
                      aria-label="Increase tempo by one BPM"
                      disabled={
                        referenceMode ||
                        blocked ||
                        !viewingRun ||
                        !!captureRunning ||
                        tailing
                      }
                      onClick={() =>
                        void perform("Scheduling tempo change", async () => {
                          await send({
                            action: "nudge",
                            run_id: runId,
                            delta: 1,
                          });
                        })
                      }
                    >
                      +
                    </button>
                  </div>
                  {
                    <div className="song-next">
                      <span className="eyebrow">
                        {tailing
                          ? "AFTER TAIL"
                          : autoFinished
                            ? "NEXT"
                            : viewingRun
                              ? "UP NEXT"
                              : "FIRST CUE"}
                      </span>
                      <strong>
                        {tailing
                          ? "Save recording"
                          : autoFinished
                            ? "Ready to start again"
                            : viewingRun
                              ? position?.upcoming ||
                                (status?.songs?.stop_at_end
                                  ? status.state === "recording"
                                    ? "Capture final notes"
                                    : "Stop playback"
                                  : "Click continues")
                              : first?.spoken_label ||
                                first?.name ||
                                "No spoken arrangement"}
                      </strong>
                      <small>
                        {tailing
                          ? "Live inputs keep recording while the click is silent."
                          : autoFinished
                            ? "Choose Play song or Record song from beginning."
                            : referenceMode
                              ? options.count_in === "off"
                                ? "Count-in off"
                                : "During the final count-in bar"
                              : viewingRun
                                ? "Announced on beat one of the preceding bar"
                                : options.count_in === "off"
                                  ? "Count-in off: starts without an advance cue"
                                  : "During the final count-in bar"}
                      </small>
                    </div>
                  }
                  {!running && !referenceMode && (
                    <p className="song-recording-help">
                      {recording
                        ? `New take in ${recording.session} · ${recording.channels.length} tracks, including click + cues on 17/18. Recording starts before the count-in.`
                        : "Choose a recording session and inputs to record the count-in and the whole song."}{" "}
                      <NavLink to="/record">Recording setup</NavLink>
                    </p>
                  )}
                </section>
                <section className="song-sections" ref={workspaceControls.sections} hidden={captureOpen}
                  onFocusCapture={(e) => {
                    if ((e.target as HTMLElement).closest(".song-section-card"))
                      workspaceControls.pauseFollowing();
                  }}>
                  {awaitingArrangement && (
                    <button
                      disabled={blocked}
                      onClick={() =>
                        void perform(
                          "Loading playing arrangement",
                          async () => {
                            const current = await send<SongSession | null>({
                              action: "session",
                            });
                            if (current?.run_id === runId) setSession(current);
                          },
                        )
                      }
                    >
                      Load playing arrangement
                    </button>
                  )}
                  <div hidden={awaitingArrangement}>
                    <SectionEditor
                      key={draft.id}
                      song={activeSong ?? draft}
                      onChange={edit}
                      activeSectionId={
                        viewingRun ? position?.section_id : undefined
                      }
                      bypassSectionBpm={bypassSectionBpm}
                      readOnly={viewingRun}
                      sectionPlayback={sectionNavigation ? { jumpTo, canJumpTo } : undefined}
                      editingLocked={editingLocked}
                      alignmentButtonRef={alignmentButton}
                      onEditAlignment={openAlignment}
                      timingWarnings={timingWarnings}
                      onTimingReview={openSectionTiming}
                    />
                  </div>
                  <p className="hint song-tail">
                    {referenceMode
                      ? "Playback ends with the reference recording."
                      : (viewingRun
                            ? status?.songs?.stop_at_end
                            : options.stop_at_end) && !!entries.length
                        ? "Click stops at the song end. Recording saves after its tail."
                        : "Click continues until you stop it."}
                  </p>
                </section>
              </div>
              {captureOpen && (
                <section className="song-capture">
                  <span className="eyebrow">REHEARSAL CAPTURE</span>
                  <div className="section-heading">
                    <h3>Play through. Mark each change.</h3>
                    <button type="button" onClick={() => setCaptureOpen(false)}>Back to sections</button>
                  </div>
                  <p>
                    The first section starts at song bar 1. Marks snap to the
                    nearest audible bar start; ties go forward. Capture uses{" "}
                    {displayBpm(draft.bpm)} BPM and {draft.meter || "?"} throughout.
                  </p>
                  {captureRunning ? (
                    <>
                      <div className="song-capture-position">
                        {position?.phase === "count-in"
                          ? `Count-in ${position.count_in_bar}/${position.count_in_bars}`
                          : `Bar ${position?.song_bar || "—"} · Beat ${position?.beat || "—"}`}
                      </div>
                      <button
                        className="primary mark-section"
                        disabled={
                          blocked ||
                          position?.phase !== "song" ||
                          !captureKey.current
                        }
                        onClick={() =>
                          void perform("Marking section", () => capture("mark"))
                        }
                      >
                        Mark section
                      </button>
                      <p>Boundaries: {boundaries.join(" · ")}</p>
                      <div className="actions">
                        <button
                          disabled={
                            blocked ||
                            boundaries.length < 2 ||
                            !captureKey.current
                          }
                          onClick={() =>
                            void perform("Undoing boundary", () =>
                              capture("undo-mark"),
                            )
                          }
                        >
                          Undo last mark
                        </button>
                        <button
                          disabled={blocked || !captureKey.current}
                          onClick={() =>
                            void perform("Finishing capture", () =>
                              capture("finish"),
                            )
                          }
                        >
                          Finish
                        </button>
                        <button
                          disabled={blocked}
                          onClick={() =>
                            void perform("Cancelling capture", async () => {
                              await stop();
                              setCaptureReview(null);
                            })
                          }
                        >
                          Cancel capture
                        </button>
                      </div>
                    </>
                  ) : captureReview &&
                    captureSong &&
                    captureSong.id === draft.id ? (
                    <>
                      <p className="notice">
                        Reviewing {captureSong.title}. The saved arrangement has
                        not changed.
                      </p>
                      <SectionEditor
                        song={{ ...captureSong, arrangement: captureReview }}
                        onChange={(value) =>
                          setCaptureReview(value.arrangement)
                        }
                      />
                      <div className="actions">
                        <button
                          className="primary"
                          disabled={blocked}
                          onClick={() => {
                            if (
                              !openDraft({
                                ...captureSong,
                                arrangement: captureReview,
                              })
                            )
                              return;
                            setCaptureReview(null);
                            notify(
                              "Captured structure is now your draft. Save song to replace the saved arrangement.",
                            );
                          }}
                        >
                          Use reviewed capture as draft
                        </button>
                        <button onClick={() => setCaptureReview(null)}>
                          Cancel · keep arrangement
                        </button>
                      </div>
                    </>
                  ) : (
                    <button
                      className="primary"
                      disabled={!canStart}
                      onClick={() =>
                        void perform("Starting rehearsal capture", () =>
                          play(true),
                        )
                      }
                    >
                      Start rehearsal capture
                    </button>
                  )}
                </section>
              )}
              <details className="song-help">
                <summary>Song playback help</summary>
                <p>
                  Stop at song end uses the end of the final arranged bar. Click
                  and cues stop there; an active recording continues for the
                  selected 0–30 second tail, then saves automatically. The
                  default tail is 5 seconds. Without recording, playback stops
                  immediately at the end. This runs on the Pi even if the
                  browser disconnects. Stop &amp; save can still finish earlier.
                  These playback options stay in this browser and are fixed for
                  each run. Songs without an arrangement and rehearsal capture
                  use manual Stop.
                </p>
                <p>
                  Record song from beginning creates a new take using the
                  session and inputs selected in Recording setup. Tracks 17/18
                  contain the click and cues. Capture is ready before the first
                  count-in beat; the take may have a short lead-in. Stop &amp;
                  save ends both. With count-in off, song bar 1 is recorded from
                  its first beat.
                </p>
                <p>
                  Lyrics highlights the current timed line and scrolls within
                  the lyric sheet. Scroll or touch the sheet to read freely,
                  then choose Resume auto-scroll to follow again. Pickups can
                  highlight before their section begins. Lines without timing
                  stay visible; their timing is not guessed.
                </p>
                <p>
                  Spoken cues use the installed Piper voice and are prepared
                  before Play. The first preparation can take a few seconds;
                  later starts reuse the saved clips. Short spoken labels sound
                  clearer. Voice volume and the voice switch stay on this
                  browser.
                </p>
                <p>
                  With Click enabled, Play uses the Aux USB 17/18 return.
                  In Room Control, choose Main LR for the speakers or your Aux
                  1–6 mix for in-ears, then adjust Click track. Members can also
                  adjust the Aux 17/18 send in their personal mixer. Levels are
                  kept across Stop and Play; Main LR can stay muted for in-ears.
                </p>
                <p>
                  Section names are announced on beat one of the preceding bar.
                  The opening name plays in the final count-in bar; earlier bars
                  contain clicks only. No beat numbers are spoken. Custom cues
                  replace speech in their bar. With count-in off, song bar 1
                  starts immediately without an opening announcement.
                  Long labels that cannot fit their bar are flagged before Play.
                </p>
                <p>
                  Tempo nudges take effect at a future bar boundary and reset on
                  restart. With Stop at song end off, the click continues at the
                  final tempo and meter until Stop.
                </p>
                <p>
                  Capture is controlled by the browser that started it. Finish
                  creates a draft for review; cancelling leaves the saved
                  arrangement intact. Imported source timestamps are not
                  automatically realigned when you edit sections.
                </p>
                <p>
                  Every browser follows the same Pi audio stream. Display
                  updates travel over the network; the clicks and speech are
                  scheduled together by audio frames. Voice preferences belong
                  to the browser that starts playback.
                </p>
              </details>
              <footer className="song-footer">
                <span>
                  {referenceMode ? 'Selected audio tracks' : 'Click + cues'} → Aux return · USB 17/18
                </span>
                <span>
                  Pi audio clock ·{" "}
                  {running
                    ? referenceMode ? "levels adjust live" : "stop before changing voice settings"
                    : "voice settings stay on this browser"}
                </span>
              </footer>
            </>
          </section>
        )}
      </div>
      <input
        ref={upload}
        type="file"
        accept=".json,application/json"
        hidden
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = "";
          if (!file) return;
          void perform("Reading song import", async () => {
            if (file.size > 512 * 1024)
              throw new Error("Use a JSON song library under 512 KB.");
            const document = JSON.parse(await file.text());
            setImported(await send({ action: "import", document }));
          });
        }}
      />
      {research && (
        <ResearchSong
          entry={research}
          onClose={() => setResearch(null)}
          onResult={(song) => {
            if (!openDraft(song)) return;
            setResearch(null);
            notify(
              "Research is a draft. Review sources, unknowns and every section before saving or playback.",
            );
          }}
        />
      )}
      {conflict && draft && (
        <Modal
          title="Review conflicting song changes"
          onClose={() => setConflict(null)}
        >
          <p>
            Your draft is intact. Review the differences before choosing which
            version to keep.
          </p>
          {!latestConflictSong ? (
            <p>This song was removed from the saved library.</p>
          ) : differences.length ? (
            <div className="table-scroll">
              <table aria-label="Song version differences">
                <thead>
                  <tr>
                    <th scope="col">Field or section</th>
                    <th scope="col">Latest saved</th>
                    <th scope="col">Your draft</th>
                  </tr>
                </thead>
                <tbody>
                  {differences.map(({ field, saved, draft }, index) => (
                    <tr key={index}>
                      <th scope="row">{field}</th>
                      <td>{saved}</td>
                      <td>{draft}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p>
              No song differences were found. Other library changes will be
              kept.
            </p>
          )}
          <div className="actions">
            <button
              disabled={blocked}
              onClick={() => {
                setLibrary(conflict);
                const saved =
                  conflict.songs.find((s) => s.id === draft.id) || null;
                setDraft(saved);
                draftBase.current = saved;
                if (!saved) backToSongs(true);
                setDirty(false);
                setConflict(null);
              }}
            >
              {latestConflictSong
                ? "Use latest saved version"
                : "Discard draft"}
            </button>
            <button
              disabled={blocked}
              className="primary"
              onClick={() =>
                void perform("Saving reviewed conflict", () => save(conflict))
              }
            >
              Save my reviewed version
            </button>
          </div>
        </Modal>
      )}
      {imported && (
        <Modal title="Review song import" onClose={() => setImported(null)}>
          <p>
            Import merges by stable song ID. Matching songs are replaced only
            when you accept below. Unknown and invalid musical values remain
            saved for correction.
          </p>
          {imported.songs.map((song) => (
            <details key={song.id}>
              <summary>
                {song.title} ·{" "}
                {library?.songs.some((s) => s.id === song.id)
                  ? "Replaces matching song"
                  : "New song"}
              </summary>
              <div className="song-conflict">
                <pre>
                  {JSON.stringify(
                    summary(library?.songs.find((s) => s.id === song.id)),
                    null,
                    2,
                  )}
                </pre>
                <pre>{JSON.stringify(summary(song), null, 2)}</pre>
              </div>
              {imported.issues[song.id]?.map((issue, i) => (
                <p key={i} className="notice">
                  {issue}
                </p>
              ))}
            </details>
          ))}
          <div className="actions">
            <button
              disabled={blocked || !library}
              className="primary"
              onClick={() =>
                void perform("Importing reviewed songs", async () => {
                  const current = await fullLibrary();
                  const incoming = new Set(imported.songs.map((s) => s.id));
                  if (!canReplaceDraft()) return;
                  const value = await send<SongLibrary>({
                    action: "save",
                    revision: current.revision,
                    songs: [
                      ...(current.songs.filter((s) => !incoming.has(s.id)) ||
                        []),
                      ...imported.songs,
                    ],
                  });
                  if (!value.revision || imported.songs.some(song => !value.songs.some(s => s.id === song.id)))
                    throw new Error("Import was not confirmed. Your draft is kept.");
                  setLibrary(value);
                  setDraft(
                    (previous) =>
                      value.songs.find((s) => s.id === previous?.id) || null,
                  );
                  setDirty(false);
                  setImported(null);
                  setPrepared(null);
                  backToSongs(true);
                  notify(
                    `Imported ${imported.songs.length} ${imported.songs.length === 1 ? "song" : "songs"}.`,
                  );
                })
              }
            >
              Accept reviewed import
            </button>
            <button onClick={() => setImported(null)}>Cancel</button>
          </div>
        </Modal>
      )}
      {alignmentOpen && (
        <Modal
          title="Edit alignment"
          className="song-alignment-dialog"
          onClose={() => {
            if (!markerDirty || window.confirm("Discard the unsaved alignment changes?")) closeAlignment();
          }}
          restoreFocusFallback={() => !captureOpen ? alignmentButton.current : detailsButton.current}
        >
          {transportRecoveryNotice}
          {saveRecoveryNotice}
          <section className="song-alignment-panel" aria-label="Reference controls">
            {draft && (
              <AlignmentWorkspace key={draft.id} song={referenceSong ?? draft} live={reference.info}
                gridTools={<>
                  <div className="song-alignment-transport" role="group" aria-label="Reference playback controls">
                    <PlaybackButtons {...transport} stop={reference.position ? transport.stop : undefined} stopLabel="Stop"
                      playLabel={reference.position ? transport.playLabel : "Play reference"}
                      playPause={reference.position ? referenceToggle : canPlayReference && !markerDirty
                        ? () => void perform("Preparing reference playback", playReference) : undefined} />
                    {reference.position && <span>{reference.position.seconds.toFixed(1)} s</span>}
                    {busy && <span role="status">{busy}…</span>}
                    {stemButtons}
                  </div>
                  <p role="status">
                    {geometryDraft ? "Showing saved alignment. Save your structural edits to update the reference grid."
                      : editedGrid?.state === "pending" ? "Some sections need their reference beats recovered."
                      : editedGrid?.state === "provisional" ? "Affected beats are provisional. Check them against the recording."
                      : editedGrid?.state === "reused" ? "Saved beats reused. Check the edited section boundaries against the recording."
                      : reference.info?.timing === "unverified" ? "Alignment is unverified. Check it by ear."
                      : reference.info?.timing === "missing" ? "Prepare an estimated grid to align the recording."
                      : reference.info?.message || "Checking reference audio…"}
                  </p>
                  {position && reference.info?.review?.sections?.some((s) => s.section_id === position.section_id) && (
                    <p role="note">{reference.info.review.sections.find((s) => s.section_id === position.section_id)?.note}</p>
                  )}
                </>}
                savedSong={!!library?.songs.some(s=>s.id===draft.id)} activeRun={runId} libraryRevision={library?.revision} idle={status?.state === "idle"}
                editable={!blocked && !pendingSongEdits && !sectionTimelineDirty && !toolsTimelineDirty &&
                  !reference.info?.alignment_dirty && !referenceBusy}
                onDirty={setMarkerDirty} options={options} feed={songClock} onApply={applyTimingLibrary}
                position={reference.position}
                zoom={alignmentZoom}
                onZoomChange={setAlignmentZoom}
                disabled={blocked || referenceBusy || geometryDraft}
                onAlign={(value) => perform("Adjusting alignment", () => reference.send("align", value))}
                onSave={() => void perform("Saving alignment", () => reference.send("save-alignment"))}
                onRevert={() => void perform("Restoring saved alignment", () => reference.send("revert-alignment"))}
                recovery={library && reference.info?.asset === "retained" ? {
                  sectionId: alignmentSection?.sectionId,
                  open: alignmentSection?.recover,
                  revision: library.revision,
                  disabled: blocked || pendingSongEdits || pendingReferenceEdits || status?.state !== "idle" || !!busy || referenceBusy,
                  onApplied: (value, sectionId) => {
                    applyTimingLibrary(value);
                    const kind = alignmentSection?.kind ?? "chords";
                    closeAlignment();
                    setSectionReview({ songId: draft.id, sectionId, kind });
                    notify("Reference timing recovered. Check the edited sections against the recording.");
                  },
                } : undefined}
              />
            )}
          </section>
        </Modal>
      )}
      {historySong && view === "detail" && draft?.id === historySong && (
        <SongVersionHistory songId={historySong} canRestore={!pendingSongEdits && !pendingReferenceEdits && !running && !editingLocked}
          onMajor={() => { setHistorySong(undefined); setMajorSong(draft.id); }}
          onClose={() => setHistorySong(undefined)} onRestore={(value) => {
            applyTimingLibrary(value);
            setHistorySong(undefined);
            notify("Song version restored. The previous state is in Version history.");
          }} />
      )}
      {draft && (closeGuard.state === "blocked" || (view === "detail" && draft.id === majorSong)) && (
        <MajorRevisionDialog key={`${draft.id}:${closeGuard.state}`} song={draft} leaving={closeGuard.state === "blocked"} busy={!!busy}
          disabled={blocked} canReview={status?.state === "idle" && !pendingReferenceEdits}
          restoreFocusOnClose={() => !leavingAfterChoice.current}
          onSave={rows => void saveMajor(rows)}
          onSkip={() => { if (closeGuard.state === "blocked") void closeWithoutMajor(closeGuard.proceed); }}
          onClose={() => {
            if (operationPending.current) return;
            setCloseError(""); setMajorSong(undefined);
            if (closeGuard.state === "blocked") closeGuard.reset();
          }} />
      )}
    </div>
  );
}

function SongAudioIcon({ id, status }: { id: string; status?: SongAudioAvailability }) {
  const label = status ? {
    missing: "No reference audio",
    reference: "Reference audio available. No stems",
    stems: "Reference audio and stems available",
  }[status] : "Reference audio status unavailable";
  return (
    <span className="song-audio-icon" data-audio={status} title={label}>
      <Music2 size={17} aria-hidden="true" />
      <span id={id} hidden>{label}</span>
    </span>
  );
}

function SongListStatus({
  bookStatus = "neutral",
  onOpenSections,
  playing,
  unsaved,
  needsReview,
}: {
  bookStatus?: ReturnType<typeof songBookStatus>;
  onOpenSections: (review: boolean) => void;
  playing: boolean;
  unsaved: boolean;
  needsReview: boolean;
}) {
  const bookText = {
    neutral: "No sections",
    warning: "Sections have timing warnings",
    unplaced: "Song has unplaced lyrics",
    clear: "No section timing warnings",
  }[bookStatus];
  return (
    <span className="song-list-status">
      {playing && <span className="badge song-playing-badge">Playing</span>}
      {unsaved && <span className="badge">Unsaved changes</span>}
      {needsReview && <span className="badge song-review-badge" title="Saved song has structure issues">Needs review</span>}
      {!playing && !unsaved && !needsReview && (
        <span className="badge">Saved</span>
      )}
      <button type="button" className={`song-indicator ${bookStatus === "unplaced" ? "warning" : bookStatus}`} aria-label={`Open sections: ${bookText}`}
        onClick={event => { event.stopPropagation(); onOpenSections(bookStatus === "unplaced" || bookStatus === "warning"); }}>
        <BookOpen size={17} aria-hidden="true" />
        {bookStatus === "unplaced" && <CircleAlert className="song-book-alert" size={12} aria-hidden="true" />}
        <span className="song-indicator-tip" aria-hidden="true">{bookText}</span>
      </button>
    </span>
  );
}

const SectionEditor = memo(function SectionEditor({
  song,
  onChange,
  activeSectionId,
  bypassSectionBpm = false,
  readOnly = false,
  editingLocked = false,
  sectionPlayback,
  alignmentButtonRef,
  onEditAlignment,
  timingWarnings,
  onTimingReview,
}: {
  song: Song;
  onChange: (song: Song) => void;
  activeSectionId?: string;
  bypassSectionBpm?: boolean;
  readOnly?: boolean;
  editingLocked?: boolean;
  sectionPlayback?: { jumpTo: (sectionId: string) => void; canJumpTo: (sectionId: string) => boolean };
  alignmentButtonRef?: Ref<HTMLButtonElement>;
  onEditAlignment?: (songId: string) => void;
  timingWarnings?: ReadonlyMap<string, TimingWarnings>;
  onTimingReview?: (sectionId: string, kind: TimingKind) => void;
}) {
  const arrangement = song.arrangement;
  const [expanded, setExpanded] = useState(() => new Map<string, boolean>());
  const [firstSection, setFirstSection] = useState<string>();
  const fieldId = useId();
  const hasSections = !!arrangement?.sections.length;
  useLayoutEffect(() => {
    if (!firstSection) return;
    document.getElementById(sectionFieldId(firstSection, "name"))?.focus();
    setFirstSection(undefined);
  }, [firstSection]);
  const change = (next: Arrangement | null) =>
    onChange({ ...song, arrangement: next });
  const update = (section: SongSection) => {
    if (arrangement)
      change({
        ...arrangement,
        sections: arrangement.sections.map((s) =>
          s.id === section.id ? section : s,
        ),
      });
  };
  function move(index: number, direction: number) {
    if (!arrangement) return;
    const sections = [...arrangement.sections];
    [sections[index], sections[index + direction]] = [
      sections[index + direction],
      sections[index],
    ];
    change({ ...arrangement, sections });
  }
  return (
    <div className="song-structure">
      <div className="song-structure-heading">
        <div>
          <h3>Sections</h3>
          <p>
            {readOnly
              ? "Stop to edit sections."
              : "Tempo and meter overrides apply to one section."}
          </p>
        </div>
        <div className="song-structure-actions">
          {onEditAlignment && (
            <button ref={alignmentButtonRef} aria-haspopup="dialog" onClick={() => onEditAlignment(song.id)}>
              Edit alignment
            </button>
          )}
          <button
            disabled={readOnly || editingLocked}
            onClick={() => {
              const section = newSection();
              change({
                sections: [...(arrangement?.sections || []), section],
                cues: arrangement?.cues || [],
              });
              if (!hasSections) setFirstSection(section.id);
            }}
          >
            <Plus size={16} /> {hasSections ? "Add section" : "Add first section"}
          </button>
        </div>
      </div>
      {arrangement ? (
        <>
          <datalist id="song-section-names">
            {["Intro", "Verse", "Chorus", "Bridge", "Solo", "Outro"].map(
              (name) => (
                <option key={name}>{name}</option>
              ),
            )}
          </datalist>
          {ranges(song).map(({ section, start, end }, index) => {
            const open =
              expanded.get(section.id) ?? arrangement.sections.length === 1;
            const missingName = !section.name.trim();
            const badBars = invalidWholeBars(section.bars);
            const badTempo =
              section.bpm != null && invalidSongTempo(section.bpm);
            const prefix = `${fieldId}-${index}`;
            const warnings = timingWarnings?.get(section.id);
            const mayJump = !!sectionPlayback?.canJumpTo(section.id) && section.id !== activeSectionId;
            return (
              <div className="song-section-card" key={section.id}>
                <details className="song-section-editor" open={open}>
                  <summary
                    id={onTimingReview ? sectionFieldId(section.id, "summary") : undefined}
                    role="button"
                    aria-label={`Section ${index + 1}, ${section.name || "Unnamed section"}, ${start != null && end != null ? `bars ${start} to ${end}` : "bar range unknown"}`}
                    aria-expanded={sectionPlayback ? undefined : open}
                    aria-disabled={sectionPlayback && !mayJump ? true : undefined}
                    onClick={(event) => {
                      event.preventDefault();
                      if (sectionPlayback) {
                        if (mayJump) sectionPlayback.jumpTo(section.id);
                        return;
                      }
                      setExpanded((previous) =>
                        new Map(previous).set(section.id, !open),
                      );
                    }}
                    aria-current={
                      section.id === activeSectionId ? "step" : undefined
                    }
                  >
                    <span className="song-section-index">
                      {String(index + 1).padStart(2, "0")}
                    </span>
                    <strong>{section.name || "Unnamed section"}</strong>
                    <small>
                      {section.bars ?? "?"} bars ·{" "}
                      {displayBpm(bypassSectionBpm ? song.bpm : section.bpm ?? song.bpm)}{" "}
                      BPM · {section.meter || song.meter || "?"}
                    </small>
                    <b>
                      {start ?? "?"}–{end ?? "?"}
                    </b>
                  </summary>
                  <fieldset
                    className="song-section-content"
                    disabled={readOnly || editingLocked}
                  >
                    <div className="song-section-fields">
                      <label>
                        Name
                        <input
                          id={sectionFieldId(section.id, "name")}
                          aria-label="Name"
                          aria-invalid={missingName || undefined}
                          aria-describedby={
                            missingName ? `${prefix}-name` : undefined
                          }
                          list="song-section-names"
                          maxLength={120}
                          value={section.name}
                          onChange={(e) =>
                            update({ ...section, name: e.target.value })
                          }
                        />
                        {missingName && (
                          <small id={`${prefix}-name`} className="error-text">
                            Enter a section name before playing.
                          </small>
                        )}
                      </label>
                      <label>
                        Whole bars
                        <input
                          id={sectionFieldId(section.id, "bars")}
                          aria-label="Whole bars"
                          aria-invalid={badBars || undefined}
                          aria-describedby={
                            badBars ? `${prefix}-bars` : undefined
                          }
                          type="number"
                          min={1}
                          max={10000}
                          step={1}
                          value={section.bars ?? ""}
                          placeholder="Unknown"
                          onChange={(e) =>
                            update({ ...section, bars: number(e.target.value) })
                          }
                        />
                        {badBars && (
                          <small id={`${prefix}-bars`} className="error-text">
                            Use a whole number from 1 to 10,000 before playing.
                          </small>
                        )}
                      </label>
                      <label>
                        BPM override
                        <input
                          aria-label="BPM override"
                          aria-invalid={badTempo || undefined}
                          aria-describedby={
                            badTempo ? `${prefix}-bpm` : undefined
                          }
                          type="number"
                          min={30}
                          max={300}
                          step="any"
                          value={section.bpm ?? ""}
                          placeholder={String(song.bpm ?? "Base")}
                          onChange={(e) =>
                            update({ ...section, bpm: number(e.target.value) })
                          }
                        />
                        {badTempo && (
                          <small id={`${prefix}-bpm`} className="error-text">
                            Use 30–300 BPM or leave blank for the song tempo.
                          </small>
                        )}
                      </label>
                      <label>
                        Meter override
                        <select
                          value={section.meter || ""}
                          onChange={(e) =>
                            update({
                              ...section,
                              meter: e.target.value || null,
                            })
                          }
                        >
                          <option value="">Song default</option>
                          {meters.map((m) => (
                            <option key={m}>{m}</option>
                          ))}
                        </select>
                      </label>
                      <label>
                        Short spoken label
                        <input
                          maxLength={120}
                          placeholder={section.name}
                          value={section.spoken_label || ""}
                          onChange={(e) =>
                            update({ ...section, spoken_label: e.target.value })
                          }
                        />
                      </label>
                    </div>
                    <div className="actions song-section-actions">
                      <button
                        aria-label={`Move ${section.name} up`}
                        disabled={index === 0}
                        onClick={() => move(index, -1)}
                      >
                        <ArrowUp size={15} /> Up
                      </button>
                      <button
                        aria-label={`Move ${section.name} down`}
                        disabled={index === arrangement.sections.length - 1}
                        onClick={() => move(index, 1)}
                      >
                        <ArrowDown size={15} /> Down
                      </button>
                      <button
                        onClick={() => {
                          const duplicate = {
                            ...structuredClone(section),
                            id: id(),
                          };
                          const sections = [...arrangement.sections];
                          sections.splice(index + 1, 0, duplicate);
                          change({
                            sections,
                            cues: [
                              ...arrangement.cues,
                              ...arrangement.cues
                                .filter((c) => c.section_id === section.id)
                                .map((c) => ({
                                  ...c,
                                  id: id(),
                                  section_id: duplicate.id,
                                })),
                            ],
                          });
                        }}
                      >
                        <Copy size={15} /> Duplicate
                      </button>
                      <button
                        onClick={() =>
                          change({
                            sections: arrangement.sections.filter(
                              (s) => s.id !== section.id,
                            ),
                            cues: arrangement.cues.filter(
                              (c) => c.section_id !== section.id,
                            ),
                          })
                        }
                      >
                        <Trash2 size={15} /> Delete section + cues
                      </button>
                    </div>
                    <div className="song-section-cues">
                      <strong>Custom spoken cues</strong>
                      {arrangement.cues
                        .filter((c) => c.section_id === section.id)
                        .map((cue, cueIndex) => {
                          const invalidBar =
                            invalidWholeBars(cue.bar) ||
                            !section.bars ||
                            cue.bar! > section.bars;
                          const cueId = `${prefix}-cue-${cueIndex}`;
                          return (
                            <div key={cue.id}>
                              <label>
                                Section bar
                                <input
                                  aria-label="Section bar"
                                  aria-invalid={invalidBar || undefined}
                                  aria-describedby={
                                    invalidBar ? `${cueId}-bar` : undefined
                                  }
                                  type="number"
                                  min={1}
                                  max={section.bars || undefined}
                                  value={cue.bar ?? ""}
                                  onChange={(e) =>
                                    change({
                                      ...arrangement,
                                      cues: arrangement.cues.map((c) =>
                                        c.id === cue.id
                                          ? {
                                              ...c,
                                              bar: number(e.target.value),
                                            }
                                          : c,
                                      ),
                                    })
                                  }
                                />
                                {invalidBar && (
                                  <small
                                    id={`${cueId}-bar`}
                                    className="error-text"
                                  >
                                    Use a whole bar in this section.
                                  </small>
                                )}
                              </label>
                              <label>
                                Spoken phrase
                                <input
                                  aria-label="Spoken phrase"
                                  aria-invalid={!cue.text.trim() || undefined}
                                  aria-describedby={
                                    !cue.text.trim()
                                      ? `${cueId}-phrase`
                                      : undefined
                                  }
                                  maxLength={120}
                                  value={cue.text}
                                  onChange={(e) =>
                                    change({
                                      ...arrangement,
                                      cues: arrangement.cues.map((c) =>
                                        c.id === cue.id
                                          ? { ...c, text: e.target.value }
                                          : c,
                                      ),
                                    })
                                  }
                                />
                                {!cue.text.trim() && (
                                  <small
                                    id={`${cueId}-phrase`}
                                    className="error-text"
                                  >
                                    Enter a spoken phrase.
                                  </small>
                                )}
                              </label>
                              <button
                                aria-label={`Delete cue ${cue.text}`}
                                onClick={() =>
                                  change({
                                    ...arrangement,
                                    cues: arrangement.cues.filter(
                                      (c) => c.id !== cue.id,
                                    ),
                                  })
                                }
                              >
                                <Trash2 size={15} />
                              </button>
                            </div>
                          );
                        })}
                      <button
                        onClick={() =>
                          change({
                            ...arrangement,
                            cues: [
                              ...arrangement.cues,
                              {
                                id: id(),
                                section_id: section.id,
                                bar: 1,
                                text: "Last four",
                              },
                            ],
                          })
                        }
                      >
                        + Add cue
                      </button>
                      <small>
                        A custom cue replaces the automatic announcement in the
                        same bar.
                      </small>
                    </div>
                    <label className="song-lyric-input">
                      Lyrics for this section
                      <textarea
                        value={(section.lyrics || [])
                          .map((line) => line.text)
                          .join("\n")}
                        rows={4}
                        placeholder="Instrumental sections can stay empty. Paste lyrics you may use."
                        onChange={(e) =>
                          update({
                            ...section,
                            lyrics: e.target.value
                              ? e.target.value.split("\n").map((text) => ({
                                  text,
                                  start_seconds: null,
                                  end_seconds: null,
                                  start_bar: null,
                                  start_beat: null,
                                }))
                              : [],
                          })
                        }
                      />
                      <small>
                        Editing lyric text clears line timings. Imported
                        timestamps refer to the original recording; arranging
                        sections does not retime them.
                      </small>
                    </label>
                  </fieldset>
                </details>
                {onTimingReview && !readOnly && (
                  <div className="song-timing-actions">
                    {(["lyrics", "chords"] as const).map(kind => {
                      const needsReview = !!warnings?.[kind].length;
                      const unplaced = kind === "lyrics" ? warnings?.unplacedLyrics : 0;
                      const placement = unplaced ? ` · ${unplaced} unplaced lyric ${unplaced === 1 ? "line" : "lines"}` : "";
                      const label = `${needsReview ? 'Review' : 'Edit'} ${kind === "lyrics" ? "lyric" : "chord"} timing for section ${index + 1}, ${section.name || "Unnamed section"}${placement}`;
                      return (
                        <button key={kind} type="button" aria-label={label} title={label}
                          disabled={readOnly || editingLocked} className={needsReview ? 'needs-review' : ''}
                          onClick={() => onTimingReview(section.id, kind)}>
                          {kind === "lyrics" ? <BookOpen size={17} aria-hidden="true" /> : <Music2 size={17} aria-hidden="true" />}
                          <span className="song-timing-label">{kind === 'lyrics' ? 'Lyrics' : 'Chords'} timeline</span>
                          {needsReview && <CircleAlert size={11} aria-hidden="true" />}
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
          <button
            className="song-plain-button"
            disabled={readOnly || editingLocked}
            onClick={() => change(null)}
          >
            Remove structure · use ordinary metronome
          </button>
        </>
      ) : (
        <p className="hint">
          This song uses an ordinary click. Add a section to build its
          arrangement.
        </p>
      )}
    </div>
  );
});

function SourceNotes({ song }: { song: Song }) {
  return (
    <details className="song-sources">
      <summary>Sources and verification notes</summary>
      {song.verification_notes?.length ? (
        <ul>
          {song.verification_notes.map((note, i) => (
            <li key={i}>{note}</li>
          ))}
        </ul>
      ) : (
        <p>
          No verification notes supplied. Check the specific recording before
          relying on its map.
        </p>
      )}
      <ul>
        {song.sources?.map((source, i) => (
          <li key={i}>
            {safeSource(source.url) ? (
              <a href={source.url} target="_blank" rel="noopener noreferrer">
                {source.description || source.url}
              </a>
            ) : (
              source.description
            )}
          </li>
        ))}
      </ul>
      {song.source_map != null && (
        <button
          onClick={() => download(song.source_map, "original-song-map.json")}
        >
          Download original research JSON
        </button>
      )}
    </details>
  );
}


