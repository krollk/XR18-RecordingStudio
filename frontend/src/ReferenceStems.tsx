import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "./api";
import { Modal } from "./Modal";
import { integration } from "./openai-client";

type Status = { available: boolean; generation?: { audio_sha256: string } | null;
  error?: string; job: null | { status: string; message: string; id: string } };

export function useReferenceStems(songId?: string) {
  const [loaded, setLoaded] = useState<{ songId: string; status: Status } | null>(null);
  const [pollError, setPollError] = useState<{ songId: string; message: string } | null>(null);
  const [actionError, setActionError] = useState<{ songId: string; message: string } | null>(null);
  const [busySong, setBusySong] = useState<string>();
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
  async function action(name: "start" | "retry" | "cancel") {
    if (!songId || busySong) return;
    setBusySong(songId); setActionError(null);
    try {
      const job = await integration<NonNullable<Status["job"]>>("stems-" + name, { song_id: songId });
      actionVersion.current++;
      setLoaded(current => current?.songId === songId
        ? { songId, status: { ...current.status, job } }
        : current ?? { songId, status: { available: false, job } });
    } catch (problem) { setActionError({ songId, message: String(problem) }); }
    finally { setBusySong(undefined); }
  }
  const error = actionError?.songId === songId ? actionError?.message : pollError?.songId === songId ? pollError?.message : undefined;
  return { status, pending, error, hasActionError: actionError?.songId === songId && !!actionError,
    busy: busySong === songId && !!songId, saved: !!songId, action };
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
      <p role="status">
        {ready ? "Reference stems are ready." : busy && !pending ? "Starting split…" : job?.message}
      </p>
      {(working || ready) &&
        <progress className="stem-split-progress" aria-label="Stem split progress" max={1} value={ready ? 1 : undefined} />}
      {status?.error && !working && !ready && <p role="alert">{status.error}</p>}
      {error && !ready && <p role="alert">{error}</p>}
      {!ready && <p className="hint">Cloud target US$0.25 per attempt. Connect Song lookup in Setup to start.</p>}
      <div className="actions">
        {pending && <button type="button" disabled={busy} onClick={() => void action("cancel")}>Cancel split</button>}
        {!working && !ready &&
          <button type="button" disabled={disabled} onClick={() => void action(job ? "retry" : "start")}>Retry split</button>}
        <button type="button" onClick={() => setOpen(false)}>{working ? "Hide progress" : "Done"}</button>
      </div>
    </Modal>, document.body)}
  </>;
}
