import {
  createContext, useCallback, useContext, useEffect, useLayoutEffect,
  useMemo, useRef, useState, type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";

type ToastKind = "info" | "pending" | "success" | "warning" | "error";
type ToastOptions = {
  actionError?: boolean;
  scope?: string;
};
type ToastNotice = ToastOptions & {
  id: number;
  kind: ToastKind;
  message: string;
};
type Toasts = {
  show: (message: string, kind?: ToastKind, options?: ToastOptions) => number;
  dismiss: (id: number) => void;
  dismissScope: (scope: string) => void;
};
const ToastContext = createContext<Toasts>({ show: () => 0, dismiss: () => {}, dismissScope: () => {} });
export const useToast = () => useContext(ToastContext);

// Polling may deliver the same status many times. Announce it once per occurrence.
export function useToastNotice(message: string | undefined, kind: ToastKind = "info", scope?: string) {
  const { show } = useToast();
  useEffect(() => {
    if (message) show(message, kind, { scope });
  }, [kind, message, scope, show]);
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [notices, setNotices] = useState<ToastNotice[]>([]);
  const nextId = useRef(0);
  const show = useCallback<Toasts["show"]>((message, kind = "info", options) => {
    if (!message.trim()) return 0;
    const id = ++nextId.current;
    setNotices(current => current.some(notice =>
      notice.kind === kind && notice.message === message && notice.scope === options?.scope
    ) ? current : [...current.slice(-2), { id, message, kind, ...options }]);
    return id;
  }, []);
  const dismiss = useCallback((id: number) => {
    setNotices(current => current.filter(notice => notice.id !== id));
  }, []);
  const dismissScope = useCallback((scope: string) => {
    setNotices(current => current.some(notice => notice.scope === scope)
      ? current.filter(notice => notice.scope !== scope)
      : current);
  }, []);
  const value = useMemo(() => ({ show, dismiss, dismissScope }), [show, dismiss, dismissScope]);
  return (
    <ToastContext.Provider value={value}>
      {children}
      {notices.length > 0 && <ToastViewport notices={notices} dismiss={dismiss} />}
    </ToastContext.Provider>
  );
}

function toastHost() {
  const fullscreen = document.fullscreenElement;
  const dialogs = document.querySelectorAll("dialog[open]");
  return dialogs[dialogs.length - 1] ?? fullscreen ?? document.body;
}

function ToastViewport({ notices, dismiss }: { notices: ToastNotice[]; dismiss: Toasts["dismiss"] }) {
  const ref = useRef<HTMLDivElement>(null);
  const [host, setHost] = useState(toastHost);
  useLayoutEffect(() => {
    // Outside a modal, a toast's dismiss button would be inert.
    const syncHost = () => setHost(toastHost());
    const observer = new MutationObserver(syncHost);
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["open"],
    });
    document.addEventListener("fullscreenchange", syncHost);
    syncHost();
    return () => {
      observer.disconnect();
      document.removeEventListener("fullscreenchange", syncHost);
    };
  }, []);
  useLayoutEffect(() => {
    const element = ref.current;
    // A save may show a toast and close its dialog in the same commit.
    if (!element?.isConnected) return;
    // Native popovers sit above modal dialogs without taking keyboard focus.
    if (typeof element.showPopover === "function") element.showPopover();
    return () => {
      if (
        element.isConnected &&
        typeof element.hidePopover === "function" &&
        element.matches(":popover-open")
      )
        element.hidePopover();
    };
  }, [host]);
  const native = typeof document.body.showPopover === "function";
  return createPortal(
    <div
      ref={ref}
      popover={native ? "manual" : undefined}
      className={`feedback-toasts${host === document.body ? " feedback-toasts-page" : ""}`}
    >
      {notices.map(notice => <FeedbackToast key={notice.id} notice={notice} dismiss={dismiss} />)}
    </div>,
    host,
  );
}

function FeedbackToast({ notice, dismiss }: { notice: ToastNotice; dismiss: Toasts["dismiss"] }) {
  const { id, message, kind, actionError } = notice;
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const previousFocus = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (hovered || focused) return;
    const timer = window.setTimeout(() => dismiss(id), kind === "error" || kind === "warning" ? 8000 : 5000);
    return () => window.clearTimeout(timer);
  }, [dismiss, focused, hovered, id, kind]);
  const technical = actionError &&
    /\[Errno|Traceback|HTTP \d|exception|invalid argument|fetch|networkerror/i.test(message);
  return (
    <div
      className={`feedback-toast feedback-toast-${kind}`}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      onFocus={e => {
        if (e.relatedTarget instanceof HTMLElement && !e.currentTarget.contains(e.relatedTarget)) {
          previousFocus.current = e.relatedTarget;
        }
        setFocused(true);
      }}
      onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) setFocused(false); }}
    >
      <div className="feedback-toast-content">
        <span role={kind === "error" ? "alert" : "status"} aria-atomic="true">
          {technical ? "The action could not be confirmed." : message}
          {actionError && <small>Check the current state before trying again.</small>}
        </span>
        {technical && <details><summary>Technical details</summary><pre>{message}</pre></details>}
      </div>
      <button
        type="button"
        aria-label="Dismiss notification"
        onMouseDown={e => e.preventDefault()}
        onClick={e => {
          if (e.currentTarget === document.activeElement) previousFocus.current?.focus({ preventScroll: true });
          dismiss(id);
        }}
      >
        <X size={18} aria-hidden="true" />
      </button>
    </div>
  );
}

export function activityText(command: string, state?: string) {
  if (!command)
    return state === "idle"
      ? "Ready"
      : (
          {
            recording: "Recording",
            starting: "Waiting for the recorder…",
            reconciling: "Recording unconfirmed",
            armed: "Armed · ready to start",
            playing: "Playing",
            songs: "Songs · click + cues",
            paused: "Paused",
            finalising: "Saving take…",
            routing: "Checking routing…",
            maintenance: "System maintenance…",
            "backing-up": "Backing up…",
            analysing: "Reading audio…",
            recovering: "Recovering audio…",
            "editing-audio": "Saving edited take…",
            exporting: "Exporting Main LR…",
          } as Record<string, string>
        )[state || ""] || "Connecting…";
  if (command === "stop")
    return state === "recording"
      ? "Saving take…"
      : state === "armed"
        ? "Disarming…"
        : "Stopping playback…";
  return (
    (
      {
        arm: "Preparing recording…",
        start: "Starting recording…",
        disarm: "Disarming…",
        play: "Preparing playback…",
        pause: "Pausing…",
        "return-live": "Restoring live inputs…",
        render: "Preparing export…",
        "room-export": "Preparing Main LR export…",
        load: "Opening take…",
        annotations: "Saving sections and notes…",
        "edit-take-audio": "Saving edited take…",
        shows: "Saving checklist…",
        mix: "Saving mix settings…",
        room: "Updating room controls…",
        delete: "Moving audio to Trash…",
        "prepare-delete": "Checking the selected audio…",
        rename: "Renaming…",
        library: "Reading recordings…",
        playlists: "Saving playlist…",
        backup: "Updating backup…",
        appliance: "Updating system…",
        console: "Finding console…",
        "refresh-routing": "Checking routing…",
        routing: "Preparing routing…",
        "refresh-names": "Reading input names…",
        waveform: "Reading waveforms…",
        "clear-meters": "Resetting peaks…",
        transition: "Saving playback options…",
      } as Record<string, string>
    )[command] || "Working…"
  );
}
