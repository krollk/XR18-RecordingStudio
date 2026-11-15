import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";

export type ToastNotice = {
  id: number;
  kind: "pending" | "success" | "error";
  message: string;
};

function toastHost() {
  const dialogs = document.querySelectorAll<HTMLDialogElement>("dialog[open]");
  return dialogs[dialogs.length - 1] ?? document.body;
}

/** Feedback stays outside the workspace flow, including while a dialog is open. */
export function FeedbackToast({
  notice,
  onDismiss,
}: {
  notice: ToastNotice;
  onDismiss: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [host, setHost] = useState(toastHost);
  useLayoutEffect(() => {
    // Modal dialogs make the rest of the document inert. Keep the toast in
    // the active dialog, and move it back out if that dialog closes.
    const observer = new MutationObserver(() => setHost(toastHost()));
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["open"],
    });
    return () => observer.disconnect();
  }, []);
  useLayoutEffect(() => {
    const element = ref.current!;
    // Native popovers sit above modal dialogs without taking keyboard focus.
    if (typeof element.showPopover === "function") element.showPopover();
    return () => {
      if (
        typeof element.hidePopover === "function" &&
        element.matches(":popover-open")
      )
        element.hidePopover();
    };
  }, [host]);
  useEffect(() => {
    if (notice.kind !== "success") return;
    const timer = window.setTimeout(onDismiss, 2400);
    return () => window.clearTimeout(timer);
  }, [notice.id, notice.kind, onDismiss]);
  const native = typeof document.body.showPopover === "function";
  return createPortal(
    <div
      ref={ref}
      popover={native ? "manual" : undefined}
      className={`feedback-toast feedback-toast-${notice.kind}`}
    >
      <span
        role={notice.kind === "error" ? "alert" : "status"}
        aria-atomic="true"
      >
        {notice.message}
      </span>
      <button
        type="button"
        aria-label="Dismiss notification"
        onClick={onDismiss}
      >
        <X size={18} aria-hidden="true" />
      </button>
    </div>,
    host,
  );
}

export function ErrorNotice({ message }: { message: string }) {
  if (!message) return null;
  const technical =
    /\[Errno|Traceback|HTTP \d|exception|invalid argument|fetch|networkerror/i.test(
      message,
    );
  return (
    <div className="action-error" role="alert">
      <strong>
        {technical ? "The action could not be confirmed." : message}
      </strong>
      <p>
        Nothing is retried automatically. Check the current state before trying
        again.
      </p>
      {technical && (
        <details>
          <summary>Technical details</summary>
          <pre>{message}</pre>
        </details>
      )}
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
