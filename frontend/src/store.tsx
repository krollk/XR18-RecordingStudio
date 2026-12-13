import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  useCallback,
  type ReactNode,
} from "react";
import { api, ApiError } from "./api";
import { LiveCommands } from "./live-commands";
import { RoomMeterFeed } from "./room-meters";
import { SongClockFeed } from "./song-clock";
import type { Selection, Status, SoundcheckPassage } from "./types";
import { activityText, useToast } from "./Feedback";
type Preferences = {
  version: number;
  selection: Selection | null;
  inputs: number[];
  names: Record<number, string>;
  playbackMode: string;
  passage?: SoundcheckPassage;
};
const KEY = "xr18-studio-preferences-v1";
function initial(): Preferences {
  const defaults = {
    version: 1,
    selection: null,
    inputs: Array.from({ length: 18 }, (_, i) => i + 1),
    names: {},
    playbackMode: "multitrack",
  };
  try {
    const p = JSON.parse(localStorage.getItem(KEY) || "null");
    if (p?.version !== 1) return defaults;
    return {
      ...defaults,
      passage:
        p.passage &&
        typeof p.passage.session === "string" &&
        typeof p.passage.take === "string" &&
        typeof p.passage.generation === "string" &&
        ["whole", "marker", "custom"].includes(p.passage.section?.kind) &&
        Number.isFinite(p.passage.section?.start) &&
        Number.isFinite(p.passage.section?.end) &&
        Array.isArray(p.passage.live_inputs)
          ? p.passage
          : undefined,
      selection:
        p.selection &&
        typeof p.selection.session === "string" &&
        typeof p.selection.take === "string"
          ? p.selection
          : null,
      inputs:
        Array.isArray(p.inputs) &&
        p.inputs.every(
          (n: unknown) =>
            Number.isInteger(n) && Number(n) >= 1 && Number(n) <= 18,
        )
          ? [...new Set<number>(p.inputs)]
          : defaults.inputs,
      names:
        p.names && typeof p.names === "object"
          ? (Object.fromEntries(
              Object.entries(p.names).filter(
                ([n, v]) =>
                  Number(n) >= 1 &&
                  Number(n) <= 18 &&
                  typeof v === "string" &&
                  v.length <= 80,
              ),
            ) as Record<number, string>)
          : {},
    };
  } catch {
    return defaults;
  }
}
function useStudio() {
  const { show } = useToast();
  const [conflict, setConflict] = useState<{
    command: string;
    payload: unknown;
  } | null>(null);
  const [reloadVersion, setReloadVersion] = useState(0);
  const reloadEdits = () => {
    setConflict(null);
    setReloadVersion((v) => v + 1);
  };
  const [status, setStatus] = useState<Status | null>(null),
    [connected, setConnected] = useState(false),
    [prefs, setPrefs] = useState(initial),
    [busy, setBusy] = useState("");
  const [operationState, setOperationState] = useState("");
  const [operationTarget, setOperationTarget] = useState<Selection | null>(
    null,
  );
  const setError = useCallback((message: string) => {
    if (message) show(message, "error", { actionError: true });
  }, [show]);
  const gate = useRef(false),
    lastChange = useRef("");
  const [liveCommands] = useState(() => new LiveCommands());
  const [roomMeters] = useState(() => new RoomMeterFeed());
  const [songClock] = useState(() => new SongClockFeed());
  useEffect(() => {
    try {
      localStorage.setItem(KEY, JSON.stringify(prefs));
    } catch {
      /* Preferences can still be used in memory. */
    }
  }, [prefs]);
  useEffect(() => {
    let closed = false,
      timer: ReturnType<typeof setTimeout>,
      clockTimer: ReturnType<typeof setInterval>,
      watchdog: ReturnType<typeof setTimeout>,
      retry = 750,
      ws: WebSocket;
    const connect = () => {
      let appliance: Status['appliance'] | undefined;
      const socket = ws = new WebSocket(
        `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws?room_meters=1&song_clock=1&compact_status=1`,
      );
      let lost = false, ready = false;
      const expire = () => {
        if (closed || lost || ws !== socket) return;
        lost = true;
        clearTimeout(watchdog);
        clearInterval(clockTimer);
        songClock.reset();
        roomMeters.reset();
        liveCommands.disconnect(socket);
        setConnected(false);
        socket.close();
        timer = setTimeout(connect, retry);
        retry = Math.min(10000, retry * 2);
      };
      watchdog = setTimeout(expire, 5000);
      ws.onopen = () => {
        if (closed || lost || ws !== socket) return;
        const sync = () => {
          if (ws.readyState === WebSocket.OPEN)
            ws.send(JSON.stringify(songClock.syncRequest()));
        };
        sync();
        clockTimer = setInterval(sync, 2000);
      };
      ws.onmessage = (e) => {
        if (closed || lost || ws !== socket) return;
        const message = JSON.parse(e.data);
        if (songClock.receive(message)) return;
        if (roomMeters.receive(message)) return;
        if (liveCommands.receive(message)) return;
        // Only a controller status proves that the command path is current.
        if (typeof message.state !== "string" || !message.engine) return;
        clearTimeout(watchdog);
        watchdog = setTimeout(expire, 3000);
        if (!ready) {
          liveCommands.attach(socket);
          setConnected(true);
          retry = 750;
          ready = true;
        }
        if (message.appliance) appliance = message.appliance;
        const s = (message.status_partial ? {...message, appliance} : message) as Status;
        setStatus(s);
        const destination = s.armed || s.active;
        if (destination)
          setPrefs((p) => {
            const inputs = destination.channels.map((c) => c.input);
            if (p.selection?.session === destination.session && p.selection?.take === destination.take &&
              p.inputs.length === inputs.length && p.inputs.every((input, i) => input === inputs[i])) return p;
            return { ...p, selection: { session: destination.session, take: destination.take }, inputs };
          });
        if (s.library_change && lastChange.current !== s.library_change.at) {
          lastChange.current = s.library_change.at;
          const c = s.library_change;
          setPrefs((p) => {
            const matches = (source?: Selection | null) =>
              source?.session === c.before.session &&
              (!c.before.take || source.take === c.before.take);
            const renamed = (source: Selection) => ({
              session: c.after.session,
              take: c.after.take || (!c.before.take ? source.take : ""),
            });
            return {
              ...p,
              selection: matches(p.selection)
                ? renamed(p.selection!)
                : p.selection,
              passage: matches(p.passage)
                ? { ...p.passage!, ...renamed(p.passage!) }
                : p.passage,
            };
          });
        }
      };
      ws.onclose = ws.onerror = expire;
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(watchdog);
      clearTimeout(timer);
      clearInterval(clockTimer);
      liveCommands.disconnect(ws);
      ws.close();
      roomMeters.reset();
      songClock.reset();
    };
  }, [liveCommands, roomMeters, songClock]);
  async function run<T = Status>(
    name: string,
    payload: unknown = {},
  ): Promise<T | undefined> {
    if (gate.current) return;
    gate.current = true;
    setOperationState(status?.state || "");
    setOperationTarget(
      status?.active || status?.armed || status?.loaded || prefs.selection,
    );
    setBusy(name);
    setError("");
    try {
      const result =
        name === "loop" || name === "seek"
          ? await liveCommands.send<T>(name, payload)
          : await api<T>(name, payload);
      if (result && typeof result === "object" && "engine" in result)
        setStatus(result as unknown as Status);
      return result;
    } catch (e) {
      if (e instanceof ApiError && e.code === "edit_conflict") {
        const draft = { command: name, payload };
        setConflict(draft);
        try {
          localStorage.setItem("xr18-unsaved-edit", JSON.stringify(draft));
        } catch {
          /* Draft also remains in the form. */
        }
      }
      setError((e as Error).message);
    } finally {
      gate.current = false;
      setBusy("");
      setOperationTarget(null);
    }
  }
  return {
    roomMeters,
    songClock,
    status,
    setStatus,
    connected,
    prefs,
    setPrefs,
    setError,
    busy,
    activityLabel: connected
      ? activityText(busy, busy ? operationState : status?.state)
      : "Reconnecting…",
    operationTarget: operationTarget || status?.active || status?.armed || null,
    finalizing:
      status?.state === "finalising" ||
      (busy === "stop" && operationState === "recording"),
    run,
    live: <T,>(name: string, payload: unknown) =>
      liveCommands.send<T>(name, payload),
    conflict,
    setConflict,
    reloadEdits,
    reloadVersion,
  };
}
type Store = ReturnType<typeof useStudio>;
const Context = createContext<Store | null>(null);
export function Provider({ children }: { children: ReactNode }) {
  return <Context.Provider value={useStudio()}>{children}</Context.Provider>;
}
export function useApp() {
  return useContext(Context)!;
}
