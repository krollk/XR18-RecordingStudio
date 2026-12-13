import {
  Component,
  lazy,
  Suspense,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import {
  Link,
  NavLink,
  Navigate,
  Route,
  Routes,
  useNavigate,
  useLocation,
  useSearchParams,
} from "react-router-dom";
import {
  AudioLines,
  Disc3,
  FolderOpen,
  Users,
  SlidersHorizontal,
  Settings,
  Play,
  Pause,
  Square,
  Radio,
  ArrowLeft,
  RefreshCw,
  Download,
  Plus,
  Trash2,
  Pencil,
  Star,
  Repeat2,
  Flag,
  Search,
  X,
  Menu,
  Activity,
  Music2,
  Power,
} from "lucide-react";
import { useApp } from "./store";
import { Modal, Modal as Dialog } from "./Modal";
import { useToastNotice } from "./Feedback";
import { api, enc, file, time } from "./api";
import { InputHardware } from "./InputHardware";
import { SoundcheckDesk } from "./SoundcheckDesk";
import { AppearanceSelect, AppearanceSwitch, StudioLayoutSelect } from "./Appearance";
import { HealthPanel } from "./HealthPanel";
import { UsbAudioCheck } from "./UsbAudioCheck";
import "./appliance-warning.css";
import { headroom } from "./recording-headroom";
import { LibraryTools } from "./LibraryTools";
import { AppliancePanel } from "./AppliancePanel";
import { PiPowerDialog } from "./PiPowerDialog";
import { OpenAISettings } from "./OpenAISettings";
import { Shows } from "./Shows";
import { TakeNotes } from "./TakeNotes";
import { BackupsPanel, BackupNotice } from "./BackupsPanel";
import { ConflictDialog, SavedDraft } from "./EditHistory";
import { RoomControl } from "./RoomControl";
import { MemberProfiles } from "./MemberProfiles";
import { Meter } from "./DeskControls";
import type { Annotations, Loop, Mix, Peaks, Selection, Take } from "./types";

const Songs = lazy(() =>
  import("./Songs").then((module) => ({ default: module.Songs })),
);

class SongsErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;

    return (
      <div className="empty">
        <div role="alert">
          <h2>Couldn’t open Songs</h2>
          <p>Reload Studio to try again.</p>
        </div>
        <button type="button" className="primary" onClick={() => window.location.reload()}>
          Reload Studio
        </button>
      </div>
    );
  }
}
const pages = [
  ["/record", "Record", Disc3],
  ["/soundcheck", "Soundcheck", AudioLines],
  ["/room", "Room Control", SlidersHorizontal],
  ["/library", "Library", FolderOpen],
  ["/members", "Member profiles", Users],
  ["/shows", "Shows", Flag],
  ["/songs", "Songs", Music2],
  ["/setup", "Setup", Settings],
] as const;
function useTake() {
  const { prefs, status, setError, reloadVersion, connected } = useApp();
  const [take, setTake] = useState<Take | null>(null);
  const [loading, setLoading] = useState(false);
  const selection = prefs.selection;
  const key = selection?.session + "/" + selection?.take;
  useEffect(() => {
    setTake(null);
  }, [key]);
  useEffect(() => {
    let current = true;
    setLoading(false);
    if (
      selection?.take &&
      status &&
      ["idle", "playing", "paused"].includes(status.state)
    ) {
      setLoading(true);
      api<Take>(`takes/${enc(selection.session)}/${enc(selection.take)}`)
        .then((t) => {
          if (current) {
            setTake(t);
            setError("");
          }
        })
        .catch((e) => {
          if (current) {
            setTake(null);
            setError(e.message);
          }
        })
        .finally(() => {
          if (current) setLoading(false);
        });
    }
    return () => {
      current = false;
    };
  }, [
    key,
    reloadVersion,
    connected,
    status?.render.state,
    status?.library_change?.at,
    status?.loaded?.take,
    status?.loaded?.session,
    status?.state === "idle",
  ]);
  return [take, setTake, loading] as const;
}
function Empty() {
  return (
    <div className="empty">
      <FolderOpen size={38} />
      <h2>Select a take to get started</h2>
      <p>Choose a recording from your Library.</p>
      <NavLink className="button primary" to="/library">
        Open Library
      </NavLink>
    </div>
  );
}
function NetworkFacts() {
  const { status, connected } = useApp();
  const info = status?.appliance, desk = status?.console, age = desk?.last_read_age_ms;
  const ageText = age == null ? "no verified read" : (age / 1000).toFixed(1) + " s ago";
  return <>
    <dt>Network link</dt>
    <dd>{connected && info?.links?.length ? info.links.map(l =>
      <div key={l.interface}>{l.interface} · {l.carrier == null ? "unknown" : l.carrier ? "connected" : "no carrier"}</div>
    ) : "Unverified"}</dd>
    <dt>Pi address</dt>
    <dd>{connected && info?.network?.length ? info.network.map(n =>
      <div key={n.interface+n.address}>{n.interface} · {n.address}</div>
    ) : "Check the router’s client list"}</dd>
    <dt>HTTPS</dt>
    <dd>{location.protocol === "https:" ? "Secure page" : "HTTP only"}</dd>
    <dt>Mixer read</dt>
    <dd>{connected ? (desk?.device || "Unknown desk") + " · " + ageText : "Unverified"}</dd>
    {!!desk?.retry_seconds && connected && <><dt>Retry</dt><dd>In {desk.retry_seconds} s</dd></>}
    <dt>Offline help</dt>
    <dd>Join the mixer LAN. Open <a href="/recovery/">Recovery</a> or use the desk directly.</dd>
  </>;
}

export function App() {
  const { status: s, connected, busy, run } = useApp();
  useToastNotice(s?.error, "error");
  useToastNotice(s?.storage_error, "error");
  useToastNotice(s?.soundcheck.error, "error");
  useToastNotice(!connected && s
    ? "Connection interrupted. The Pi keeps its current transport state. Controls reconnect automatically."
    : undefined, "warning");
  const { pathname } = useLocation();
  const screenPath = pathname.startsWith("/songs/") ? "/songs" : pathname;
  const [screensOpen, setScreensOpen] = useState(false);
  const [statusOpen, setStatusOpen] = useState(false);
  const [powerOpen, setPowerOpen] = useState(false);
  const currentScreen =
    pages.find(([url]) => url === screenPath)?.[1] || "Record";
  const systemAttention =
    !connected ||
    !s?.engine_online ||
    s?.state === "reconciling" ||
    !!s?.capture_interrupted ||
    !!s?.error ||
    !!s?.soundcheck.recovery_required ||
    !!s?.soundcheck.error ||
    !!s?.storage_error ||
    (s?.console.status || s?.console.state) !== "online";
  const writer = connected && s && headroom(s, 0);
  const systemLabel = !connected
    ? "Reconnecting…"
    : !s?.engine_online
      ? "Engine offline"
      : systemAttention
        ? "Check system"
        : "System ready";
  const previousScreen = useRef(screenPath);
  useEffect(() => {
    document.title = `${currentScreen} · XR18 Studio`;
    if (previousScreen.current !== screenPath) {
      window.scrollTo(0, 0);
      document.getElementById("main-content")?.focus({ preventScroll: true });
      previousScreen.current = screenPath;
    }
  }, [screenPath, currentScreen]);
  const active = s?.soundcheck.active || s?.stereo_return_active || s?.soundcheck.recovery_required;
  return (
    <div className="app">
      <a
        className="skip-link"
        href="#main-content"
        onClick={(e) => {
          e.preventDefault();
          document.getElementById("main-content")?.focus();
        }}
      >
        Skip to screen controls
      </a>
      <aside className="sidebar">
        <Link className="brand" to="/record">
          <AudioLines />
          <span>
            XR18 <b>STUDIO</b>
            <small>RECORD · REFINE · PERFORM</small>
          </span>
        </Link>
        <nav aria-label="Studio screens">
          {pages.map(([url, name, Icon]) => (
            <NavLink key={url} to={url} title={name}>
              <Icon size={19} />
              <span>{name}</span>
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <span className={connected ? "dot online" : "dot"} />
          {connected ? "Recorder connected" : "Reconnecting…"}
          <small>LOCAL RECORDING SYSTEM</small>
        </div>
      </aside>
      <div className="workspace">
        <header className="topbar">
          <button
            className="screen-menu"
            aria-label="Open screen menu"
            aria-expanded={screensOpen}
            onClick={() => setScreensOpen(true)}
          >
            <Menu size={20} />
            <span>{currentScreen}</span>
          </button>
          <div className={"mode " + (active ? "virtual" : "")}>
            <Radio size={16} />
            {active
              ? s?.soundcheck.recovery_required || s?.routing.mode === "unknown"
                ? "SOUNDCHECK · ROUTING UNVERIFIED"
                : s?.stereo_return_active
                  ? s?.playback_mode === "stereo"
                    ? "STEREO PLAYBACK · MAIN LR"
                    : "MIX AUDITION · MAIN LR"
                  : "VIRTUAL SOUNDCHECK"
              : s?.routing.mode === "recording"
                ? "LIVE INPUTS"
                : "ROUTING " + (s?.routing.mode || "UNKNOWN").toUpperCase()}
          </div>
          <AppearanceSwitch />
          <button
            className={`system-status ${systemAttention ? "status-warning" : ""}`}
            aria-label={`System status: ${systemLabel}`}
            onClick={() => setStatusOpen(true)}
          >
            <Activity size={18} />
            <span>{systemLabel}</span>
          </button>
          <button
            className="return-live"
            disabled={
              !connected ||
              !!busy ||
              !s?.soundcheck.return_available ||
              !["idle", "playing", "paused"].includes(s.state)
            }
            onClick={() => run("return-live")}
          >
            <ArrowLeft size={16} />
            Return Live
          </button>
          <button
            type="button"
            className="pi-power-button"
            aria-label="Pi power"
            disabled={s?.state === "reconciling" || s?.state === "starting"}
            title="Pi power"
            aria-haspopup="dialog"
            onClick={() => setPowerOpen(true)}
          >
            <Power size={19} aria-hidden="true" />
          </button>
        </header>
        <main id="main-content" tabIndex={-1}>
          {writer && writer.warning && (
            <section className="appliance-warning" role="alert">
              Recording under pressure. Check queue, disk sync and audio overruns in Recording.
              Keep the Pi powered and the drive connected.
            </section>
          )}
          {s?.state === "reconciling" ? (
            <section className="appliance-warning" role="alert">
              <strong>Recording status unknown</strong>
              <p>The engine may still be writing. Keep the drive connected and the Pi powered.
                Retry Stop to finish and check for recoverable audio.</p>
            </section>
          ) : (s?.capture_interrupted || s?.recovery_pending) && (
            <section className="appliance-warning" role="alert">
              <strong>Recording interrupted</strong>
              <p>{s.recovery_pending ? "A previous take needs a rescan. Keep the drive attached."
                : "Check the available audio before starting a new take."}</p>
              <NavLink to="/library?section=recovery">Inspect recording recovery</NavLink>
            </section>
          )}
          {(s?.soundcheck.recovery_required || s?.soundcheck.active) && (
            <section className="appliance-warning" role={s.soundcheck.recovery_required ? "alert" : "status"}>
              <strong>{s.soundcheck.recovery_required ? "Live routing unverified" : "USB soundcheck is active"}</strong>
              {s.soundcheck.error && <p>{s.soundcheck.error}</p>}
              <p>Stop leaves soundcheck routing in place. Check the intended XR18 in X AIR.
                Verify channel and Aux sources against the live patch before performing.</p>
              {s.soundcheck.return_available ? (
                <button disabled={!connected || !!busy || !["idle", "playing", "paused"].includes(s.state)}
                  onClick={() => run("return-live")}>Return Live and verify inputs</button>
              ) : <p>Automatic return unavailable. Restore the saved live patch directly on the mixer.</p>}
            </section>
          )}
          <BackupNotice />
          <Routes>
            <Route path="/record" element={<Record />} />
            <Route path="/soundcheck" element={<Soundcheck />} />
            <Route path="/library" element={<Library />} />
            <Route path="/members" element={<MemberProfiles />} />
            <Route path="/shows" element={<Shows />} />
            <Route
              path="/songs/*"
              element={
                <SongsErrorBoundary>
                  <Suspense fallback={<p role="status">Opening Songs…</p>}>
                    <Songs />
                  </Suspense>
                </SongsErrorBoundary>
              }
            />
            <Route path="/mix" element={<Navigate to="/room" replace />} />
            <Route path="/room" element={<RoomControl />} />
            <Route path="/setup" element={<Setup onOpenPower={() => setPowerOpen(true)} />} />
            <Route path="*" element={<Navigate to="/record" replace />} />
          </Routes>
        </main>
        <Transport />
      </div>
      {screensOpen && (
        <Modal title="Studio screens" onClose={() => setScreensOpen(false)}>
          <nav className="screen-menu-list" aria-label="Choose workspace">
            {pages.map(([url, name, Icon]) => (
              <NavLink key={url} to={url} onClick={() => setScreensOpen(false)}>
                <Icon size={22} />
                <span>{name}</span>
                {screenPath === url && <small>Current screen</small>}
              </NavLink>
            ))}
          </nav>
          <AppearanceSelect />
        </Modal>
      )}
      {powerOpen && <PiPowerDialog onClose={() => setPowerOpen(false)} />}
      {statusOpen && (
        <Modal title="System status" onClose={() => setStatusOpen(false)}>
          <dl className="status-facts">
            <dt>Recorder connection</dt>
            <dd>
              {connected
                ? "Connected"
                : "Reconnecting — transport continues on the Pi"}
            </dd>
            <NetworkFacts />
            <dt>Console connection</dt>
            <dd>{connected ? s?.console.state || s?.console.status || "Checking…" : "Unverified"}</dd>
            <dt>Input routing</dt>
            <dd>{!connected ? "Unverified" : s?.routing.mode || "Unknown"}</dd>
            {s?.error && <><dt>Recorder issue</dt><dd>{s.error}</dd></>}
            {s?.soundcheck.error && <><dt>Soundcheck issue</dt><dd>{s.soundcheck.error}</dd></>}
            {s?.backups?.path && !s.backups.available && <>
              <dt>Backup storage</dt>
              <dd>
                {s.backups.message}{" "}
                <NavLink to="/setup?section=storage" onClick={() => setStatusOpen(false)}>
                  Check backup settings
                </NavLink>
              </dd>
            </>}
            <dt>Audio format</dt>
            <dd>
              {s?.sample_rate
                ? `${s.sample_rate / 1000} kHz · 24-bit`
                : "Checking…"}
            </dd>
            <dt>Audio source</dt>
            <dd>
              {s?.engine.simulated ? "Synthetic audio simulator" : "XR18 USB"}
            </dd>
          </dl>
          <HealthPanel />
          <p><a href="/recovery/#diagnostics" target="_blank" rel="noopener noreferrer">Boot history and diagnostics</a></p>
          <NavLink
            className="button"
            to="/setup"
            onClick={() => setStatusOpen(false)}
          >
            Open Setup
          </NavLink>
        </Modal>
      )}
      <ConflictDialog />
    </div>
  );
}
function Title({
  eyebrow,
  title,
  children,
}: {
  eyebrow: string;
  title: string;
  children?: React.ReactNode;
}) {
  return (
    <div className="page-title">
      <div>
        <span className="eyebrow">{eyebrow}</span>
        <h1>{title}</h1>
      </div>
      <div className="actions">{children}</div>
    </div>
  );
}
function Transport() {
  const footer = useRef<HTMLElement>(null);
  useEffect(() => {
    const el = footer.current;
    if (!el) return;
    const observer = new ResizeObserver(() =>
      document.documentElement.style.setProperty(
        "--transport-height",
        `${el.getBoundingClientRect().height}px`,
      ),
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  const navigate = useNavigate();
  const screen = useLocation().pathname;
  const hasPlaybackDesk = ["/room", "/soundcheck", "/songs"].includes(screen) || screen.startsWith("/songs/");
  const {
    status: s,
    prefs,
    busy,
    connected,
    run,
    activityLabel,
    operationTarget,
  } = useApp();
  const running = s?.state === "playing",
    paused = s?.state === "paused";
  const recording = s?.state === "recording";
  const exporting = s?.state === "exporting";
  const songPlaying = s?.state === "songs";
  const transportTake =
    (exporting ? s.room_export : null) ||
    (busy ? operationTarget : null) ||
    s?.armed ||
    s?.active ||
    (running || paused ? s?.loaded : prefs.selection);
  return (
    <footer
      ref={footer}
      className={"transport " + (recording ? "recording" : "")}
    >
      <div className="transport-label">
        <span className="eyebrow">{songPlaying && s?.songs?.reference ? 'Reference playback' : activityLabel}</span>
        <strong>
          {songPlaying
            ? s.songs?.title || "Song playback"
            : transportTake?.take || "No take selected"}
        </strong>
        <small>
          {songPlaying
            ? s.songs?.reference ? "Reference + mapped click · USB 17/18" : "Click + cues · USB 17/18"
            : transportTake?.session ||
              prefs.selection?.session ||
              "Choose a session in Library"}
        </small>
      </div>
      {(running || paused || recording || exporting || songPlaying) && (
        <div className="transport-time">
          {time(
            exporting
              ? s.room_export?.section
                ? ((s.room_export.section.end - s.room_export.section.start) *
                    (s.room_export.frames || 0)) /
                  Math.max(1, s.room_export.total_frames || 1)
                : 0
              : songPlaying && s?.songs?.reference ? (s.engine.reference_frame || 0) / s.sample_rate : s?.engine.seconds,
          )}
        </div>
      )}
      <div className="actions">
        {s?.state === "reconciling" && (
          <button className="danger" disabled={!connected || !!busy} onClick={() => run("stop")}>
            <Square size={17} /> Retry Stop
          </button>
        )}
        {songPlaying && s?.songs?.reference && <button
          className="reference-transport-pause"
          disabled={!connected || !!busy}
          onClick={()=>run('songs',{action:s.engine.mode==='paused'?'reference-resume':'reference-pause',run_id:s.songs?.run_id})}>
          {s.engine.mode==='paused'?<Play size={18}/>:<Pause size={18}/>}
          {s.engine.mode==='paused'?'Resume':'Pause'}
        </button>}
        {exporting && (
          <button
            disabled={!connected || !!busy}
            onClick={() =>
              run("room-export", { action: "cancel", id: s.room_export?.id })
            }
          >
            <Square size={17} />
            Cancel export
          </button>
        )}
        {(running ||
          paused ||
          (!hasPlaybackDesk &&
            s?.state === "idle" &&
            prefs.selection?.take)) && (
          <button
            disabled={
              !connected ||
              !!busy ||
              (!running &&
                !paused &&
                (!prefs.selection?.take || s?.state !== "idle"))
            }
            onClick={() =>
              running
                ? run("pause")
                : paused
                  ? run("play")
                  : navigate("/soundcheck", { state: { review: Date.now() } })
            }
          >
            {running ? <Pause size={18} /> : <Play size={18} />}{" "}
            {running ? "Pause" : paused ? "Resume" : "Open Soundcheck"}
          </button>
        )}
        {s &&
          ["armed", "playing", "paused", "recording", "songs"].includes(
            s.state,
          ) && (
            <button
              disabled={
                !connected ||
                !!busy ||
                !s ||
                !["armed", "playing", "paused", "recording", "songs"].includes(
                  s.state,
                )
              }
              onClick={() =>
                run(
                  "stop",
                  songPlaying || s.active?.song_run_id
                    ? { run_id: s.songs?.run_id }
                    : {},
                )
              }
            >
              <Square size={17} />
              {s.state === "armed" ? "Disarm" : "Stop"}
            </button>
          )}
      </div>
      <div className="transport-end">
        <span>{s?.engine.xruns || 0} audio overruns</span>
        <small>
          {s?.engine.simulated ? "SIMULATED AUDIO" : "XR18 USB · 24 BIT"}
        </small>
      </div>
    </footer>
  );
}
type RoutingChange = { path: string; before: number; after: number };
type RoutingPreview = { token: string | null; device: string | null; changes: RoutingChange[] };

function describeRouting({ path, before, after }: RoutingChange) {
  const parts = path.split("/");
  const field = parts.at(-1);
  const selector = field === "rtnsw";
  const target = parts[1] === "routing"
    ? "USB send " + Number(parts[3])
    : parts[1] === "ch" ? "Channel " + Number(parts[2]) : "Aux 17/18";
  const label = selector ? "input selector" : field === "insrc" ? "live source"
    : field === "rtnsrc" ? "USB return source" : field === "pos" ? "tap point" : "source";
  const value = (n: number) => {
    if (selector) return n ? "USB" : "live";
    if (field === "pos") return n === 0 ? "analog" : "position " + n;
    if (parts[1] === "rtn") return "USB " + (n * 2 + 1) + "/" + (n * 2 + 2);
    if (field === "rtnsrc") return "USB " + (n + 1);
    return n < 18 ? "input " + (n + 1) : "source code " + n;
  };
  return target + " " + label + " · " + value(before) + " → " + value(after);
}

function Record() {
  const [selectedOnly, setSelectedOnly] = useState(false);
  const [nameEditor, setNameEditor] = useState<{
    input: number;
    name: string;
  } | null>(null);
  const { status: s, prefs, setPrefs, busy, connected, run } = useApp();
  const [recordClick, setRecordClick] = useState(false);
  const songAvailable =
    s?.state === "songs" && !s.songs?.capture && !s.songs?.preview;
  const armed = !!s?.armed;
  const clickMode =
    !!s?.armed?.song_run_id ||
    !!s?.active?.song_run_id ||
    (recordClick && songAvailable);
  const frozen =
    !connected ||
    !!busy ||
    (s?.state !== "idle" && !(songAvailable && clickMode && !armed));
  const names = new Map(s?.mixer.channels.map((c) => [c.input, c.name]));
  const selectedInputs = clickMode
    ? [...new Set([...prefs.inputs, 17, 18])].sort((a, b) => a - b)
    : prefs.inputs;
  const inputName = (input: number) =>
    clickMode && input >= 17
      ? `Click + cues ${input === 17 ? "L" : "R"}`
      : prefs.names[input] || names.get(input) || `Input ${input}`;
  const channels = selectedInputs.map((input) => ({
    input,
    name: inputName(input),
  }));
  const [approval, setApproval] = useState<{
    preview: RoutingPreview;
    request: Record<string, unknown>;
  } | null>(null);
  useEffect(() => {
    if (!connected || s?.state !== "idle") setApproval(null);
  }, [connected, s?.state]);
  async function arm(mode: string) {
    const request = {
      ...prefs.selection, mode, channels, record_click: clickMode,
      run_id: clickMode ? s?.songs?.run_id : undefined,
    };
    if (clickMode) return run("arm", request);
    const preview = await run<RoutingPreview>("prepare-arm", request);
    if (!preview) return;
    if (preview.token || preview.changes.length) {
      setApproval({ preview, request });
      return;
    }
    return run("arm", request);
  }
  const destination = s?.active || s?.armed;
  const estimate = connected && s ? headroom(s, selectedInputs.length) : null;
  return (
    <div className="record-screen">
      {approval && (
        <Modal title="Change custom mixer routing?" onClose={() => setApproval(null)}>
          <p>Arming changes the following sources on <strong>{approval.preview.device}</strong>.
            Check that this is your XR18 and that the changes are safe for the live mix.</p>
          <ul>
            {approval.preview.changes.map((change) => (
              <li key={change.path}>
                {describeRouting(change)}
                <small> ({change.path} · {change.before} → {change.after})</small>
              </li>
            ))}
          </ul>
          <div className="actions">
            <button onClick={() => setApproval(null)}>Cancel</button>
            <button disabled={frozen || !approval.preview.token} onClick={() => {
              setApproval(null);
              run("arm", { ...approval.request, routing_token: approval.preview.token, confirmed: true });
            }}>Apply routing and arm</button>
          </div>
        </Modal>
      )}
      <Title eyebrow="CAPTURE THE PERFORMANCE" title="Recording">
        <NavLink className="button" to="/library">
          <FolderOpen size={17} />
          Choose session
        </NavLink>
      </Title>
      <section className="record-destination">
        <div>
          <span className="eyebrow">
            {s?.state === "finalising"
              ? "Saving take…"
              : s?.state === "recording"
                ? "RECORDING"
                : armed
                  ? "ARMED · READY TO START"
                  : "Recording destination"}
          </span>
          <h2>
            {(destination || prefs.selection)?.session ||
              "Choose a session in Library"}
          </h2>
          <p>
            {destination
              ? `${destination.take} · ${s?.armed?.mode === "overwrite" ? "Overwrite existing audio" : s?.state === "recording" ? "Recording" : "New take"} · ${destination.channels.length} inputs`
              : `${selectedInputs.length} inputs selected · ${s?.sample_rate ? s.sample_rate / 1000 : 48} kHz / 24-bit`}
          </p>
          <p>{estimate?.minutes == null ? "Recording time unavailable"
            : "About " + estimate.minutes + " min left after reserve"}</p>
          {connected && s?.capture_protected && (
            <p className="hint">
              Studio downloads share 1 MiB/s. Save song edits after Stop or Disarm.
              Wait until then to copy files over Windows sharing.
            </p>
          )}
          {estimate?.live && <p>
            Peak queue {estimate.peak != null && estimate.capacity ? estimate.peak + "/" + estimate.capacity : "unknown"} blocks
            {" / "}Longest disk sync {estimate.sync == null ? "unknown" : Math.ceil(estimate.sync) + " ms"}
            {" / "}{s?.engine.xruns} audio overruns
          </p>}
          {s?.state === "idle" && !prefs.selection?.take && (
            <small>
              {!channels.length
                ? "Select at least one input below."
                : prefs.selection?.take
                  ? `Replace existing audio: ${prefs.selection.take}`
                  : "Arm new prepares the next numbered take."}
            </small>
          )}
          {armed && (
            <small>
              Destination and inputs are locked. Disarm to make changes.
            </small>
          )}
        </div>
        <div className="actions">
          {!armed && s?.state !== "recording" && (
            <>
              <button
                className="primary"
                disabled={
                  !connected ||
                  frozen ||
                  !prefs.selection?.session ||
                  !channels.length
                }
                onClick={() => arm("new")}
              >
                <Plus size={17} />
                Arm new
              </button>
              <button
                disabled={
                  !connected ||
                  frozen ||
                  !prefs.selection?.take ||
                  !channels.length
                }
                className="overwrite-button"
                onClick={() => arm("overwrite")}
              >
                <span>Replace take</span>
                <strong>{prefs.selection?.take || "Choose a take"}</strong>
              </button>
            </>
          )}
          {armed && (
            <>
              <button
                disabled={!!busy || !armed}
                onClick={() =>
                  run("disarm", clickMode ? { run_id: s?.songs?.run_id } : {})
                }
              >
                Disarm
              </button>
              <button
                className="record-button"
                disabled={!connected || !!busy || !armed}
                onClick={() =>
                  run("start", clickMode ? { run_id: s?.songs?.run_id } : {})
                }
              >
                <Disc3 size={17} />
                {s?.armed?.mode === "overwrite"
                  ? "Start overwrite"
                  : "Start recording"}
              </button>
            </>
          )}
          {s?.state === "recording" && (
            <button
              className="record-button"
              disabled={!connected || !!busy}
              onClick={() =>
                run("stop", clickMode ? { run_id: s?.songs?.run_id } : {})
              }
            >
              <Square size={17} />
              Stop & save
            </button>
          )}
        </div>
      </section>
      <div className="record-readiness">
        {s?.state === "idle" && (
          <p>
            To record the count-in and whole song, select your session and
            inputs here, then open <NavLink to="/songs">Songs</NavLink> and
            choose <strong>Record song from beginning</strong>. No need to arm
            first.
          </p>
        )}
        <label className="toggle">
          <input
            type="checkbox"
            checked={clickMode}
            disabled={!songAvailable || armed || !!busy}
            onChange={(e) => setRecordClick(e.target.checked)}
          />
          Record active song click + cues on 17/18
        </label>
        <p>
          {clickMode
            ? "Tracks 17/18 record the click and spoken cues instead of the physical Aux inputs. Arm, then Start recording; the song keeps its current position. Stop & save ends both."
            : "Choose a session, start playback in Songs, then enable this option to record its click. Without it, 17/18 remain physical Aux inputs."}
        </p>
        <p>
          {songAvailable
            ? armed
              ? "Ready to record the playing song. Live input meters begin when recording starts. Disarm keeps the click playing."
              : clickMode
                ? "Ready to arm the playing song."
                : "Enable click recording to arm while the song plays."
            : s?.state === "idle"
              ? "Select inputs, then Arm to check their meters. Start recording creates the audio files."
              : s?.state === "armed"
                ? "Check the input meters. The destination and inputs are locked until you disarm."
                : "Recording runs on the Pi even if this browser disconnects."}
        </p>
        {s?.appliance?.clock?.available &&
          s.appliance.clock.source === "unverified" && (
            <p className="notice">
              Check the Pi's clock before recording offline.{" "}
              <NavLink to="/setup?section=system">
                Check date &amp; time
              </NavLink>
            </p>
          )}
      </div>
      <HealthPanel inputs={selectedInputs.length} />
      <div className="section-heading">
        <h2>
          Inputs <span>01—18</span>
        </h2>
        <details className="input-tools">
          <summary>Input tools</summary>
          <div className="actions">
            {" "}
            <button
              disabled={frozen}
              onClick={() =>
                setPrefs((p) => ({
                  ...p,
                  inputs:
                    p.inputs.length === 18
                      ? []
                      : Array.from({ length: 18 }, (_, i) => i + 1),
                }))
              }
            >
              {prefs.inputs.length === 18 ? "Deselect all" : "Select all"}
            </button>{" "}
            <button
              disabled={frozen || s?.state !== "idle"}
              onClick={async () => {
                const result = await run("refresh-names");
                if (result)
                  setPrefs((p) => ({
                    ...p,
                    names: Object.fromEntries(
                      result.mixer.channels.map((c) => [c.input, c.name]),
                    ),
                  }));
              }}
            >
              <RefreshCw size={16} />
              Sync names
            </button>
          </div>
          <label className="toggle input-filter">
            <input
              type="checkbox"
              checked={selectedOnly}
              onChange={(e) => setSelectedOnly(e.target.checked)}
            />
            Show selected inputs only ({selectedInputs.length})
          </label>
        </details>
      </div>
      <div className="input-bank">
        {selectedOnly && !selectedInputs.length && (
          <p className="empty compact">
            No inputs selected.{" "}
            <button onClick={() => setSelectedOnly(false)}>
              Show all inputs
            </button>
          </p>
        )}
        {Array.from({ length: 18 }, (_, i) => i + 1)
          .filter((n) => !selectedOnly || selectedInputs.includes(n))
          .map((n) => (
            <div
              className={
                "channel-strip " +
                (selectedInputs.includes(n) ? "selected" : "")
              }
              key={n}
            >
              <label className="strip-top record-input-choice">
                <b>{String(n).padStart(2, "0")}</b>
                <input
                  type="checkbox"
                  aria-label={`Record input ${n}`}
                  disabled={frozen || (clickMode && n >= 17)}
                  checked={selectedInputs.includes(n)}
                  onChange={(e) =>
                    setPrefs((p) => ({
                      ...p,
                      inputs: e.target.checked
                        ? [...p.inputs, n].sort((a, b) => a - b)
                        : p.inputs.filter((x) => x !== n),
                    }))
                  }
                />
                <span className="record-input-name" title={inputName(n)}>
                  {inputName(n)}
                </span>
              </label>
              <div className="record-meter">
                <div className="record-meter-scale" aria-hidden="true">
                  {[0, -12, -24, -36, -48, -60].map((db) => (
                    <span key={db}>{db}</span>
                  ))}
                </div>
                <Meter
                  level={s?.engine.meters?.[n - 1] || 0}
                  peak={s?.engine.peak_hold?.[n - 1] || 0}
                  label={`Input ${n} level`}
                />
              </div>
              <small
                className={
                  (s?.engine.clipped_samples?.[n - 1] || 0) > 0
                    ? "clip-alert"
                    : "peak-readout"
                }
              >
                <span>Peak</span>
                <strong>
                  {s?.engine.peak_hold?.[n - 1]
                    ? (20 * Math.log10(s.engine.peak_hold[n - 1])).toFixed(1) +
                      ""
                    : "—"}
                </strong>
                <span>
                  {(s?.engine.clipped_samples?.[n - 1] || 0) > 0
                    ? "CLIP"
                    : "dBFS"}
                </span>
              </small>
              <button
                className="edit-input-name"
                disabled={frozen || (clickMode && n >= 17)}
                aria-label={`Edit input ${n} name`}
                onClick={() =>
                  setNameEditor({
                    input: n,
                    name: prefs.names[n] || names.get(n) || `Input ${n}`,
                  })
                }
              >
                <Pencil size={14} />
                Name
              </button>
              <small className="record-input-state">
                {selectedInputs.includes(n)
                  ? s?.state === "recording"
                    ? "Recording"
                    : armed
                      ? "Armed"
                      : "Selected"
                  : "Not selected"}
              </small>
              {n <= 16 && <InputHardware channel={n} compact />}
            </div>
          ))}
      </div>
      {nameEditor && (
        <Modal
          title={`Input ${nameEditor.input} name`}
          onClose={() => setNameEditor(null)}
        >
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (!frozen) {
                setPrefs((p) => ({
                  ...p,
                  names: { ...p.names, [nameEditor.input]: nameEditor.name },
                }));
                setNameEditor(null);
              }
            }}
          >
            <label>
              Input name
              <input
                autoFocus
                maxLength={80}
                value={nameEditor.name}
                onChange={(e) =>
                  setNameEditor({ ...nameEditor, name: e.target.value })
                }
              />
            </label>
            <div className="actions">
              <button className="primary" disabled={frozen}>
                Save name
              </button>
              <button type="button" onClick={() => setNameEditor(null)}>
                Cancel
              </button>
            </div>
          </form>
        </Modal>
      )}
      <p className="hint record-help-bottom">
        Arm prepares the destination and switches to recording inputs. Start
        creates the audio files. Input meters become active when armed.
      </p>
    </div>
  );
}
function Library() {
  const location = useLocation();
  const [tab, setTab] = useState<"folders" | "find" | "recovery">("folders");
  useEffect(() => {
    if (new URLSearchParams(location.search).get("section") === "recovery") setTab("recovery");
  }, [location.key]);
  const {
    prefs,
    setPrefs,
    status: s,
    connected,
    busy,
    run,
    setError,
    reloadEdits,
    finalizing,
    operationTarget,
  } = useApp();
  const navigate = useNavigate();
  const [sessions, setSessions] = useState<string[]>([]),
    [takes, setTakes] = useState<Take[]>([]),
    [query, setQuery] = useState(""),
    [sessionQuery, setSessionQuery] = useState(""),
    [sort, setSort] = useState("name"),
    [revision, setRevision] = useState(0),
    [modal, setModal] = useState<{
      kind: string;
      take?: string;
      token?: string;
      count?: number;
    } | null>(null),
    [name, setName] = useState("");
  const [detail, setDetail, detailLoading] = useTake();
  const [sessionsLoading, setSessionsLoading] = useState(true);
  const [takesLoading, setTakesLoading] = useState(false);
  const selection = prefs.selection;
  const session = selection?.session || "";
  const [step, setStep] = useState<"sessions" | "takes" | "detail">(() =>
    session ? "takes" : "sessions",
  );
  function selectTake(t: Take) {
    setPrefs((p) => ({ ...p, selection: { session, take: t.take } }));
    setStep("detail");
  }
  const takeState = (t: Take) =>
    finalizing &&
    operationTarget?.session === session &&
    operationTarget.take === t.take
      ? "Saving…"
      : t.status;
  const frozen = !connected || !!busy || s?.state !== "idle";
  useEffect(() => {
    let valid = true;
    setSessionsLoading(true);
    api<{ sessions: string[] }>("sessions")
      .then((r) => {
        if (valid) setSessions(r.sessions);
      })
      .catch((e) => {
        if (valid) setError(e.message);
      })
      .finally(() => {
        if (valid) setSessionsLoading(false);
      });
    return () => {
      valid = false;
    };
  }, [revision, s?.library_change?.at, s?.loaded?.take]);
  useEffect(() => {
    let valid = true;
    setTakes([]);
    setTakesLoading(!!session && !selection?.pending);
    if (session && !selection?.pending)
      api<{ takes: Take[] }>(`sessions/${enc(session)}/takes`)
        .then((r) => {
          if (valid) setTakes(r.takes);
        })
        .catch((e) => {
          if (valid) setError(e.message);
        })
        .finally(() => {
          if (valid) setTakesLoading(false);
        });
    return () => {
      valid = false;
    };
  }, [session, revision, s?.library_change?.at, s?.loaded?.take]);
  async function remove(take?: string) {
    const r = await run<{ token: string; take_count?: number }>(
      "prepare-delete",
      { session, take },
    );
    if (r)
      setModal({ kind: "delete", take, token: r.token, count: r.take_count });
  }
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!modal) return;
    if (modal.kind === "new") {
      setPrefs((p) => ({
        ...p,
        selection: { session: name, take: "", pending: true },
      }));
      setModal(null);
      navigate("/record");
      return;
    }
    const r = await run(
      modal.kind === "delete" ? "delete" : "rename",
      modal.kind === "delete"
        ? { session, take: modal.take, token: modal.token, confirmed: true }
        : { session, take: modal.take, name },
    );
    if (r) {
      setModal(null);
      setRevision((x) => x + 1);
      if (modal.kind === "rename")
        setPrefs((p) => ({
          ...p,
          selection: modal.take
            ? { session, take: name }
            : { session: name, take: p.selection?.take || "" },
        }));
      else
        setPrefs((p) => ({
          ...p,
          selection: modal.take ? { session, take: "" } : null,
        }));
    }
  }
  const list = takes
    .filter((t) => t.take.toLowerCase().includes(query.toLowerCase()))
    .sort((a, b) =>
      sort === "duration"
        ? (b.frames / b.sample_rate || 0) - (a.frames / a.sample_rate || 0)
        : sort === "date"
          ? (b.created_at || "").localeCompare(a.created_at || "")
          : a.take.localeCompare(b.take),
    );
  return (
    <>
      <Title eyebrow="YOUR RECORDING ARCHIVE" title="Library">
        <button onClick={() => setRevision((x) => x + 1)}>
          <RefreshCw size={16} />
          Refresh
        </button>
        <button
          className="primary"
          disabled={frozen}
          onClick={() => {
            setName("");
            setModal({ kind: "new" });
          }}
        >
          <Plus size={17} />
          New session
        </button>
      </Title>
      <nav className="workspace-tabs" aria-label="Library views">
        {(
          [
            ["folders", "Sessions & takes"],
            ["find", "Find & playlists"],
            ["recovery", "Trash & recovery"],
          ] as const
        ).map(([id, label]) => (
          <button key={id} aria-pressed={tab === id} onClick={() => setTab(id)}>
            {label}
          </button>
        ))}
      </nav>
      {tab !== "folders" ? (
        <LibraryTools
          mode={tab}
          revision={revision}
          currentSession={session}
          initialQuery={query}
        />
      ) : (
        <div className={`library-layout mobile-step-${step}`}>
          <nav className="mobile-breadcrumb" aria-label="Library selection">
            <button
              aria-current={step === "sessions" ? "step" : undefined}
              onClick={() => setStep("sessions")}
            >
              Sessions
            </button>
            <button
              disabled={!session}
              aria-current={step === "takes" ? "step" : undefined}
              onClick={() => setStep("takes")}
            >
              Takes
            </button>
            <button
              disabled={!selection?.take}
              aria-current={step === "detail" ? "step" : undefined}
              onClick={() => setStep("detail")}
            >
              Details
            </button>
          </nav>
          <section className="session-list">
            <div className="section-heading">
              <h2>Sessions</h2>
              <span>{sessions.length}</span>
            </div>
            <input
              className="session-search"
              aria-label="Find session"
              placeholder="Find session…"
              value={sessionQuery}
              onChange={(e) => setSessionQuery(e.target.value)}
            />
            {sessions
              .filter((x) =>
                x.toLowerCase().includes(sessionQuery.toLowerCase()),
              )
              .map((x) => (
                <button
                  disabled={frozen}
                  aria-pressed={session === x}
                  className={session === x ? "chosen" : ""}
                  key={x}
                  onClick={() => {
                    setQuery("");
                    setStep("takes");
                    setPrefs((p) => ({
                      ...p,
                      selection: { session: x, take: "" },
                    }));
                  }}
                >
                  <FolderOpen size={17} />
                  <span>{x}</span>
                </button>
              ))}
            {sessionQuery &&
              !sessions.some((x) =>
                x.toLowerCase().includes(sessionQuery.toLowerCase()),
              ) && (
                <p className="hint">
                  No matching sessions.{" "}
                  <button onClick={() => setSessionQuery("")}>
                    Clear search
                  </button>
                </p>
              )}
            {!sessions.length && (
              <p className="hint">
                {sessionsLoading
                  ? "Reading sessions…"
                  : "New sessions appear here after the first recording."}
              </p>
            )}
          </section>
          <section className="take-list">
            <div className="section-heading">
              <div>
                <span className="eyebrow">SESSION</span>
                <h2>{session || "Select a session"}</h2>
              </div>
              <div className="actions">
                {session && (
                  <NavLink className="button" to="/record">
                    Record here
                  </NavLink>
                )}
                <details className="management-menu">
                  <summary>Manage session</summary>
                  <div className="actions">
                    <button
                      aria-label="Rename session"
                      title="Rename session"
                      disabled={frozen || !sessions.includes(session)}
                      onClick={() => {
                        setName(session);
                        setModal({ kind: "rename" });
                      }}
                    >
                      <Pencil size={16} />
                    </button>
                    <button
                      aria-label="Delete session"
                      title="Delete session"
                      disabled={frozen || !sessions.includes(session)}
                      onClick={() => remove()}
                    >
                      <Trash2 size={16} />
                    </button>
                  </div>
                </details>
              </div>
            </div>
            <div className="searchbar">
              <select
                aria-label="Search scope"
                value="session"
                onChange={() => setTab("find")}
              >
                <option value="session">This session</option>
                <option value="all">All sessions</option>
              </select>
              <Search size={17} />
              <input
                aria-label="Search takes"
                placeholder="Search takes…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
              {query && (
                <button
                  className="icon"
                  aria-label="Clear take search"
                  onClick={() => setQuery("")}
                >
                  <X size={16} />
                </button>
              )}
              <select
                aria-label="Sort takes"
                value={sort}
                onChange={(e) => setSort(e.target.value)}
              >
                <option value="name">Name</option>
                <option value="date">Newest</option>
                <option value="duration">Longest</option>
              </select>
            </div>
            <div
              className="table-scroll desktop-takes"
              tabIndex={0}
              role="region"
              aria-label="Takes in selected session"
            >
              <table>
                <thead>
                  <tr>
                    <th>Take</th>
                    <th>Duration</th>
                    <th>Tracks</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {list.map((t) => (
                    <tr
                      key={t.take}
                      className={selection?.take === t.take ? "chosen" : ""}
                    >
                      <td>
                        <button
                          aria-pressed={selection?.take === t.take}
                          disabled={frozen || t.status !== "complete"}
                          onClick={() => selectTake(t)}
                        >
                          <AudioLines size={17} />
                          {t.take}
                        </button>
                      </td>
                      <td>{time(t.frames / t.sample_rate)}</td>
                      <td>{t.channels?.length || "—"}</td>
                      <td>
                        <span className="badge">{takeState(t)}</span>
                        {t.status === "uncertain" ? (
                          <button onClick={() => setTab("recovery")}>Review versions</button>
                        ) : t.status !== "complete" && (
                          <button
                            className="icon"
                            aria-label={`Delete incomplete ${t.take}`}
                            disabled={frozen}
                            onClick={() => remove(t.take)}
                          >
                            <Trash2 size={14} />
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="take-cards">
              {list.map((t) => (
                <article
                  className={selection?.take === t.take ? "chosen" : ""}
                  key={t.take}
                >
                  <button
                    disabled={frozen || t.status !== "complete"}
                    aria-pressed={selection?.take === t.take}
                    onClick={() => selectTake(t)}
                  >
                    <AudioLines size={20} />
                    <span>
                      <strong>{t.take}</strong>
                      <small>
                        {time(t.frames / t.sample_rate)} ·{" "}
                        {t.channels?.length || "—"} tracks
                      </small>
                    </span>
                    <span className="badge">{takeState(t)}</span>
                  </button>
                  {t.status !== "complete" && (
                    <NavLink to="/library" onClick={() => setTab("recovery")}>
                      {t.status === "uncertain" ? "Review versions" : "Inspect recovery"}
                    </NavLink>
                  )}
                </article>
              ))}
            </div>
            {!list.length && (
              <div className="empty compact">
                {takesLoading
                  ? "Reading takes…"
                  : query
                    ? "No takes match your search. Clear the search to see all takes."
                    : session
                      ? "No takes in this session yet."
                      : "Choose a session from the left."}
              </div>
            )}
          </section>
          <section className="take-detail">
            {detail ? (
              <>
                <span className="eyebrow">SELECTED TAKE</span>
                <h2>{detail.take}</h2>
                <p>
                  {time(detail.frames / detail.sample_rate)} ·{" "}
                  {detail.channels.length} tracks · {detail.sample_rate / 1000}{" "}
                  kHz
                </p>
                <button
                  className="primary wide"
                  disabled={frozen}
                  onClick={async () => {
                    if (await run("load", selection)) navigate("/soundcheck");
                  }}
                >
                  <AudioLines size={17} />
                  Open in Soundcheck
                </button>
                <NavLink className="button wide" to="/room">
                  Open Room Control &amp; export
                </NavLink>
                <details className="management-menu">
                  <summary>Manage take</summary>
                  <div className="actions">
                    <button
                      disabled={frozen}
                      onClick={() => {
                        setName(detail.take);
                        setModal({ kind: "rename", take: detail.take });
                      }}
                    >
                      <Pencil size={15} />
                      Rename
                    </button>
                    <button
                      disabled={frozen}
                      onClick={() => remove(detail.take)}
                    >
                      <Trash2 size={15} />
                      Move to Trash
                    </button>
                  </div>
                </details>
                <a
                  className="button wide"
                  href={`/api/archive/${enc(session)}/${enc(detail.take)}`}
                >
                  <Download size={16} />
                  Download take archive
                </a>
                <TakeNotes
                  take={detail}
                  disabled={frozen}
                  onChange={(annotations) =>
                    setDetail({ ...detail, annotations })
                  }
                />
                <details className="inline-details">
                  <summary>
                    Individual tracks ({detail.channels.length})
                  </summary>
                  <div className="track-downloads">
                    {detail.channels.map((c) => (
                      <a
                        key={c.input}
                        href={
                          file(
                            session,
                            detail.take,
                            c.filename ||
                              `ch-${String(c.input).padStart(2, "0")}.wav`,
                          ) + "?download=1"
                        }
                      >
                        <span>
                          {c.input}. {c.name}
                        </span>
                        <Download size={14} />
                      </a>
                    ))}
                  </div>
                </details>
              </>
            ) : (
              <div className="empty compact">
                <AudioLines />
                <p>
                  {detailLoading
                    ? "Opening take…"
                    : "Select a take to see its tracks and details."}
                </p>
              </div>
            )}
          </section>
        </div>
      )}
      {modal && (
        <Dialog
          title={
            modal.kind === "new"
              ? "New recording session"
              : modal.kind === "delete"
                ? "Move to Trash?"
                : "Rename folder"
          }
          onClose={() => setModal(null)}
        >
          <form onSubmit={submit}>
            {modal.kind === "delete" ? (
              <p>
                Delete <strong>{modal.take || session}</strong> and all audio
                inside it to Trash? You can restore it from Trash & recovery.
              </p>
            ) : (
              <label>
                Folder name
                <input
                  autoFocus
                  required
                  maxLength={80}
                  pattern="[\w .()\-]+"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </label>
            )}
            {modal.kind === "new" && (
              <p className="hint">
                The folder will be created when recording starts.
              </p>
            )}
            <div className="dialog-actions">
              <button type="button" onClick={() => setModal(null)}>
                Cancel
              </button>
              <button
                disabled={!!busy}
                className={modal.kind === "delete" ? "danger" : "primary"}
              >
                {modal.kind === "delete"
                  ? "Move to Trash"
                  : modal.kind === "new"
                    ? "Use session"
                    : "Rename"}
              </button>
            </div>
          </form>
        </Dialog>
      )}
    </>
  );
}
function Soundcheck() {
  const [take, setTake, loading] = useTake();
  return take ? (
    <SoundcheckDesk key={take.generation} take={take} setTake={setTake} />
  ) : (
    <>
      <Title eyebrow="VIRTUAL SOUNDCHECK" title="Soundcheck" />
      {loading ? (
        <p className="empty" role="status">
          Opening selected take…
        </p>
      ) : (
        <Empty />
      )}
    </>
  );
}
function Setup({ onOpenPower }: { onOpenPower: () => void }) {
  const { status: s, busy, connected, run } = useApp();
  const [ip, setIp] = useState("");
  const [setupParams, setSetupParams] = useSearchParams();
  const share = connected && s?.sharing?.available ? s.sharing : null;
  const requestedView = setupParams.get("section");
  const view =
    requestedView === "storage" ||
    requestedView === "system" ||
    requestedView === "openai"
      ? requestedView
      : "connection";
  return (
    <>
      <Title eyebrow="SYSTEM & CONNECTIONS" title="Setup">
        <AppearanceSelect />
        <StudioLayoutSelect />
      </Title>
      <div className="setup-readiness" role="status">
        <span>
          Audio engine:{" "}
          <strong>{!connected ? "Unverified" : s?.engine_online ? "Ready" : "Unavailable"}</strong>
        </span>
        <span>
          Console:{" "}
          <strong>
            {!connected ? "Unverified" : s?.console.state || s?.console.status || "Checking…"}
          </strong>
        </span>
        <span>
          Recording drive:{" "}
          <strong>
            {!connected ? "Unverified" : s?.storage_error
              ? "Needs attention"
              : s
                ? "Available"
                : "Checking…"}
          </strong>
        </span>
      </div>
      {s?.state !== "idle" && (
        <p className="notice">
          Stop or disarm the transport before connection checks or maintenance.
          Return Live restores input routing before system changes.
        </p>
      )}
      <nav className="workspace-tabs" aria-label="Setup sections">
        {[
          ["connection", "Console & audio"],
          ["storage", "Storage & backups"],
          ["system", "System & recovery"],
          ["openai", "Song lookup"],
        ].map(([id, label]) => (
          <button
            key={id}
            aria-pressed={view === id}
            onClick={() => setSetupParams({ section: id }, { replace: true })}
          >
            {label}
          </button>
        ))}
      </nav>
      <div className="setup-grid">
        <section hidden={view !== "connection"}>
          <span className="eyebrow">MIXER CONNECTION</span>
          <h2>Behringer XR18</h2>
          <dl>
            <NetworkFacts />
            <dt>Mixer address</dt>
            <dd>{!connected ? "Unverified" : s?.mixer.ip || "Not found"}</dd>
            <dt>Console</dt>
            <dd>{!connected ? "Unverified" : s?.console.device || "Not identified"}</dd>
            <dt>Routing</dt>
            <dd>{!connected ? "Unverified" : s?.routing.mode || "Unknown"}</dd>
            <dt>Audio engine</dt>
            <dd>{!connected ? "Unverified" : s?.engine_online ? "Connected" : "Unavailable"}</dd>
          </dl>
          {s?.routing.error && <p className="error-text">{s.routing.error}</p>}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              run("console", { ip: ip || undefined });
            }}
          >
            <label>
              Console IP (optional)
              <input
                placeholder="Find automatically"
                value={ip}
                onChange={(e) => setIp(e.target.value)}
              />
            </label>
            <button disabled={!!busy || s?.state !== "idle"}>
              <RefreshCw size={16} />
              Find / reconnect console
            </button>
          </form>
          <div className="actions">
            <button
              disabled={!!busy || s?.state !== "idle"}
              onClick={() => run("refresh-routing")}
            >
              Verify routing
            </button>
            <button
              disabled={!!busy || s?.state !== "idle"}
              onClick={() => run("routing", { mode: "recording" })}
            >
              Recording inputs
            </button>
          </div>
          {s?.state !== "idle" && (
            <p className="hint">
              Stop the transport to reconnect or change routing. Return Live is
              available in the top bar.
            </p>
          )}
        </section>
        <section hidden={view !== "storage"}>
          <span className="eyebrow">RECORDING DRIVE</span>
          <h2>Storage & sharing</h2>
          <p>{connected && !s?.storage_error && s?.free_bytes != null
            ? (s.free_bytes / 1e9).toFixed(1) + " GB available" : "Free space unverified"}</p>
          <label className="toggle">
            <input
              type="checkbox"
              checked={!!share?.enabled}
              disabled={!!busy || !share || (!share.enabled && share.read_only !== true)}
              onChange={(e) => run("sharing", { enabled: e.target.checked })}
            />
            Enable Windows drive sharing
          </label>
          {share?.active && !share.enabled && (
            <button
              disabled={!!busy}
              onClick={() => run("sharing", { enabled: false })}
            >
              Stop Windows sharing
            </button>
          )}
          {!share ? (
            <p role="status">Sharing status unavailable. Check Studio and the sharing helper.</p>
          ) : (
            <>
              {share.read_only === true ? (
                <p className="hint">Read-only guest access is configured. Anyone on the allowed LAN can copy files without a password.</p>
              ) : (
                <p className="error-text" role="alert">
                  {share.read_only === false ? "Guest writes are allowed." : "Access policy unverified."}
                  {" "}Keep sharing off until the read-only configuration is installed.
                </p>
              )}
              {share.active === false ? (
                <p>Sharing service is stopped.{share.enabled && " Check the recording drive and mount."}</p>
              ) : share.active !== true ? (
                <p>Sharing service status unknown.</p>
              ) : (
                <div role="status">
                  <p>Sharing service is running. Check access from the client.</p>
                  {share.network === "ready" && share.addresses?.length ? (
                    <>
                      <p className="hint">Try the direct path in File Explorer.</p>
                      {share.addresses.map((address) => (
                        <div key={address}><code>{"\\\\" + address + "\\XR18-Drive"}</code></div>
                      ))}
                      {share.avahi === "active" && share.path && (
                        <p>Local name to try<br /><code>{share.path}</code></p>
                      )}
                      {share.avahi === "inactive" && <p>Local name service is offline. Use the address above.</p>}
                      {share.avahi !== "inactive" && share.avahi !== "active" && <p>Local name service unverified.</p>}
                    </>
                  ) : share.network === "waiting" ? (
                    <p>Waiting for a LAN address. Check the cable or Wi-Fi.</p>
                  ) : share.network === "different-subnet" ? (
                    <p>The Pi is outside the allowed network. Reconnect to the approved LAN.</p>
                  ) : <p>Direct address unverified.</p>}
                  {share.legacy_discovery === true && <p>Legacy NetBIOS discovery is configured.</p>}
                </div>
              )}
              {s?.capture_protected && <p>Wait until Stop or Disarm to copy files.</p>}
            </>
          )}
          {connected && s?.sharing?.error && <p className="error-text">{s.sharing.error}</p>}
        </section>
        <section hidden={view !== "connection"}>
          <span className="eyebrow">AUDIO HEALTH</span>
          <h2>Session diagnostics</h2>
          <p><a href="/recovery/#diagnostics" target="_blank" rel="noopener noreferrer">Boot history and diagnostics</a></p>
          <dl>
            <dt>Sample rate</dt>
            <dd>{s?.sample_rate} Hz</dd>
            <dt>Audio overruns</dt>
            <dd>{s?.engine.xruns || 0}</dd>
            <dt>Transport</dt>
            <dd>{s?.state}</dd>
            <dt>Live routing recovery</dt>
            <dd>
              {s?.soundcheck.recovery_required
                ? "Live routing unverified. Check the intended XR18 in X AIR."
                : s?.soundcheck.return_available
                  ? "Saved · Return Live available"
                  : "No active soundcheck"}
            </dd>
          </dl>
          <p className="hint">
            Return Live changes input routing only. Your EQ, dynamics, fader and
            monitor adjustments stay on the console.
          </p>
        </section>
        <div hidden={view !== "connection"}>
          <UsbAudioCheck />
        </div>
      </div>
      <div hidden={view !== "storage"}>
        <BackupsPanel />
      </div>
      {view === "openai" && <OpenAISettings />}
      <div hidden={view !== "system"}>
        <AppliancePanel onOpenPower={onOpenPower} />
        <section>
          <h2>Editing recovery</h2>
          <p>
            A rejected edit stays in its form. A copy of the latest rejected
            request is kept in this browser when storage is available.
          </p>
          <SavedDraft />
        </section>
      </div>
    </>
  );
}
