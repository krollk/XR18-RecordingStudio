import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "./api";
import { Modal } from "./Modal";
import { integration } from "./openai-client";

type Progress = { completed: number; total: number; unit: "files" | "blocks"; source?: string; bytes?: number };
type Job = { status: string; message: string; id: string; progress?: Progress | null; resume_available?: boolean };
type Status = { available: boolean; generation?: { audio_sha256: string } | null;
  error?: string; job: Job | null; waiting_for_idle?: boolean };
type Action = "start" | "retry" | "cancel" | "resume";

export function useReferenceStems(songId?: string) {
  const [loaded, setLoaded] = useState<{ songId: string; status: Status } | null>(null);
  const [pollError, setPollError] = useState<{ songId: string; message: string } | null>(null);
  const [actionError, setActionError] = useState<{ songId: string; message: string } | null>(null);
  const [request, setRequest] = useState<{ songId: string; action: Action }>();
  const actionVersion = useRef(0);
  const status = loaded && loaded.songId === songId ? loaded.status : null;
  const pending = !!status?.job && ["queued", "preparing", "submitting", "running", "downloading", "converting"].includes(status.job.status);
  useEffect(() => {
    if (!songId) return;
    const id = songId;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      const version = actionVersion.current;
      try {
        const next = await api<Status>("songs", { action: "reference-stems-status", song_id: id });
        if (active && version === actionVersion.current) {
          setLoaded({ songId: id, status: next });
          setPollError(null);
        }
      } catch (problem) {
        if (active && version === actionVersion.current) setPollError({ songId: id, message: String(problem) });
      }
      if (active) timer = setTimeout(refresh, 2500);
    }
    void refresh();
    return () => { active = false; clearTimeout(timer); };
  }, [songId]);
  async function action(name: Action, jobId?: string) {
    if (!songId || request || (name === "resume" && !jobId)) return;
    setRequest({ songId, action: name }); setActionError(null);
    try {
      const job = await integration<Job | null>("stems-" + (name === "resume" ? "retry" : name), {
        song_id: songId, ...(name === "resume" ? { resume_job_id: jobId } : {}),
      });
      actionVersion.current++;
      setLoaded(current => current?.songId === songId
        ? { songId, status: { ...current.status, job, waiting_for_idle: false } }
        : current ?? { songId, status: { available: false, job } });
    } catch (problem) { setActionError({ songId, message: String(problem) }); }
    finally { setRequest(undefined); }
  }
  const error = actionError?.songId === songId ? actionError?.message : pollError?.songId === songId ? pollError?.message : undefined;
  return { status, pending, error, hasActionError: actionError?.songId === songId && !!actionError,
    busy: request?.songId === songId ? request?.action : undefined, saved: !!songId, action };
}

export function ReferenceStemSplit({ split, disabled }: {
  split: ReturnType<typeof useReferenceStems>;
  disabled: boolean;
}) {
  const { status, pending, busy, saved, error, hasActionError, action } = split;
  const [open, setOpen] = useState(false);
  const ready = !!status?.available;
  const working = pending || busy;
  const job = status?.job;
  const resume = !!job?.resume_available;
  const progress = ready ? { completed: 1, total: 1 } : pending && !status?.waiting_for_idle ? job?.progress : undefined;
  const detail = progress && "unit" in progress
    ? `${progress.completed} of ${progress.total} ${progress.unit === "files" ? "stem files saved" : "offline audio blocks prepared"}`
    : undefined;
  const transfer = job?.progress?.source && job.progress;
  const message = ready ? "Reference stems are ready."
    : busy === "cancel" ? "Cancelling split…"
    : busy === "resume" && !pending ? "Resuming the existing split…"
    : busy && !pending ? "Starting split…"
    : pending && status?.waiting_for_idle ? "Waiting for the recorder to be idle to continue preparing stems."
    : job?.message;
  const label = ready ? "Stems ready" : working ? "View split progress" : "Split into stems";
  const title = ready ? "The saved reference already has valid stems."
    : !saved ? "Save the song before splitting its reference."
    : working ? "View reference stem split progress."
    : !status ? error || "Checking the saved reference."
    : "Split the retained reference using Replicate. Cloud target US$0.25 per attempt.";
  return <>
    <button type="button" aria-haspopup="dialog" aria-disabled={ready || undefined}
      disabled={!ready && !working && (disabled || !status)}
      title={title} onClick={ready ? undefined : () => {
        setOpen(true);
        if (!working && !job && !hasActionError) void action("start");
      }}>
      {label}
    </button>
    {open && createPortal(<Modal title="Split reference into stems" onClose={() => setOpen(false)}>
      {message && <p role={job?.status === "failed" && !working && !ready ? "alert" : "status"}>{message}</p>}
      {(working || ready) && <div className="stem-split-progress" role="progressbar" aria-label="Stem split progress"
        aria-valuemax={progress?.total} aria-valuenow={progress?.completed} aria-valuetext={detail}>
        <span style={progress ? { width: `${100 * progress.completed / progress.total}%` } : undefined} />
      </div>}
      {detail && <p className="hint">{detail}{transfer && progress && "unit" in progress && progress.unit === "files"
        ? ` · Downloading ${transfer.source}${transfer.bytes ? ` (${(transfer.bytes / 1_000_000).toFixed(1)} MB received)` : "…"}`
        : ""}</p>}
      {status?.error && !working && !ready && <p role="alert">{status.error}</p>}
      {error && !ready && <p role="alert">{error}</p>}
      {!working && !ready && !resume && <p className="hint">Cloud target US$0.25 per attempt.</p>}
      <div className="actions">
        {pending && <button type="button" disabled={!!busy} onClick={() => void action("cancel")}>Cancel split</button>}
        {!working && !ready &&
          <button type="button" disabled={disabled} onClick={() => void action(resume ? "resume" : job ? "retry" : "start", job?.id)}>
            {resume ? "Resume split" : "Retry split"}
          </button>}
        <button type="button" onClick={() => setOpen(false)}>{working ? "Hide progress" : "Done"}</button>
      </div>
    </Modal>, document.body)}
  </>;
}
