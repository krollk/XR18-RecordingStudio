import { useToast, useToastNotice } from "./Feedback";
import { LogOut, Wifi, WifiOff } from "lucide-react";
import { ShowtimeSongPicker, type SongSelection } from "./ShowtimeSongPicker";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Showtime } from "./Showtime";
import { ShowtimeArrangement } from "./ShowtimeChart";
import { clearNativeBeat, type NativeBeatBridge, type StageBeatSchedule } from "./ShowtimeBeatCue";
import { lyricTimeline } from "./lyric-timeline";
import { referenceBeatSchedule } from "./showtime-beats";
import { Practice } from "./Practice";
import { StageControls } from "./StageControls";
import { restoreStemMix } from "./stem-mix";
import { SongClockFeed } from "./song-clock";
import {
  anchorAt, downloadPack, localPacks, removePack, request, studioRequest, watch,
  ShowtimeHttpError, type Binding, type LiveChart, type LiveState, type Manifest, type Pack, type ShowtimeMode, type SongListing,
} from "./showtime-client";
import type { ReferenceInfo } from "./useReferencePlayback";
import "./songs.css";
import "./shared-showtime.css";
import { AppearanceSelect } from "./Appearance";

const PAIRING = "xr-showtime-pairing";
const RENEW_STREAM_MS = 3000;
const STATE_EXPIRES_MS = 4500;
type ConnectionStatus = "connecting" | "connected" | "failed";
type NativeStage = NativeBeatBridge & { ready?: () => void; exit?: () => void; connection?: (status: ConnectionStatus) => void };
function nativeStage() {
  return (window as Window & { XRPersonalMix?: NativeStage }).XRPersonalMix;
}
function readBinding(): Binding | null {
  try { return JSON.parse(localStorage.getItem(PAIRING) || "null"); }
  catch { return null; }
}
async function warmOffline() {
  if (!("serviceWorker" in navigator)) return false;
  await navigator.serviceWorker.register("/practice-worker.js", { scope: "/showtime" });
  const registration = await navigator.serviceWorker.ready;
  return new Promise<boolean>(resolve => {
    const channel = new MessageChannel();
    const timeout = window.setTimeout(() => resolve(false), 10000);
    channel.port1.onmessage = event => {
      window.clearTimeout(timeout);
      channel.port1.close();
      resolve(event.data === true);
    };
    registration.active?.postMessage("cache-showtime", [channel.port2]);
  });
}

function useLive(binding: Binding | null, open: boolean) {
  const [state, setState] = useState<LiveState | null>(null);
  const [loadedChart, setChart] = useState<{ instance: string; id: string; chart: LiveChart } | null>(null);
  const [connectionStatus, setConnectionStatus] = useState<ConnectionStatus>("connecting");
  const [reconnecting, setReconnecting] = useState(true);
  const [issue, setIssue] = useState("");
  const [expired, setExpired] = useState(false);
  const [timingUncertain, setTimingUncertain] = useState(true);
  const feed = useMemo(() => new SongClockFeed(), []);
  const latest = useRef<LiveState | null>(null);
  const received = useRef(0);
  const offsets = useRef<{ offset: number; rtt: number; measured: number }[]>([]);
  const clock = useRef<{ offset: number; rtt: number; measured: number } | null>(null);
  const receivedRun = useRef<string | null>(null);
  const lastEpoch = useRef<number | undefined>(undefined);
  const beatGeneration = useRef(0);
  const target = state && chartTarget(state);
  const chart = target && loadedChart?.instance === state.instance && loadedChart?.id === target.id
    ? loadedChart.chart : null;
  function hasRecentState() {
    return latest.current !== null && performance.now() - received.current < STATE_EXPIRES_MS;
  }

  useEffect(() => {
    if (!open || !binding) return;
    const lifetime = new AbortController();
    let connection: AbortController | undefined;
    let retry = 0;
    let chartFetch: AbortController | undefined;
    let requestedChart = "";
    let syncing = false;
    let streamHealthy = false;
    let connectingSince = performance.now();
    const resume = Symbol("resume");
    setIssue("");
    setExpired(false);
    setConnectionStatus("connecting");
    setState(null);
    setChart(null);
    setReconnecting(true);
    latest.current = null;
    received.current = 0;
    offsets.current = [];
    clock.current = null;
    receivedRun.current = null;
    lastEpoch.current = undefined;
    feed.reset();

    async function ping() {
      if (syncing || lifetime.signal.aborted) return;
      syncing = true;
      try {
        const started = performance.now();
        const response = await studioRequest("/api/showtime/v1/clock", binding!, {
          signal: AbortSignal.any([lifetime.signal, AbortSignal.timeout(1500)]),
        });
        const ended = performance.now();
        const reply: {instance: string; received_ms: number; sent_ms: number} = await response.json();
        if (lifetime.signal.aborted || (latest.current && latest.current.instance !== reply.instance)) return;
        const rtt = ended - started - (reply.sent_ms - reply.received_ms);
        const offset = (ended + started - reply.sent_ms - reply.received_ms) / 2;
        if (rtt >= 0 && rtt < 250) {
          offsets.current = [...offsets.current.filter(item => ended - item.measured < 10000),
            { offset, rtt, measured: ended }].slice(-20);
          clock.current = offsets.current.reduce((a, b) => a.rtt <= b.rtt ? a : b);
          feed.observeOffset(clock.current.offset, clock.current.rtt);
        }
      } catch { /* The stream and its freshness timer drive connection state. */ }
      finally { syncing = false; }
    }

    function receive(next: LiveState) {
      if (lifetime.signal.aborted) return;
      const previous = latest.current;
      const previousOffset = feed.tempoOffset();
      if (previous && next.instance !== previous.instance) {
        offsets.current = [];
        clock.current = null;
        feed.reset();
        void ping();
      }
      if (next.run_id !== receivedRun.current || next.jump_pending || next.cursor?.epoch !== lastEpoch.current) {
        feed.reset();
        if (clock.current) feed.observeOffset(clock.current.offset, clock.current.rtt);
      }
      receivedRun.current = next.run_id;
      lastEpoch.current = next.cursor?.epoch;
      latest.current = next;
      received.current = performance.now();
      streamHealthy = true;
      setConnectionStatus("connected");
      if (next.clock && !next.jump_pending) feed.receive(next.clock);
      const nextOffset = feed.tempoOffset();
      if (previous && (previous.run_id !== next.run_id || !!previous.jump_pending !== !!next.jump_pending ||
        (previous.map_revision ?? null) !== (next.map_revision ?? null) ||
        (previousOffset !== undefined && nextOffset !== undefined && previousOffset !== nextOffset))) {
        beatGeneration.current++;
      }
      setState(next);
      const target = chartTarget(next);
      if (!target) {
        chartFetch?.abort();
        requestedChart = "";
        setChart(null);
        return;
      }
      const key = [next.instance, target.id, target.revision, target.map].join("/");
      if (key === requestedChart) return;
      requestedChart = key;
      chartFetch?.abort();
      chartFetch = new AbortController();
      const signal = chartFetch.signal;
      void request<LiveChart>("chart/" + encodeURIComponent(target.id), binding!, { signal })
        .then(value => {
          if (lifetime.signal.aborted || signal.aborted) return;
          if (value.revision !== target.revision || (value.map_revision ?? null) !== target.map) {
            requestedChart = "";
            return;
          }
          setChart({ instance: next.instance, id: target.id, chart: value });
          setIssue("");
        }).catch(problem => {
          if (lifetime.signal.aborted || signal.aborted) return;
          requestedChart = "";
          if (!(problem instanceof ShowtimeHttpError && problem.status === 409)) setIssue(problem.message);
        });
    }

    async function connect() {
      const attempt = new AbortController();
      connection = attempt;
      connectingSince = performance.now();
      try {
        await watch(binding!, AbortSignal.any([lifetime.signal, attempt.signal]), next => {
          if (!attempt.signal.aborted) receive(next);
        });
      } catch (problem) {
        if (lifetime.signal.aborted) return;
        streamHealthy = false;
        setReconnecting(true);
        if (problem instanceof ShowtimeHttpError && problem.status === 401) {
          setConnectionStatus("failed");
          setExpired(true);
          return;
        }
        if (attempt.signal.reason !== resume && !hasRecentState()) setConnectionStatus("failed");
        retry = window.setTimeout(connect, 400);
      }
    }
    void connect();
    void ping();
    const updates = window.setInterval(() => {
      const now = performance.now();
      const live = latest.current;
      const age = now - received.current;
      // A replacement stream can confirm the same state before the last snapshot expires.
      if (live && age >= STATE_EXPIRES_MS) setConnectionStatus("failed");
      const fresh = streamHealthy && age <= (live?.run_id ? 250 : 2000);
      const ready = !!clock.current && now - clock.current.measured < 10000;
      setTimingUncertain(!ready || clock.current!.rtt >= 20);
      setReconnecting(!live || !fresh || !ready);
      if (connection && !connection.signal.aborted && now - Math.max(received.current, connectingSince) >= RENEW_STREAM_MS) {
        connection.abort();
      }
    }, 40);
    const pings = window.setInterval(ping, 500);
    const onResume = () => {
      if (!document.hidden) {
        if (streamHealthy && performance.now() - received.current < RENEW_STREAM_MS) {
          void ping();
          return;
        }
        if (latest.current && !hasRecentState()) setConnectionStatus("failed");
        clock.current = null;
        offsets.current = [];
        feed.reset();
        streamHealthy = false;
        setReconnecting(true);
        connection?.abort(resume);
        void ping();
      }
    };
    document.addEventListener("visibilitychange", onResume);
    return () => {
      lifetime.abort();
      chartFetch?.abort();
      window.clearTimeout(retry);
      window.clearInterval(updates);
      window.clearInterval(pings);
      document.removeEventListener("visibilitychange", onResume);
    };
  }, [binding, feed, open]);

  function referenceAtFrame(): ReferenceInfo | null {
    const current = latest.current, map = chart?.reference;
    const cursor = current?.cursor;
    if (!map || !cursor || cursor.pending || current.map_revision !== chart?.map_revision) return null;
    const estimate = clock.current;
    const age = performance.now() - ((current.sampled_ms ?? 0) + (estimate?.offset ?? 0));
    if (!estimate || age < -20 || age > 250) return null;
    if (cursor.paused) return { ...map, position: cursor };
    const seconds = cursor.seconds + Math.max(0, age) / 1000;
    const count = cursor.count_in;
    if (count && count.interval && count.start !== undefined && count.end !== undefined && seconds < count.end) {
      const tick = Math.max(0, Math.floor((seconds - count.start) / count.interval));
      return { ...map, position: { ...cursor, seconds, count_in: { ...count,
        bar: Math.min(count.bars, Math.floor(tick / count.beats) + 1), beat: tick % count.beats + 1 } } };
    }
    const anchor = anchorAt(map.anchors, seconds);
    const gap = map.review?.unmapped_ranges?.some(range => range.start <= seconds && (!anchor || anchor.seconds < range.end));
    return { ...map, position: { ...cursor, seconds, count_in: null, anchor: gap ? null : anchor } };
  }
  const matching = !!chart && !!target && chart.revision === target.revision && (chart.map_revision ?? null) === target.map;
  function readBeatCue(): StageBeatSchedule {
    const current = latest.current, sample = clock.current, now = performance.now();
    const run = current?.run_id;
    if (!run) return { epoch: "", schedule: null };
    const epoch = [current.instance.slice(0, 24), run.slice(0, 48), beatGeneration.current, current.cursor?.epoch ?? 0].join(":");
    const unavailable = { epoch, schedule: null };
    if (!sample || sample.rtt >= 20 || now - sample.measured >= 10000 || now - received.current > 250 ||
      reconnecting || !matching || chart?.revision !== current.chart_revision ||
      (chart?.map_revision ?? null) !== (current.map_revision ?? null) || current.jump_pending) return unavailable;
    if (current.sampled_ms === undefined) return unavailable;
    const validUntil = Math.min(sample.measured + 10000, received.current + 250, current.sampled_ms + sample.offset + 250);
    if (now >= validUntil) return unavailable;
    if (current.mode !== "reference") return { epoch, validUntil, schedule: feed.beatSchedule(run, sample.offset) };
    const cursor = current.cursor, map = referenceAtFrame();
    if (!cursor || cursor.pending || cursor.paused || !map || !chart) return unavailable;
    return { epoch, validUntil, schedule: referenceBeatSchedule(chart.song, map, cursor, now, current.sampled_ms + sample.offset) };
  }
  return { state, chart, matching, connectionStatus, hasRecentState, connected: connectionStatus === "connected",
    reconnecting, timingUncertain, feed, referenceAtFrame, readBeatCue, issue, expired };
}

function chartTarget(state: LiveState) {
  if (state.run_id) return { id: state.run_id, revision: state.chart_revision, map: state.map_revision ?? null };
  const ready = state.ready;
  return ready ? { id: ready.id, revision: ready.chart_revision, map: ready.map_revision ?? null } : null;
}

export function SharedShowtime({ embedded = false }: { embedded?: boolean }) {
  const [binding, setBinding] = useState(readBinding);
  const params = new URLSearchParams(location.search);
  const downloadsPage = params.get("view") === "practice";
  const phone = params.get("layout") === "phone";
  const compact = !downloadsPage && (embedded || phone);
  useLayoutEffect(() => {
    if (downloadsPage) return;
    // An embedded Android WebView can resolve viewport units to zero despite a nonzero innerHeight.
    const style = document.documentElement.style;
    const updateHeight = () => {
      if (window.innerHeight > 0) style.setProperty("--showtime-pane-height", window.innerHeight + "px");
    };
    updateHeight();
    window.addEventListener("resize", updateHeight);
    return () => {
      window.removeEventListener("resize", updateHeight);
      style.removeProperty("--showtime-pane-height");
    };
  }, [downloadsPage]);
  const [code, setCode] = useState("");
  const [catalog, setCatalog] = useState<SongListing[] | null>(null);
  const [catalogFailed, setCatalogFailed] = useState(false);
  const [downloadsExpired, setDownloadsExpired] = useState(false);
  const [packs, setPacks] = useState<Pack[]>([]);
  const [practice, setPractice] = useState<Pack | null>(null);
  const [search, setSearch] = useState("");
  const [selection, setSelection] = useState<SongSelection>({ query: "", sort: "title", id: "" });
  const [lyricsId, setLyricsId] = useState("");
  const [localPreparation, setLocalPreparation] = useState<{
    song_id: string; mode: ShowtimeMode; binding: Binding; instance: string; revision: number;
  }>();
  const [nativeCueExited, setNativeCueExited] = useState(false);
  const { show } = useToast();
  const setError = (message: string) => show(message, "error");
  const [busy, setBusy] = useState(false);
  const [acknowledged, setAcknowledged] = useState<Pick<LiveState, "instance" | "revision">>();
  const commandPending = useRef(false);
  const [downloading, setDownloading] = useState("");
  const [offlineReady, setOfflineReady] = useState(false);
  const [checked, setChecked] = useState(false);
  const packsRef = useRef<Pack[]>([]);
  const update = useRef<AbortController | null>(null);
  const live = useLive(binding, !downloadsPage);
  useEffect(() => {
    if (embedded) nativeStage()?.connection?.(live.connectionStatus);
  }, [embedded, live.connectionStatus]);
  const state = live.state;
  const controller = state?.controller === true;
  const legacy = !!state && state.ready === undefined;
  const localReady = legacy && !state.run_id && controller && localPreparation?.binding === binding &&
    localPreparation.instance === state.instance && localPreparation.revision === state.revision ? localPreparation : undefined;
  const sharedReady = state?.ready;
  const ready = sharedReady ?? localReady;
  const commandBusy = busy || Boolean(acknowledged && state && acknowledged.instance === state.instance &&
    state.revision < acknowledged.revision);
  const shown = live.chart;
  const readyChart = sharedReady && live.matching ? shown : null;
  const readyTimeline = useMemo(() => readyChart && lyricTimeline(readyChart.song), [readyChart]);
  const liveScreen = !!binding && !downloadsPage && !live.expired && !lyricsId && !!state?.run_id && !!shown;
  useLayoutEffect(() => {
    if (embedded && !liveScreen) clearNativeBeat(nativeStage());
  }, [embedded, liveScreen]);
  const downbeats = useMemo(() => new Set(shown?.reference?.anchors.filter(anchor =>
    anchor.bar === 1 && anchor.beat === 1 && anchor.seconds >= 0).map(anchor => anchor.section_id)), [shown]);
  useEffect(() => {
    const nativeBinding = (message: MessageEvent) => {
      try {
        const value = JSON.parse(message.data);
        if (value.type !== "xr-personal-mix-binding" || !value.binding?.token || !value.binding?.studio_id) return;
        const { token, studio_id } = value.binding;
        setBinding(current => current && current.token === token && current.studio_id === studio_id
          ? current : { token, studio_id });
      } catch { /* Ignore unrelated web messages. */ }
    };
    window.addEventListener("message", nativeBinding);
    document.addEventListener("message", nativeBinding as EventListener);
    nativeStage()?.ready?.();
    return () => {
      window.removeEventListener("message", nativeBinding);
      document.removeEventListener("message", nativeBinding as EventListener);
    };
  }, []);
  useEffect(() => {
    if (!binding) return;
    let disposed = false;
    const reload = () => void request<{songs: SongListing[]}>("catalog", binding, { signal: AbortSignal.timeout(4000) })
      .then(value => {
        if (disposed) return;
        setCatalog(value.songs);
        setCatalogFailed(false);
        if (downloadsPage) setDownloadsExpired(false);
      }).catch(problem => {
        if (disposed) return;
        if (compact) setCatalogFailed(true);
        if (downloadsPage && problem instanceof ShowtimeHttpError && problem.status === 401) {
          setDownloadsExpired(true);
        }
      });
    reload();
    if (downloadsPage) void localPacks(binding).then(value => {
      if (!disposed) { packsRef.current = value; setPacks(value); }
    }).catch(() => {});
    const warm = () => void warmOffline().then(value => { if (!disposed) setOfflineReady(value); }).catch(() => {});
    const offline = () => setChecked(false);
    if (downloadsPage) {
      warm();
      window.addEventListener("online", warm);
      window.addEventListener("offline", offline);
    }
    window.addEventListener("online", reload);
    const catalogTimer = window.setInterval(reload, 15000);
    return () => {
      disposed = true;
      update.current?.abort();
      window.removeEventListener("online", reload);
      window.removeEventListener("online", warm);
      window.removeEventListener("offline", offline);
      window.clearInterval(catalogTimer);
    };
  }, [binding, downloadsPage, compact]);
  useEffect(() => {
    if (!binding || !downloadsPage || practice) return;
    const refresh = async () => {
      if (update.current || !packsRef.current.length) return;
      const operation = new AbortController();
      update.current = operation;
      try {
        for (const pack of packsRef.current) {
          const id = pack.manifest.song.id;
          setDownloading(id);
          try {
            const next = await downloadPack(binding, id, pack, operation.signal);
            packsRef.current = packsRef.current.map(item => item.key === next.key ? next : item);
            setPacks(packsRef.current);
          } catch (problem) {
            if (operation.signal.aborted) return;
            if (problem instanceof ShowtimeHttpError && problem.status === 404) {
              await removePack(pack.key);
              packsRef.current = packsRef.current.filter(item => item.key !== pack.key);
              setPacks(packsRef.current);
            } else {
              setChecked(false);
              return;
            }
          }
        }
        setChecked(true);
      } finally { update.current = null; setDownloading(""); }
    };
    const resume = () => void refresh();
    const interval = window.setInterval(resume, 15000);
    window.addEventListener("online", resume);
    return () => { window.removeEventListener("online", resume); window.clearInterval(interval); update.current?.abort(); };
  }, [binding, downloadsPage, practice]);

  async function pair(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const result = await (await studioRequest("/api/personal-mix/v1/pair", undefined, {
        method: "POST", body: JSON.stringify({ code, device: "Showtime browser" }),
      })).json();
      const pairing = { token: result.token, studio_id: result.studio_id };
      localStorage.setItem(PAIRING, JSON.stringify(pairing));
      setCode(""); setBinding(pairing);
    } catch (problem) { setError(String(problem)); }
    finally { setBusy(false); }
  }
  async function control(action: string, extra: Record<string, unknown> = {}) {
    if (!binding || !state || !controller || !live.connected || !live.hasRecentState() || commandBusy || commandPending.current) return;
    commandPending.current = true;
    setBusy(true);
    try {
      const result = await request<{state: LiveState}>("command", binding, { method: "POST", body: JSON.stringify({
        id: crypto.randomUUID(), instance: state.instance, revision: state.revision, run_id: state.run_id, action, ...extra,
      }), signal: AbortSignal.timeout(90000) });
      setAcknowledged(result.state);
    } catch (problem) {
      setError(problem instanceof ShowtimeHttpError ? problem.message : "Pi reply interrupted. Check the current playback before trying again.");
    } finally { commandPending.current = false; setBusy(false); }
  }
  function prepare(mode: ShowtimeMode, songId: string) {
    if (!binding || !state || !controller || !state.available || !live.connected || !live.hasRecentState()) return;
    if (legacy) setLocalPreparation({ song_id: songId, mode, binding, instance: state.instance, revision: state.revision });
    else void control("prepare", { mode, song_id: songId });
  }
  async function addPack(id: string) {
    if (!binding || update.current) return;
    const operation = new AbortController();
    update.current = operation;
    setDownloading(id);
    try {
      const old = packsRef.current.find(pack => pack.manifest.song.id === id);
      const next = await downloadPack(binding, id, old, operation.signal);
      packsRef.current = [...packsRef.current.filter(pack => pack.key !== next.key), next];
      setPacks(packsRef.current);
      setChecked(true);
      void navigator.storage?.persist?.().catch(() => {});
    } catch (problem) {
      if (!operation.signal.aborted) setError(String(problem));
    } finally { update.current = null; setDownloading(""); }
  }
  function exit() {
    const bridge = nativeStage();
    if (embedded) setNativeCueExited(true);
    clearNativeBeat(bridge);
    if (bridge?.exit) bridge.exit(); else location.assign("/");
  }
  useToastNotice(live.issue ?? undefined, "error");
  if (practice) {
    return <Practice pack={practice} onExit={() => setPractice(null)} />;
  }
  if (liveScreen && state?.run_id && shown) {
    const changing = !live.matching || state.jump_pending || state.cursor?.pending;
    const frozen = live.reconnecting || changing;
    const referenceMode = state.mode === "reference";
    const controlsAvailable = controller && state.controllable === true;
    const disabled = commandBusy || !live.connected || !!changing;
    const sections = shown.song.arrangement?.sections ?? [];
    const playable = (section: { id: string }) => !referenceMode || downbeats.has(section.id);
    const jump = (id: string) => void control("jump", { section_id: id });
    return <Showtime song={shown.song} runId={state.run_id} phone={compact}
      readingWindow beatCue={live.readBeatCue} beatBridge={embedded && !nativeCueExited ? nativeStage() : undefined}
      bypassSectionBpm={state.bypass_section_bpm === true} feed={live.feed}
      reference={referenceMode ? shown.reference ?? null : undefined}
      referenceAtFrame={referenceMode ? live.referenceAtFrame : undefined}
      timingStatus={live.timingUncertain ? "Following the Pi · network timing unverified" : "Following the Pi"}
      staleTimingStatus={changing && live.connected ? "Syncing playback with Studio…" : "Holding last confirmed position"}
      transportStatus={commandBusy ? "Waiting for Studio to confirm the change…" : undefined}
      connectionError={!!frozen} completed={false} onExit={exit}
      headerActions={embedded ? undefined : <ShowtimeActions connection={live.connectionStatus} onExit={exit} />}
      allowFullscreen={!embedded}
      transportPaused={referenceMode ? state.cursor?.paused : undefined}
      tabletControls={(sectionId, browseAction) => {
        const section = state.cursor?.count_in?.section_id || state.cursor?.anchor?.section_id || sectionId;
        const index = sections.findIndex(item => item.id === section);
        const previous = index > 0 ? sections.slice(0, index).reverse().find(playable) : undefined;
        const next = index >= 0 ? sections.slice(index + 1).find(playable) : undefined;
        return <StageControls disabled={disabled} browse={browseAction}
          transport={controlsAvailable ? {
            previous: previous ? () => jump(previous.id) : undefined,
            next: next ? () => jump(next.id) : undefined,
            playPause: referenceMode && state.cursor ? () => void control(state.cursor?.paused ? "resume" : "pause") : undefined,
            playing: state.cursor?.paused === false,
            stop: () => void control("stop"),
          } : undefined}
          mix={controlsAvailable && referenceMode && state.stems_available ? {
            value: restoreStemMix(state.stem_mix), remote: true,
            change: options => void control("stems", { options }),
          } : undefined}
          levels={controlsAvailable && state.gains ? {
            values: state.gains, remote: true,
            change: (name, value) => void control("gains", { gains: { [name]: value } }),
          } : undefined}
          more={<>
            {controlsAvailable && <>
              {sections.length > 1 && <label>Jump to section
                <select aria-label="Jump to section" value="" disabled={disabled}
                  onChange={event => { if (event.target.value) jump(event.target.value); }}>
                  <option value="">Choose a section</option>
                  {sections.filter(playable).map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
                </select>
              </label>}
              {index >= 0 && playable(sections[index]) &&
                <button disabled={disabled} onClick={() => jump(sections[index].id)}>Restart section</button>}
              {!referenceMode && <div className="stage-tempo" role="group" aria-label="Tempo adjustment">
                {[-1, 1].map(delta => <button key={delta} disabled={disabled} onClick={() => void control("nudge", { delta })}>
                  {delta < 0 ? "−1 BPM" : "+1 BPM"}
                </button>)}
              </div>}
            </>}

          </>} />;
      }} />;
  }
  const available = (catalog ?? []).filter(song => (song.title + " " + (song.artist || "")).toLowerCase().includes(search.trim().toLowerCase()));
  const missing = available.filter(song => !packs.some(pack => pack.manifest.song.id === song.id));
  const songsVisible = binding && !downloadsPage && !live.expired && !state?.run_id && !ready && !lyricsId;
  const readySong = live.matching ? shown?.song : catalog?.find(song => song.id === ready?.song_id);
  return <main className={`shared-showtime${downloadsPage ? "" : " shared-showtime-menu"}${compact ? " showtime-phone" : ""}${embedded ? " showtime-embedded" : ""}`}>
    {!embedded && <header>
      <h1>{downloadsPage ? "Practice downloads" : ready && !lyricsId ? readySong?.title || "Showtime" : "Showtime"}</h1>
      {downloadsPage ? <>
        <AppearanceSelect />
        <button onClick={exit}>Back to mixer</button>
      </> : <div className="showtime-header-tools">
        {!phone && <AppearanceSelect />}
        <ShowtimeActions connection={live.connectionStatus} onExit={exit} />
      </div>}
    </header>}
    {live.issue && live.expired && <p>{live.issue}</p>}
    {(!binding || live.expired || downloadsExpired) && <form onSubmit={pair}>
      <label>Studio pairing code <input value={code} inputMode="numeric" maxLength={6} onChange={event => setCode(event.target.value)} /></label>
      <button disabled={busy || !/^\d{6}$/.test(code)}>Pair this device</button>
    </form>}
    {binding && !downloadsPage && !live.expired && <>
      {lyricsId ? <ManualLyrics key={binding.studio_id + "/" + lyricsId} binding={binding} id={lyricsId} legacy={legacy}
        onBack={() => setLyricsId("")} /> :
        state?.run_id ? <p role="status">Loading the current song…</p> :
        ready ? <section className="showtime-standby" aria-label="Showtime standby">
          {embedded && <h1>{readySong?.title || "Showtime"}</h1>}
          <p>{ready.mode === "band" ? "Live band" : "Backing Track"}</p>
          <p role="status">{controller ? "Press play to start" : "Waiting for controller"}</p>
          {controller && <div className="showtime-standby-actions">
            <button type="button" className="primary" disabled={commandBusy || !live.connected || !state?.available}
              onClick={() => void control("play", { accept_unverified: ready.mode === "reference",
                ...(sharedReady ? { ready_id: sharedReady.id } : { mode: ready.mode, song_id: ready.song_id }) })}>
              Play
            </button>
            <button type="button" disabled={commandBusy || (!!sharedReady && !live.connected)}
              onClick={() => sharedReady ? void control("clear_ready", { ready_id: sharedReady.id }) : setLocalPreparation(undefined)}>Clear</button>
          </div>}
          {readyChart && readyTimeline && <ShowtimeArrangement song={readyChart.song} timeline={readyTimeline} />}
        </section> :
        !state ? <p role="status">Connecting to Studio…</p> :
        !controller ? <p role="status">Following only. Enable Can control Showtime in Studio’s Paired phones to use transport.</p> :
          !state.available && <p role="status">Studio must be idle and its audio engine online to start playback.</p>}
      {songsVisible && <ShowtimeSongPicker songs={catalog} selection={selection}
        onChange={setSelection} blocked={!controller || commandBusy || !state?.available || !live.connected}
        preparing={commandBusy} compact={compact} allowSort={!phone} catalogFailed={catalogFailed} allowFavourites={embedded}
        onPrepare={prepare} onLyrics={setLyricsId} />}
    </>}
    {binding && downloadsPage && <>
      <section aria-label="Download songs">
        <p role="status">{downloading ? "Updating practice pack…" : checked ? "Up to date" : "Showing last completed downloads"}</p>
        {!offlineReady && <p>Open this screen while connected to Studio to prepare offline access.</p>}
        {packs.map(pack => <article key={pack.key}>
          <div><strong>{pack.manifest.song.title}</strong>
            <small>{pack.manifest.reference?.pcm ? "Reference + five stems downloaded" : pack.manifest.reference ? "Reference audio downloaded" : "Reference audio unavailable"}</small>
            <small>{(Object.values(pack.manifest.assets).reduce((n, asset) => n + asset.bytes, 0) / 1_000_000).toFixed(1)} MB downloaded</small>
            <small>Synced {new Date(pack.synced).toLocaleString()}</small></div>
          <button onClick={() => setPractice(pack)}>Practice</button>
          <button disabled={!!downloading} onClick={() => void removePack(pack.key).then(() => {
            packsRef.current = packsRef.current.filter(item => item.key !== pack.key); setPacks(packsRef.current);
          }).catch(problem => setError(String(problem)))}>Remove</button>
        </article>)}
        <label>Search saved songs <input value={search} onChange={event => setSearch(event.target.value)} /></label>
        {missing.map(song => <article key={song.id}>
          <strong>{song.title}</strong><button disabled={!!downloading} onClick={() => void addPack(song.id)}>Download</button>
        </article>)}
      </section>
    </>}
  </main>;
}

function ManualLyrics({ binding, id, legacy, onBack }: { binding: Binding; id: string; legacy: boolean; onBack: () => void }) {
  const [chart, setChart] = useState<Pick<LiveChart, "song"> | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const operation = new AbortController();
    const signal = AbortSignal.any([operation.signal, AbortSignal.timeout(legacy ? 30000 : 6000)]);
    const songId = encodeURIComponent(id);
    const pending = legacy ? request<Manifest>("pack/" + songId, binding, { signal })
      : request<LiveChart>("catalog/" + songId + "/chart", binding, { signal });
    setError("");
    void pending
      .then(value => { if (!operation.signal.aborted) setChart(value); })
      .catch(problem => { if (!operation.signal.aborted) setError(
        problem instanceof ShowtimeHttpError ? problem.message : "Could not load the lyrics."); });
    return () => operation.abort();
  }, [binding, id, legacy]);
  const timeline = useMemo(() => chart && lyricTimeline(chart.song), [chart]);
  return <section className="showtime-manual">
    <div className="showtime-manual-heading">
      <button type="button" onClick={onBack}>Back to songs</button>
      {chart && <h2>{chart.song.title}</h2>}
    </div>
    {chart && timeline ? <ShowtimeArrangement song={chart.song} timeline={timeline} /> :
      <p role="status">{error || "Loading lyrics…"}</p>}
  </section>;
}

function ShowtimeActions({ connection, onExit }: { connection: ConnectionStatus; onExit: () => void }) {
  const failed = connection === "failed";
  const Signal = failed ? WifiOff : Wifi;
  const status = failed ? "Studio connection failed" : connection === "connected" ? "Studio connected" : "Studio connection starting";
  return <div className="showtime-header-actions">
    <div className={failed ? "showtime-signal is-failed" : "showtime-signal"}
      role="status" aria-label={status} title={status}>
      <Signal size={20} aria-hidden="true" />
    </div>
    <button type="button" className="showtime-exit" aria-label="Exit Showtime" title="Exit Showtime" onClick={onExit}>
      <LogOut size={21} aria-hidden="true" />
    </button>
  </div>;
}
