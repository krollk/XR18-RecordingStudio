import { useToast, useToastNotice } from "./Feedback";
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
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
  const [connected, setConnected] = useState(false);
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
    let streamHealthy = false;
    let connectingSince = performance.now();
    setIssue("");
    setExpired(false);
    setConnected(false);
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
      setConnected(true);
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
        streamHealthy = false;
        setConnected(false);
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
      const age = now - received.current;
      // Playback commands use a fresh revision. Only stage position needs the clock offset.
      setConnected(streamHealthy && age <= 2000);
      const fresh = streamHealthy && age <= (live?.run_id ? 250 : 2000);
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
        streamHealthy = false;
        setConnected(false);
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
  return { state, chart, matching, connected, reconnecting, timingUncertain, feed, referenceAtFrame, issue, expired };
}

export function SharedShowtime() {
  const [binding, setBinding] = useState(readBinding);
  const downloadsPage = new URLSearchParams(location.search).get("view") === "practice";
  const [code, setCode] = useState("");
  const [catalog, setCatalog] = useState<SongListing[]>([]);
  const [downloadsExpired, setDownloadsExpired] = useState(false);
  const [packs, setPacks] = useState<Pack[]>([]);
  const [practice, setPractice] = useState<Pack | null>(null);
  const [search, setSearch] = useState("");
  const [songId, setSongId] = useState("");
  const [mode, setMode] = useState<"band" | "reference">("band");
  const [accepted, setAccepted] = useState(false);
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
        const { token, studio_id } = value.binding;
        setBinding(current => current && current.token === token && current.studio_id === studio_id
          ? current : { token, studio_id });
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
    const reload = () => void request<{songs: SongListing[]}>("catalog", binding, { signal: AbortSignal.timeout(4000) })
      .then(value => {
        if (disposed) return;
        setCatalog(value.songs);
        if (downloadsPage) setDownloadsExpired(false);
      }).catch(problem => {
        if (!disposed && downloadsPage && problem instanceof ShowtimeHttpError && problem.status === 401) {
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
  }, [binding, downloadsPage]);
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
    if (!binding || !state || !controller || !live.connected || commandBusy || commandPending.current) return;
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
    const bridge = (window as Window & { XRPersonalMix?: { exit: () => void } }).XRPersonalMix;
    if (bridge) bridge.exit(); else location.assign("/");
  }
  useToastNotice(live.issue ?? undefined, "error");
  if (practice) {
    return <Practice pack={practice} onExit={() => setPractice(null)} />;
  }
  if (binding && !downloadsPage && !live.expired && state?.run_id && shown) {
    const changing = !live.matching || state.jump_pending || state.cursor?.pending;
    const frozen = live.reconnecting || changing;
    const referenceMode = state.mode === "reference";
    const controlsAvailable = controller && state.controllable === true;
    const disabled = commandBusy || !live.connected || !!changing;
    const sections = shown.song.arrangement?.sections ?? [];
    const playable = (section: { id: string }) => !referenceMode || downbeats.has(section.id);
    const jump = (id: string) => void control("jump", { section_id: id });
    return <Showtime song={shown.song} runId={state.run_id}
      bypassSectionBpm={state.bypass_section_bpm === true} feed={live.feed}
      reference={referenceMode ? shown.reference ?? null : undefined}
      referenceAtFrame={referenceMode ? live.referenceAtFrame : undefined}
      timingStatus={live.timingUncertain ? "Following the Pi · network timing unverified" : "Following the Pi"}
      staleTimingStatus={live.connected ? "Resyncing · holding last confirmed position" : "Connection to the Pi lost. Reconnecting…"}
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

            <button onClick={exit}>Exit Showtime</button>
          </>} />;
      }} />;
  }
  const available = catalog.filter(song => (song.title + " " + song.artist).toLowerCase().includes(search.trim().toLowerCase()));
  const missing = available.filter(song => !packs.some(pack => pack.manifest.song.id === song.id));
  return <main className="shared-showtime">
    <header>
      <h1>{downloadsPage ? "Practice downloads" : "Showtime"}</h1>
      <AppearanceSelect />
      <button onClick={exit}>{downloadsPage ? "Back to mixer" : "Exit Showtime"}</button>
    </header>
    {live.issue && live.expired && <p>{live.issue}</p>}
    {(!binding || live.expired || downloadsExpired) && <form onSubmit={pair}>
      <label>Studio pairing code <input value={code} inputMode="numeric" maxLength={6} onChange={event => setCode(event.target.value)} /></label>
      <button disabled={busy || !/^\d{6}$/.test(code)}>Pair this device</button>
    </form>}
    {binding && !downloadsPage && !live.expired && <>
      <p role="status">
        {!live.connected ? "Connecting to the Pi…" :
          state?.run_id ? "Loading the current song…" :
          !controller ? "Following only. Enable Can control Showtime in Studio’s Paired phones to use transport." :
          !state?.available ? "Studio must be idle and its audio engine online to start playback." :
          "Waiting for song"}
      </p>
      {controller && !state?.run_id && <section aria-label="Choose a song">
        <label>Search saved songs <input value={search} onChange={event => setSearch(event.target.value)} /></label>
        <label>Song <select aria-label="Song" value={songId} onChange={event => { setSongId(event.target.value); setAccepted(false); }}>
          <option value="">Choose a saved song</option>
          {available.map(song => <option key={song.id} value={song.id}>{song.title}{song.artist ? " · " + song.artist : ""}</option>)}
        </select></label>
        <label>Playback <select aria-label="Playback" value={mode} onChange={event => { setMode(event.target.value as typeof mode); setAccepted(false); }}>
          <option value="band">Live band</option><option value="reference">Reference</option>
        </select></label>
        {mode === "reference" && <label><input type="checkbox" checked={accepted} onChange={event => setAccepted(event.target.checked)} /> Use the retained reference timing map</label>}
        <button disabled={commandBusy || !available.some(song => song.id === songId) || !state?.available ||
            !live.connected || (mode === "reference" && !accepted)}
          onClick={() => void control("play", { mode, song_id: songId, accept_unverified: accepted })}>
          {busy ? "Preparing…" : "Play on Pi"}
        </button>
      </section>}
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
          <button onClick={() => setPractice(pack)}>Practise</button>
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
