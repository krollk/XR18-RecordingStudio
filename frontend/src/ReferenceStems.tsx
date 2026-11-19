import { useEffect, useState } from "react";
import { api } from "./api";
import { integration } from "./openai-client";
import { StemLevelControls } from "./StemControls";
import type { StemMix } from "./stem-mix";

type Status = { available: boolean; generation?: { audio_sha256: string } | null;
  error?: string; job: null | { status: string; message: string; id: string } };

export function useReferenceStems(songId?: string) {
  const [loaded, setLoaded] = useState<{ songId: string; status: Status } | null>(null);
  const [pollError, setPollError] = useState<{ songId: string; message: string } | null>(null);
  const [actionError, setActionError] = useState<{ songId: string; message: string } | null>(null);
  const [busySong, setBusySong] = useState<string>();
  const status = loaded && loaded.songId === songId ? loaded.status : null;
  const pending = !!status?.job && ["queued", "preparing", "submitting", "running", "downloading", "converting"].includes(status.job.status);
  useEffect(() => {
    if (!songId) return;
    const id = songId;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const next = await api<Status>("songs", { action: "reference-stems-status", song_id: id });
        if (active) { setLoaded({ songId: id, status: next }); setPollError(null); }
      } catch (problem) { if (active) setPollError({ songId: id, message: String(problem) }); }
      if (active) timer = setTimeout(refresh, 2500);
    }
    void refresh();
    return () => { active = false; clearTimeout(timer); };
  }, [songId]);
  async function action(name: string) {
    if (!songId || busySong) return;
    setBusySong(songId); setActionError(null);
    try {
      const job = await integration<NonNullable<Status["job"]>>("stems-" + name, { song_id: songId });
      setLoaded(current => current?.songId === songId
        ? { songId, status: { ...current.status, job } }
        : current ?? { songId, status: { available: false, job } });
    } catch (problem) { setActionError({ songId, message: String(problem) }); }
    finally { setBusySong(undefined); }
  }
  const error = actionError?.songId === songId ? actionError?.message : pollError?.songId === songId ? pollError?.message : undefined;
  return { status, pending, error, busy: busySong === songId && !!songId, saved: !!songId, action };
}

export function ReferenceStems({ split, value, onChange, disabled, stemsReady }: {
  split: ReturnType<typeof useReferenceStems>; value: StemMix;
  onChange: (value: Required<StemMix>) => void; disabled: boolean; stemsReady: boolean;
}) {
  const { status, pending, error, busy, saved, action } = split;
  return <details className="song-tool reference-stems">
    <summary>Reference stems{status?.available ? " · ready" : pending ? " · preparing" : ""}</summary>
    {stemsReady && <StemLevelControls value={value} onChange={onChange} disabled={disabled} />}
    <p role="status">{status?.job?.message || (saved ? "Split the retained recording into five groups using Replicate." : "Save the song before splitting its reference.")}</p>
    {status?.error && <p role="alert">{status.error}</p>}
    {error && <p role="alert">{error}</p>}
    {pending ? <button disabled={busy} onClick={() => void action("cancel")}>Cancel split</button> :
      !status?.available && <button disabled={busy || !saved || disabled} onClick={() => void action(status?.job ? "retry" : "start")}>
        {busy ? "Starting…" : status?.job ? "Retry split" : "Split into stems"}</button>}
    <small>Cloud target US$0.25 per attempt. Unlock Song lookup in Setup to start. Completed stems download with practice packs.</small>
  </details>;
}
