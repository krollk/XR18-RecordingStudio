import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { api, ApiError } from "./api";
import { LiveCommands } from "./live-commands";
import { RoomMeterFeed } from "./room-meters";
import type { Selection, Status } from "./types";
type Preferences = {
  version: number;
  selection: Selection | null;
  inputs: number[];
  names: Record<number, string>;
  playbackMode: string;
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
    [error, setError] = useState(""),
    [busy, setBusy] = useState("");
  const gate = useRef(false),
    lastChange = useRef("");
  const [liveCommands] = useState(() => new LiveCommands());
  const [roomMeters] = useState(() => new RoomMeterFeed());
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
      ws: WebSocket;
    const connect = () => {
      ws = new WebSocket(
        `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws?room_meters=1`,
      );
      ws.onopen = () => {
        liveCommands.attach(ws);
        setConnected(true);
      };
      ws.onmessage = (e) => {
        const message = JSON.parse(e.data);
        if (roomMeters.receive(message)) return;
        if (liveCommands.receive(message)) return;
        const s = message as Status;
        setStatus(s);
        const destination = s.armed || s.active;
        if (destination)
          setPrefs((p) => ({
            ...p,
            selection: { session: destination.session, take: destination.take },
            inputs: destination.channels.map((c) => c.input),
          }));
        if (s.library_change && lastChange.current !== s.library_change.at) {
          lastChange.current = s.library_change.at;
          const c = s.library_change;
          setPrefs((p) =>
            p.selection?.session === c.before.session &&
            (!c.before.take || p.selection.take === c.before.take)
              ? {
                  ...p,
                  selection: {
                    session: c.after.session,
                    take:
                      c.after.take || (!c.before.take ? p.selection.take : ""),
                  },
                }
              : p,
          );
        }
      };
      ws.onclose = () => {
        roomMeters.reset();
        liveCommands.disconnect(ws);
        setConnected(false);
        if (!closed) timer = setTimeout(connect, 1500);
      };
      ws.onerror = () => ws.close();
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(timer);
      liveCommands.disconnect(ws);
      ws.close();
      roomMeters.reset();
    };
  }, [liveCommands, roomMeters]);
  async function run<T = Status>(
    name: string,
    payload: unknown = {},
  ): Promise<T | undefined> {
    if (gate.current) return;
    gate.current = true;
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
    }
  }
  return {
    roomMeters,
    status,
    connected,
    prefs,
    setPrefs,
    error,
    setError,
    busy,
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
