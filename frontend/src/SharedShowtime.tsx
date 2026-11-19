import { useEffect, useMemo, useRef, useState, type FormEvent, type Ref } from "react";
import { Download, FileAudio, Play, Search, Trash2 } from "lucide-react";
import { Showtime } from "./Showtime";
import { Practice } from "./Practice";
import { StageControls } from "./StageControls";
import { restoreStemMix } from "./stem-mix";
import { SongClockFeed } from "./song-clock";
import {
  anchorAt, downloadPack, localPacks, removePack, request, studioRequest, watch,
  ShowtimeHttpError, type Binding, type LiveChart, type LiveState, type Pack, type SongListing,
} from "./showtime-client";
import type { ReferenceInfo } from "./useReferencePlayback";
import "./songs.css";
import "./shared-showtime.css";
import { AppearanceSelect } from "./Appearance";

const PAIRING = "xr-showtime-pairing";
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
  const [chart, setChart] = useState<LiveChart | null>(null);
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

  useEffect(() => {
    if (!open || !binding) return;
    const lifetime = new AbortController();
    let connection: AbortController | undefined;
    let retry = 0;
    let chartFetch: AbortController | undefined;
    let requestedChart = "";
    let syncing = false;
    let connectingSince = performance.now();
    setIssue("");
    setExpired(false);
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
      if (next.clock && !next.jump_pending) feed.receive(next.clock);
      setState(next);
      if (!next.run_id) {
        chartFetch?.abort();
        requestedChart = "";
        setChart(null);
        return;
      }
      const key = [next.instance, next.run_id, next.chart_revision, next.map_revision].join("/");
      if (key === requestedChart) return;
      requestedChart = key;
      chartFetch?.abort();
      chartFetch = new AbortController();
      const signal = chartFetch.signal;
      void request<LiveChart>("chart/" + encodeURIComponent(next.run_id), binding!, { signal })
        .then(value => {
          if (lifetime.signal.aborted || signal.aborted) return;
          if (value.revision !== next.chart_revision || value.map_revision !== next.map_revision) {
            requestedChart = "";
            return;
          }
          setChart(value);
          setIssue("");
        }).catch(problem => {
          if (lifetime.signal.aborted || signal.aborted) return;
          requestedChart = "";
          if (!(problem instanceof ShowtimeHttpError && problem.status === 409)) setIssue(problem.message);
        });
    }

    async function connect() {
      connection = new AbortController();
      connectingSince = performance.now();
      try {
        await watch(binding!, AbortSignal.any([lifetime.signal, connection.signal]), receive);
      } catch (problem) {
        if (lifetime.signal.aborted) return;
        setReconnecting(true);
        if (problem instanceof ShowtimeHttpError && problem.status === 401) {
          setExpired(true);
          return;
        }
        retry = window.setTimeout(connect, 400);
      }
    }
    void connect();
    void ping();
    const updates = window.setInterval(() => {
      const now = performance.now();
      const live = latest.current;
      const fresh = now - received.current <= (live?.run_id ? 250 : 2000);
      const ready = !!clock.current && now - clock.current.measured < 10000;
      setTimingUncertain(!ready || clock.current!.rtt >= 20);
      setReconnecting(!live || !fresh || !ready);
      if (now - Math.max(received.current, connectingSince) > 3000) connection?.abort();
    }, 40);
    const pings = window.setInterval(ping, 500);
    const onResume = () => {
      if (!document.hidden) {
        clock.current = null;
        offsets.current = [];
        feed.reset();
        setReconnecting(true);
        connection?.abort();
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
    const gap = map.review?.unmapped_ranges?.some(range => range.start <= seconds && seconds < range.end);
    return { ...map, position: { ...cursor, seconds, count_in: null, anchor: gap ? null : anchorAt(map.anchors, seconds) } };
  }
  const matching = chart?.revision === state?.chart_revision && chart?.map_revision === state?.map_revision;
  return { state, chart, matching, reconnecting, timingUncertain, feed, referenceAtFrame, issue, expired };
}

type PracticeBrowse = {
  query: string;
  downloaded: boolean;
  sort: "title" | "artist" | "recent";
  selectedId: string;
};

function PracticePicker({ catalog, catalogState, packs, localPacksPending, busy, offlineReady, browse, onBrowse,
  practiseButton, onPractise, onDownload, onRemove }: {
  catalog: SongListing[];
  catalogState: "loading" | "ready" | "unavailable";
  packs: Pack[];
  localPacksPending: boolean;
  busy: string;
  offlineReady: boolean;
  browse: PracticeBrowse;
  onBrowse: (change: Partial<PracticeBrowse>) => void;
  practiseButton: Ref<HTMLButtonElement>;
  onPractise: (pack: Pack) => void;
  onDownload: (id: string) => void;
  onRemove: (pack: Pack) => void;
}) {
  const local = new Map(packs.map(pack => [pack.manifest.song.id, pack]));
  const songs = new Map(catalog.map(song => [song.id, song]));
  for (const pack of packs) {
    const song = pack.manifest.song;
    if (!songs.has(song.id)) songs.set(song.id, song);
  }
  const words = browse.query.toLocaleLowerCase().trim().split(/\s+/);
  const rows = Array.from(songs.values(), song => ({ song, pack: local.get(song.id) }))
    .filter(({ song, pack }) => {
      const name = (song.title + " " + (song.artist || "")).toLocaleLowerCase();
      return (!browse.downloaded || pack) && words.every(word => name.includes(word));
    })
    .sort((a, b) => {
      if (browse.sort === "recent") {
        const newestFirst = (b.pack?.synced ?? 0) - (a.pack?.synced ?? 0);
        if (newestFirst) return newestFirst;
      }
      if (browse.sort === "artist") {
        const byArtist = (a.song.artist || "").localeCompare(b.song.artist || "");
        if (byArtist) return byArtist;
      }
      return a.song.title.localeCompare(b.song.title) || a.song.id.localeCompare(b.song.id);
    });
  const selected = rows.find(({ song }) => song.id === browse.selectedId);
  const selectedPack = selected?.pack;
  const emptyMessage = localPacksPending || (!browse.downloaded && catalogState === "loading")
    ? "Loading practice songs…"
    : browse.query.trim() ? "No songs match your search."
    : browse.downloaded ? "No songs downloaded on this device."
    : catalogState === "unavailable" ? "Connect to Studio to browse and download songs."
    : "No songs available for practice.";

  return <section className="practice-picker" aria-labelledby="practice-picker-title">
    <div className="practice-picker-toolbar">
      <div className="practice-picker-heading">
        <h2 id="practice-picker-title">Practice pack</h2>
        <p role="status">{busy || (catalogState === "unavailable" ? "Studio unavailable" :
          localPacksPending ? "Checking downloads…" : `${packs.length} downloaded`)}</p>
      </div>
      <div className="practice-picker-tools">
        <label className="practice-search">
          <Search size={17} aria-hidden="true" />
          <input type="search" aria-label="Find a practice song or artist" placeholder="Find a song or artist…"
            value={browse.query} onChange={event => onBrowse({ query: event.target.value })} />
        </label>
        <div className="practice-filters" role="group" aria-label="Show practice songs">
          <button type="button" aria-pressed={!browse.downloaded} onClick={() => onBrowse({ downloaded: false })}>All songs</button>
          <button type="button" aria-pressed={browse.downloaded} onClick={() => onBrowse({ downloaded: true })}>Downloaded</button>
        </div>
        <label className="practice-sort">
          <span>Sort by</span>
          <select value={browse.sort} onChange={event => onBrowse({ sort: event.target.value as PracticeBrowse["sort"] })}>
            <option value="title">Title</option>
            <option value="artist">Artist</option>
            <option value="recent">Last synced</option>
          </select>
        </label>
      </div>
    </div>
    <div className="practice-picker-list">
      {rows.length ? <>
        <div className="practice-entry practice-entry-head" aria-hidden="true">
          <span>Song</span><span>Audio</span><span>Size</span>
        </div>
        <div role="radiogroup" aria-label="Practice songs">
          {rows.map(({ song, pack }) => {
            const reference = pack?.manifest.reference;
            const audio = reference?.pcm ? "Reference + stems" : reference ? "Reference audio" :
              pack ? "Live band cues" : "Not downloaded";
            const bytes = pack && Object.values(pack.manifest.assets).reduce((sum, asset) => sum + asset.bytes, 0);
            return <label className="practice-entry practice-song" key={song.id}>
              <input type="radio" name="practice-song" value={song.id} checked={song.id === selected?.song.id}
                aria-label={[song.title, song.artist].filter(Boolean).join(" · ")}
                aria-describedby={`practice-audio-${song.id}`}
                onChange={() => onBrowse({ selectedId: song.id })} />
              <span className="practice-song-name">
                <FileAudio size={18} aria-hidden="true" />
                <span><strong>{song.title}</strong>{song.artist && <span>{song.artist}</span>}</span>
              </span>
              <span className="practice-song-audio" id={`practice-audio-${song.id}`}>{audio}</span>
              <span className="practice-song-size">{bytes === undefined ? "" : `${(bytes / 1_000_000).toFixed(1)} MB`}</span>
            </label>;
          })}
        </div>
      </> : <p className="practice-empty" role="status">{emptyMessage}</p>}
    </div>
    {rows.length > 0 && <div className="practice-picker-footer">
      <div className="practice-selection">
        {selected ? <>
          <strong>{selected.song.title}</strong>
          <span>{selectedPack ? `Synced ${new Date(selectedPack.synced).toLocaleString()}` :
            catalogState === "unavailable" ? "Connect to Studio to download" : "Download for offline practice"}</span>
        </> : <span>Select a song</span>}
      </div>
      <div className="practice-actions">
        {selectedPack && <button type="button" disabled={!!busy} onClick={() => onRemove(selectedPack)}>
          <Trash2 size={16} aria-hidden="true" /> Remove download
        </button>}
        {selected && !selectedPack ? <button type="button" className="primary"
          disabled={!!busy || localPacksPending || catalogState !== "ready"} onClick={() => onDownload(selected.song.id)}>
          <Download size={17} aria-hidden="true" /> Download
        </button> : <button ref={practiseButton} type="button" className="primary" disabled={!selectedPack}
          onClick={() => { if (selectedPack) onPractise(selectedPack); }}>
          <Play size={17} aria-hidden="true" /> Practise
        </button>}
      </div>
    </div>}
    {!offlineReady && catalogState === "ready" && <p className="practice-offline-note">
      Keep this screen open while connected to prepare offline access.
    </p>}
  </section>;
}

export function SharedShowtime() {
  const [binding, setBinding] = useState(readBinding);
  const [view, setView] = useState<"live" | "home" | "practice">("live");
  const [code, setCode] = useState("");
  const [catalog, setCatalog] = useState<SongListing[]>([]);
  const [catalogState, setCatalogState] = useState<"loading" | "ready" | "unavailable">("loading");
  const [packs, setPacks] = useState<Pack[]>([]);
  const [localPacksPending, setLocalPacksPending] = useState(true);
  const [practiceBrowse, setPracticeBrowse] = useState<PracticeBrowse>({
    query: "", downloaded: false, sort: "title", selectedId: "",
  });
  const [practice, setPractice] = useState<Pack | null>(null);
  const practiseButton = useRef<HTMLButtonElement>(null);
  const returningFromPractice = useRef(false);
  useEffect(() => {
    if (view === "home" && returningFromPractice.current) {
      returningFromPractice.current = false;
      practiseButton.current?.focus();
    }
  }, [view]);
  const [search, setSearch] = useState("");
  const [songId, setSongId] = useState("");
  const [mode, setMode] = useState<"band" | "reference">("band");
  const [accepted, setAccepted] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [acknowledged, setAcknowledged] = useState<Pick<LiveState, "instance" | "revision">>();
  const commandPending = useRef(false);
  const [downloading, setDownloading] = useState("");
  const [offlineReady, setOfflineReady] = useState(false);
  const [removing, setRemoving] = useState(false);
  const removalPending = useRef(false);
  const packsRef = useRef<Pack[]>([]);
  const update = useRef<AbortController | null>(null);
  const live = useLive(binding, view === "live");
  const state = live.state;
  const controller = state?.controller === true;
  const commandBusy = busy || Boolean(acknowledged && state && acknowledged.instance === state.instance &&
    state.revision < acknowledged.revision);
  const shown = live.chart;
  const downbeats = useMemo(() => new Set(shown?.reference?.anchors.filter(anchor =>
    anchor.bar === 1 && anchor.beat === 1 && anchor.seconds >= 0).map(anchor => anchor.section_id)), [shown]);
  useEffect(() => {
    const nativeBinding = (message: MessageEvent) => {
      try {
        const value = JSON.parse(message.data);
        if (value.type !== "xr-personal-mix-binding" || !value.binding?.token || !value.binding?.studio_id) return;
        setBinding(value.binding);
      } catch { /* Ignore unrelated web messages. */ }
    };
    window.addEventListener("message", nativeBinding);
    document.addEventListener("message", nativeBinding as EventListener);
    const bridge = (window as Window & { XRPersonalMix?: { ready?: () => void } }).XRPersonalMix;
    bridge?.ready?.();
    return () => {
      window.removeEventListener("message", nativeBinding);
      document.removeEventListener("message", nativeBinding as EventListener);
    };
  }, []);
  useEffect(() => {
    if (!binding) return;
    let disposed = false;
    let catalogRequest = 0;
    setCatalogState("loading");
    setLocalPacksPending(true);
    const reload = () => {
      const version = ++catalogRequest;
      void request<{songs: SongListing[]}>("catalog", binding, { signal: AbortSignal.timeout(4000) })
        .then(value => {
          if (disposed || version !== catalogRequest) return;
          setCatalog(value.songs);
          setCatalogState("ready");
        }).catch(() => {
          if (!disposed && version === catalogRequest) setCatalogState("unavailable");
        });
    };
    reload();
    void localPacks(binding).then(value => {
      if (!disposed) { packsRef.current = value; setPacks(value); }
    }).catch(() => {}).finally(() => {
      if (!disposed) setLocalPacksPending(false);
    });
    const warm = () => void warmOffline().then(value => { if (!disposed) setOfflineReady(value); }).catch(() => {});
    warm();
    window.addEventListener("online", reload);
    window.addEventListener("online", warm);
    const offline = () => {
      catalogRequest++;
      setCatalogState("unavailable");
    };
    window.addEventListener("offline", offline);
    const catalogTimer = window.setInterval(reload, 15000);
    return () => {
      disposed = true;
      update.current?.abort();
      window.removeEventListener("online", reload);
      window.removeEventListener("online", warm);
      window.removeEventListener("offline", offline);
      window.clearInterval(catalogTimer);
    };
  }, [binding]);
  useEffect(() => {
    if (!binding || (view === "live" && state?.run_id) || view === "practice") return;
    const refresh = async () => {
      if (update.current || removalPending.current || !packsRef.current.length) return;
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
              return;
            }
          }
        }
      } finally { update.current = null; setDownloading(""); }
    };
    const resume = () => void refresh();
    const interval = window.setInterval(resume, 15000);
    window.addEventListener("online", resume);
    return () => { window.removeEventListener("online", resume); window.clearInterval(interval); update.current?.abort(); };
  }, [binding, state?.run_id, view]);

  async function pair(event: FormEvent) {
    event.preventDefault();
    setError(""); setBusy(true);
    try {
      const result = await (await studioRequest("/api/personal-mix/v1/pair", undefined, {
        method: "POST", body: JSON.stringify({ code, device: "Showtime browser" }),
      })).json();
      const pairing = { token: result.token, studio_id: result.studio_id };
      localStorage.setItem(PAIRING, JSON.stringify(pairing));
      setCode(""); setBinding(pairing); setView("live");
    } catch (problem) { setError(String(problem)); }
    finally { setBusy(false); }
  }
  async function control(action: string, extra: Record<string, unknown> = {}) {
    if (!binding || !state || commandBusy || commandPending.current || !controller) return;
    commandPending.current = true;
    setError(""); setBusy(true);
    try {
      const result = await request<{state: LiveState}>("command", binding, { method: "POST", body: JSON.stringify({
        id: crypto.randomUUID(), instance: state.instance, revision: state.revision, run_id: state.run_id, action, ...extra,
      }), signal: AbortSignal.timeout(90000) });
      setAcknowledged(result.state);
    } catch (problem) {
      setError(problem instanceof ShowtimeHttpError ? problem.message : "Pi reply interrupted. Check the current playback before trying again.");
    } finally { commandPending.current = false; setBusy(false); }
  }
  async function addPack(id: string) {
    if (!binding || update.current || removalPending.current || localPacksPending) return;
    const operation = new AbortController();
    update.current = operation;
    setDownloading(id); setError("");
    try {
      const old = packsRef.current.find(pack => pack.manifest.song.id === id);
      const next = await downloadPack(binding, id, old, operation.signal);
      packsRef.current = [...packsRef.current.filter(pack => pack.key !== next.key), next];
      setPacks(packsRef.current);
      void navigator.storage?.persist?.().catch(() => {});
    } catch (problem) {
      if (!operation.signal.aborted) setError(String(problem));
    } finally { update.current = null; setDownloading(""); }
  }
  async function discardPack(pack: Pack) {
    if (update.current || removalPending.current) return;
    removalPending.current = true;
    setRemoving(true); setError("");
    try {
      await removePack(pack.key);
      packsRef.current = packsRef.current.filter(item => item.key !== pack.key);
      setPacks(packsRef.current);
    } catch (problem) { setError(String(problem)); }
    finally { removalPending.current = false; setRemoving(false); }
  }
  function exit() {
    const bridge = (window as Window & { XRPersonalMix?: { exit: () => void } }).XRPersonalMix;
    if (bridge) bridge.exit(); else setView("home");
  }
  if (view === "practice" && practice) {
    return <Practice pack={practice} onExit={() => {
      returningFromPractice.current = true;
      setPractice(null);
      setView("home");
    }} />;
  }
  if (binding && view === "live" && state?.run_id && shown) {
    const frozen = live.reconnecting || !live.matching || state.jump_pending || state.cursor?.pending || live.expired;
    const referenceMode = state.mode === "reference";
    const controlsAvailable = controller && state.controllable === true;
    const disabled = commandBusy || !!frozen;
    const sections = shown.song.arrangement?.sections ?? [];
    const playable = (section: { id: string }) => !referenceMode || downbeats.has(section.id);
    const jump = (id: string) => void control("jump", { section_id: id });
    return <Showtime song={shown.song} runId={state.run_id} offsetMs={state.offset_ms ?? 0}
      bypassSectionBpm={state.bypass_section_bpm === true} feed={live.feed}
      reference={referenceMode ? shown.reference ?? null : undefined}
      referenceAtFrame={referenceMode ? live.referenceAtFrame : undefined}
      timingStatus={live.timingUncertain ? "Following the Pi · network timing unverified" : "Following the Pi"}
      staleTimingStatus="Resyncing · holding last confirmed position"
      connectionError={!!frozen} completed={false} onExit={exit}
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
          message={error && <span role="alert">{error}</span>}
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
            <button onClick={() => setView("home")}>Practice packs</button>
            {live.expired && <button onClick={() => setView("home")}>Pair again</button>}
            <button onClick={exit}>Exit Showtime</button>
          </>} />;
      }} />;
  }
  const available = catalog.filter(song => (song.title + " " + song.artist).toLowerCase().includes(search.trim().toLowerCase()));
  return <main className={view === "home" ? "shared-showtime practice-home" : "shared-showtime"}>
    <header>
      <h1>{view === "live" ? "Showtime" : "Showtime & practice"}</h1>
      <div className="shared-showtime-actions">
        <AppearanceSelect />
        {binding && view === "home" && <button onClick={() => { setError(""); setView("live"); }}>Open Showtime</button>}
        <button onClick={view === "live" ? exit : () => {
          const bridge = (window as Window & { XRPersonalMix?: { exit: () => void } }).XRPersonalMix;
          if (bridge) bridge.exit(); else location.assign("/");
        }}>{view === "live" ? "Exit Showtime" : "Back to mixer"}</button>
      </div>
    </header>
    {(error || live.issue) && <p role="alert">{error || live.issue}</p>}
    {(!binding || live.expired) && <form onSubmit={pair}>
      <label>Studio pairing code <input value={code} inputMode="numeric" maxLength={6} onChange={event => setCode(event.target.value)} /></label>
      <button disabled={busy || !/^\d{6}$/.test(code)}>Pair this device</button>
    </form>}
    {binding && view === "live" && !live.expired && <>
      <p role="status">{live.reconnecting || state?.run_id ? "Resyncing with the Pi…" : "Waiting for song"}</p>
      {controller && !state?.run_id && <section aria-label="Choose a song">
        <label>Search saved songs <input value={search} onChange={event => setSearch(event.target.value)} /></label>
        <label>Song <select value={songId} onChange={event => { setSongId(event.target.value); setAccepted(false); }}>
          <option value="">Choose a saved song</option>
          {available.map(song => <option key={song.id} value={song.id}>{song.title}{song.artist ? " · " + song.artist : ""}</option>)}
        </select></label>
        <label>Playback <select value={mode} onChange={event => { setMode(event.target.value as typeof mode); setAccepted(false); }}>
          <option value="band">Live band</option><option value="reference">Reference</option>
        </select></label>
        {mode === "reference" && <label><input type="checkbox" checked={accepted} onChange={event => setAccepted(event.target.checked)} /> Use the retained reference timing map</label>}
        <button disabled={commandBusy || !songId || !state?.available || live.reconnecting || (mode === "reference" && !accepted)}
          onClick={() => void control("play", { mode, song_id: songId, accept_unverified: accepted })}>
          {busy ? "Preparing…" : "Play on Pi"}
        </button>
      </section>}
      <button onClick={() => setView("home")}>Practice packs</button>
    </>}
    {binding && view === "home" && <PracticePicker
      catalog={catalog} catalogState={catalogState} packs={packs} localPacksPending={localPacksPending}
      busy={removing ? "Removing download…" : downloading ? "Updating practice pack…" : ""}
      offlineReady={offlineReady} browse={practiceBrowse} practiseButton={practiseButton}
      onBrowse={change => setPracticeBrowse(current => ({ ...current, ...change }))}
      onPractise={pack => { setPractice(pack); setView("practice"); }}
      onDownload={id => void addPack(id)} onRemove={pack => void discardPack(pack)} />}
  </main>;
}
