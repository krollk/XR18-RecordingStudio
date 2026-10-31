import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  NavLink,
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
} from "lucide-react";
import { useApp } from "./store";
import { api, enc, file, time } from "./api";
import { SoundcheckDesk } from "./SoundcheckDesk";
import { HealthPanel } from "./HealthPanel";
import { UsbAudioCheck } from "./UsbAudioCheck";
import { LibraryTools } from "./LibraryTools";
import { AppliancePanel } from "./AppliancePanel";
import { Shows } from "./Shows";
import { TakeNotes } from "./TakeNotes";
import { BackupsPanel, BackupNotice } from "./BackupsPanel";
import { ConflictDialog, SavedDraft } from "./EditHistory";
import { MixDesk } from "./MixDesk";
import { RoomControl } from "./RoomControl";
import type { Annotations, Loop, Mix, Peaks, Selection, Take } from "./types";

const pages = [
  ["/record", "Record", Disc3],
  ["/soundcheck", "Soundcheck", AudioLines],
  ["/room", "Room Control", SlidersHorizontal],
  ["/library", "Library", FolderOpen],
  ["/shows", "Shows", Flag],
  ["/mix", "Mix & Export", SlidersHorizontal],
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
          if (current) setError(e.message);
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
function Dialog({
  title,
  children,
  onClose,
}: {
  title: string;
  children: React.ReactNode;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
    return () => ref.current?.close();
  }, []);
  return (
    <dialog ref={ref} onCancel={onClose}>
      <header>
        <h2>{title}</h2>
        <button className="icon" aria-label="Close dialog" onClick={onClose}>
          <X />
        </button>
      </header>
      {children}
    </dialog>
  );
}
export function App() {
  const { status: s, connected, error, setError, busy, run } = useApp();
  const { pathname } = useLocation();
  const previousScreen = useRef(pathname);
  useEffect(() => {
    document.title = `${pages.find(([url]) => url === pathname)?.[1] || "Record"} · XR18 Studio`;
    if (previousScreen.current !== pathname) {
      window.scrollTo(0, 0);
      document.getElementById("main-content")?.focus({ preventScroll: true });
      previousScreen.current = pathname;
    }
  }, [pathname]);
  const active = s?.soundcheck.active;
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
        <a className="brand" href="#/record">
          <AudioLines />
          <span>
            XR18 <b>STUDIO</b>
            <small>RECORD · REFINE · PERFORM</small>
          </span>
        </a>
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
          <div className={"mode " + (active ? "virtual" : "")}>
            <Radio size={16} />
            {active
              ? s?.routing.mode === "unknown"
                ? "SOUNDCHECK · ROUTING UNVERIFIED"
                : s?.playback_mode === "audition"
                  ? "MIX AUDITION · USB 17–18"
                  : "VIRTUAL SOUNDCHECK"
              : s?.routing.mode === "recording"
                ? "LIVE INPUTS"
                : "ROUTING " + (s?.routing.mode || "UNKNOWN").toUpperCase()}
          </div>
          <div className="health">
            <span>
              XR18 · {s?.console.status || s?.console.state || "checking"}
            </span>
            <span>{s?.sample_rate ? `${s.sample_rate / 1000} kHz` : ""}</span>
            <span>
              {s?.free_bytes != null
                ? `${(s.free_bytes / 1e9).toFixed(1)} GB free`
                : ""}
            </span>
          </div>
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
        </header>
        <main id="main-content" tabIndex={-1}>
          {(error || s?.error || s?.storage_error || s?.soundcheck.error) && (
            <div className="alert" role="alert">
              {error || s?.error || s?.storage_error || s?.soundcheck.error}
              <button
                className="icon"
                aria-label="Dismiss notification"
                onClick={() => setError("")}
              >
                <X size={16} />
              </button>
            </div>
          )}
          {!connected && (
            <div className="notice">
              Connection interrupted. The Pi keeps its current transport state.
              Controls reconnect automatically.
            </div>
          )}
          <BackupNotice />
          <Routes>
            <Route path="/record" element={<Record />} />
            <Route path="/soundcheck" element={<Soundcheck />} />
            <Route path="/library" element={<Library />} />
            <Route path="/shows" element={<Shows />} />
            <Route path="/mix" element={<MixDesk />} />
            <Route path="/room" element={<RoomControl />} />
            <Route path="/setup" element={<Setup />} />
            <Route path="*" element={<Record />} />
          </Routes>
        </main>
        <Transport />
      </div>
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
  const navigate = useNavigate();
  const screen = useLocation().pathname;
  const hasPlaybackDesk = ["/mix", "/room", "/soundcheck"].includes(screen);
  const { status: s, prefs, busy, connected, run } = useApp();
  const running = s?.state === "playing",
    paused = s?.state === "paused";
  const recording = s?.state === "recording";
  const transportTake =
    s?.armed || s?.active || (running || paused ? s?.loaded : prefs.selection);
  return (
    <footer className={"transport " + (recording ? "recording" : "")}>
      <div className="transport-label">
        <span className="eyebrow">
          {busy
            ? busy.replaceAll("-", " ")
            : s?.state === "idle"
              ? "READY"
              : s?.state || "CONNECTING"}
        </span>
        <strong>{transportTake?.take || "No take selected"}</strong>
        <small>
          {transportTake?.session ||
            prefs.selection?.session ||
            "Choose a session in Library"}
        </small>
      </div>
      {(running || paused || recording) && (
        <div className="transport-time">{time(s?.engine.seconds)}</div>
      )}
      <div className="actions">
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
        {s && ["armed", "playing", "paused", "recording"].includes(s.state) && (
          <button
            disabled={
              !connected ||
              !!busy ||
              !s ||
              !["armed", "playing", "paused", "recording"].includes(s.state)
            }
            onClick={() => run("stop")}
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
function Record() {
  const { status: s, prefs, setPrefs, busy, connected, run } = useApp();
  const frozen = !!busy || s?.state !== "idle";
  const names = new Map(s?.mixer.channels.map((c) => [c.input, c.name]));
  const channels = prefs.inputs.map((input) => ({
    input,
    name: prefs.names[input] || names.get(input) || `Input ${input}`,
  }));
  const arm = (mode: string) =>
    run("arm", { ...prefs.selection, mode, channels });
  const destination = s?.armed || s?.active;
  return (
    <>
      <Title eyebrow="CAPTURE THE PERFORMANCE" title="Recording">
        <NavLink className="button" to="/library">
          <FolderOpen size={17} />
          Choose session
        </NavLink>
        <button
          disabled={frozen}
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
      </Title>
      <section className="record-destination">
        <div>
          <span className="eyebrow">
            {s?.state === "recording"
              ? "RECORDING"
              : s?.state === "armed"
                ? "ARMED · READY TO START"
                : "1. CHOOSE INPUTS · 2. ARM · 3. START"}
          </span>
          <h2>
            {(destination || prefs.selection)?.session ||
              "Choose a session in Library"}
          </h2>
          <p>
            {destination
              ? `${destination.take} · ${s?.armed?.mode === "overwrite" ? "Overwrite existing audio" : s?.state === "recording" ? "Recording" : "New take"} · ${destination.channels.length} inputs`
              : `${prefs.inputs.length} inputs selected · ${s?.sample_rate ? s.sample_rate / 1000 : 48} kHz / 24-bit`}
          </p>
          {s?.state === "idle" && (
            <small>
              {!channels.length
                ? "Select at least one input below."
                : prefs.selection?.take
                  ? `Overwrite target: ${prefs.selection.take}`
                  : "Arm new prepares the next numbered take."}
            </small>
          )}
          {s?.state === "armed" && (
            <small>
              Destination and inputs are locked. Disarm to make changes.
            </small>
          )}
        </div>
        <div className="actions">
          {s?.state !== "armed" && s?.state !== "recording" && (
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
                onClick={() => arm("overwrite")}
              >
                Arm overwrite
              </button>
            </>
          )}
          {s?.state === "armed" && (
            <>
              <button
                disabled={!!busy || s?.state !== "armed"}
                onClick={() => run("disarm")}
              >
                Disarm
              </button>
              <button
                className="record-button"
                disabled={!connected || !!busy || s?.state !== "armed"}
                onClick={() => run("start")}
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
              onClick={() => run("stop")}
            >
              <Square size={17} />
              Stop & save
            </button>
          )}
        </div>
      </section>
      <HealthPanel />
      <div className="section-heading">
        <h2>
          Inputs <span>01—18</span>
        </h2>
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
        </button>
      </div>
      <div className="input-bank">
        {Array.from({ length: 18 }, (_, i) => i + 1).map((n) => (
          <div
            className={
              "channel-strip " + (prefs.inputs.includes(n) ? "selected" : "")
            }
            key={n}
          >
            <div className="strip-top">
              <b>{String(n).padStart(2, "0")}</b>
              <input
                type="checkbox"
                aria-label={`Record input ${n}`}
                disabled={frozen}
                checked={prefs.inputs.includes(n)}
                onChange={(e) =>
                  setPrefs((p) => ({
                    ...p,
                    inputs: e.target.checked
                      ? [...p.inputs, n].sort((a, b) => a - b)
                      : p.inputs.filter((x) => x !== n),
                  }))
                }
              />
            </div>
            <div className="meter">
              <meter
                min="0"
                max="1"
                low={0.7}
                high={0.95}
                optimum={0.5}
                value={s?.engine.meters?.[n - 1] || 0}
                aria-label={`Input ${n} level`}
              />
            </div>
            <small
              className={
                (s?.engine.clipped_samples?.[n - 1] || 0) > 0
                  ? "clip-alert"
                  : "peak-readout"
              }
            >
              Peak{" "}
              {s?.engine.peak_hold?.[n - 1]
                ? (20 * Math.log10(s.engine.peak_hold[n - 1])).toFixed(1) +
                  " dBFS"
                : "—"}
              {(s?.engine.clipped_samples?.[n - 1] || 0) > 0 ? " · CLIP" : ""}
            </small>
            <input
              className="channel-name"
              aria-label={`Input ${n} name`}
              disabled={frozen}
              maxLength={80}
              value={prefs.names[n] || names.get(n) || `Input ${n}`}
              onChange={(e) =>
                setPrefs((p) => ({
                  ...p,
                  names: { ...p.names, [n]: e.target.value },
                }))
              }
            />
            <small>
              {prefs.inputs.includes(n) ? "RECORD ENABLED" : "NOT RECORDING"}
            </small>
          </div>
        ))}
      </div>
      <p className="hint">
        Arm prepares the destination and switches to recording inputs. Start
        creates the audio files. Input meters become active when armed.
      </p>
    </>
  );
}
function Library() {
  const [tab, setTab] = useState<"folders" | "find" | "recovery">("folders");
  const {
    prefs,
    setPrefs,
    status: s,
    busy,
    run,
    setError,
    reloadEdits,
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
  const frozen = !!busy || s?.state !== "idle";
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
        <LibraryTools mode={tab} revision={revision} />
      ) : (
        <div className="library-layout">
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
            </div>
            <div className="searchbar">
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
              className="table-scroll"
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
                          onClick={() =>
                            setPrefs((p) => ({
                              ...p,
                              selection: { session, take: t.take },
                            }))
                          }
                        >
                          <AudioLines size={17} />
                          {t.take}
                        </button>
                      </td>
                      <td>{time(t.frames / t.sample_rate)}</td>
                      <td>{t.channels?.length || "—"}</td>
                      <td>
                        <span className="badge">{t.status}</span>
                        {t.status !== "complete" && (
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
                <NavLink className="button wide" to="/mix">
                  Open in Mix & Export
                </NavLink>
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
                  <button disabled={frozen} onClick={() => remove(detail.take)}>
                    <Trash2 size={15} />
                    Delete
                  </button>
                </div>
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
function Setup() {
  const { status: s, busy, run } = useApp();
  const [ip, setIp] = useState("");
  const [setupParams, setSetupParams] = useSearchParams();
  const requestedView = setupParams.get("section");
  const view =
    requestedView === "storage" || requestedView === "system"
      ? requestedView
      : "connection";
  return (
    <>
      <Title eyebrow="SYSTEM & CONNECTIONS" title="Setup" />
      <nav className="workspace-tabs" aria-label="Setup sections">
        {[
          ["connection", "Console & audio"],
          ["storage", "Storage & backups"],
          ["system", "System & recovery"],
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
            <dt>Address</dt>
            <dd>{s?.mixer.ip || "Not found"}</dd>
            <dt>Console</dt>
            <dd>{s?.console.device || "Not identified"}</dd>
            <dt>Routing</dt>
            <dd>{s?.routing.mode || "Unknown"}</dd>
            <dt>Audio engine</dt>
            <dd>{s?.engine_online ? "Connected" : "Unavailable"}</dd>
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
          <p>{((s?.free_bytes || 0) / 1e9).toFixed(1)} GB available</p>
          <p className="hint">
            Windows sharing allows local computers to read and write the
            recording drive without a password.
          </p>
          <label className="toggle">
            <input
              type="checkbox"
              checked={!!s?.sharing.enabled}
              disabled={!!busy}
              onChange={(e) => run("sharing", { enabled: e.target.checked })}
            />
            Enable Windows drive sharing
          </label>
          <code>\\xr18-soundengineer.local\XR18-Drive</code>
          {s?.sharing.error && <p className="error-text">{s.sharing.error}</p>}
        </section>
        <section hidden={view !== "connection"}>
          <span className="eyebrow">AUDIO HEALTH</span>
          <h2>Session diagnostics</h2>
          <dl>
            <dt>Sample rate</dt>
            <dd>{s?.sample_rate} Hz</dd>
            <dt>Audio overruns</dt>
            <dd>{s?.engine.xruns || 0}</dd>
            <dt>Transport</dt>
            <dd>{s?.state}</dd>
            <dt>Live routing recovery</dt>
            <dd>
              {s?.soundcheck.return_available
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
      <div hidden={view !== "system"}>
        <AppliancePanel />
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
