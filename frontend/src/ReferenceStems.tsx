import { useEffect, useState } from "react";
import { api } from "./api";
import { integration } from "./openai-client";
import { StemControls } from "./StemControls";
import type { StemMix } from "./stem-mix";

type Status = { available: boolean; error?: string; job: null | { status: string; message: string; id: string } };
export function ReferenceStems({ songId, value, onChange, disabled, saved = true }: {
  songId: string; value: StemMix; onChange: (value: Required<StemMix>) => void; disabled: boolean; saved?: boolean;
}) {
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const pending = !!status?.job && ["queued", "preparing", "submitting", "running", "downloading", "converting"].includes(status.job.status);
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const next = await api<Status>("songs", { action: "reference-stems-status", song_id: songId });
        if (active) { setStatus(next); setError(""); }
      } catch (problem) { if (active && saved) setError(String(problem)); }
      if (active) timer = setTimeout(refresh, 2500);
    }
    setStatus(null);
    if (saved) void refresh();
    return () => { active = false; clearTimeout(timer); };
  }, [songId, saved]);
  async function action(name: string) {
    setBusy(true); setError("");
    try {
      const job = await integration<NonNullable<Status["job"]>>("stems-" + name, { song_id: songId });
      setStatus(previous => ({ available: previous?.available ?? false, job }));
    } catch (problem) { setError(String(problem)); }
    finally { setBusy(false); }
  }
  return <details className="song-tool reference-stems">
    <summary>Reference stems{status?.available ? " · ready" : pending ? " · preparing" : ""}</summary>
    <StemControls value={value} onChange={onChange} available={status?.available ?? false} disabled={disabled} />
    <p role="status">{status?.job?.message || (saved ? "Split the retained recording into five groups using Replicate." : "Save the song before splitting its reference.")}</p>
    {status?.error && <p role="alert">{status.error}</p>}
    {error && <p role="alert">{error}</p>}
    {pending ? <button disabled={busy} onClick={() => void action("cancel")}>Cancel split</button> :
      !status?.available && <button disabled={busy || !saved || disabled} onClick={() => void action(status?.job ? "retry" : "start")}>
        {busy ? "Starting…" : status?.job ? "Retry split" : "Split into stems"}</button>}
    <small>Cloud target US$0.25 per attempt. Unlock Song lookup in Setup to start. Completed stems download with practice packs.</small>
  </details>;
}
