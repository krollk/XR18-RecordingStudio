import { useToastNotice } from "./Feedback";
import { useEffect, useState } from "react";
import { integration } from "./openai-client";
import type { Song } from "./song-types";

const STORAGE = "xr18-local-audio-job";
const terminal = new Set(["ready", "needs_attention", "cancelled", "failed"]);
type Job = { id: string; status: string; message: string; song?: Song };

export function LocalAudioResearch({ title, artist, recording, initial, onResult }: {
  title: string; artist: string; recording: string; initial: Song | null;
  onResult: (song: Song) => void;
}) {
  const [available, setAvailable] = useState(false);
  const [id, setId] = useState(() => localStorage.getItem(STORAGE) || "");
  const [job, setJob] = useState<Job | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useToastNotice(error, "error");
  useEffect(() => {
    let live = true;
    setAvailable(false);
    if (initial?.source_map && title.trim() && artist.trim())
      integration<{ available: boolean; latest_job_id?: string | null }>("local-options", { title, artist, recording })
        .then(value => { if (live) {
          setAvailable(value.available);
          const discovered = value.latest_job_id;
          if (discovered) setId(current => current || discovered);
        } }).catch(() => {});
    return () => { live = false; };
  }, [title, artist, recording, initial]);
  useEffect(() => { if (id) localStorage.setItem(STORAGE, id); }, [id]);
  useEffect(() => {
    if (!id) return;
    let live = true;
    let timer: number | undefined;
    const poll = async () => {
      try {
        const value = await integration<Job>("local-status", { job_id: id });
        if (!live) return;
        setJob(value);
        setError("");
        if (!terminal.has(value.status)) timer = window.setTimeout(poll, 5000);
      } catch (failure) {
        if (live) {
          setError(failure instanceof Error ? failure.message : "Could not read local analysis progress.");
          timer = window.setTimeout(poll, 10000);
        }
      }
    };
    void poll();
    return () => { live = false; window.clearTimeout(timer); };
  }, [id, job?.status]);
  async function action(operation: string) {
    setBusy(true); setError("");
    try {
      const jobId = id || crypto.randomUUID();
      const value = await integration<Job>(operation, { job_id: jobId,
        ...(operation === "local-start" ? { title, artist, recording, source_map: initial?.source_map,
          baseline_job_id: initial?.audio_baseline_job_id } : {}) });
      localStorage.setItem(STORAGE, jobId);
      setId(jobId); setJob(value);
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Local analysis failed."); }
    finally { setBusy(false); }
  }
  if (!available && !id) return null;
  return <section className="song-audio-research" aria-label="Pi audio timing verification">
    <h3>Check album audio on the Pi</h3>
    <p>Automatically retrieves the official digital Beggars Banquet recording and compares it with the saved lyrics and chart.
      No upload, API credit, key unlock or PC is needed. The Pi may take several hours.</p>
    {!id && <button type="button" className="primary" disabled={busy || !available}
      onClick={() => void action("local-start")}>Analyse on Pi · no API credit</button>}
    {job && <>
      <p role="status">{job.message}</p>
      {job.status === "ready" && job.song && <button type="button" className="primary"
        onClick={() => onResult(job.song!)}>Review Pi audio draft</button>}
      {job.song?.audio_quality && <details>
        <summary>Timing evidence and remaining checks</summary>
        <p>Lyric lines needing review: {(job.song.audio_quality.lyric_measurements || [])
          .filter(item => item.status !== "corroborated").map(item => item.index + 1).join(", ") || "None"}.</p>
        <p>{(job.song.audio_quality.chord_measurements || []).filter(item => item.status !== "corroborated").length}
          {" "}chord events remain estimated or unmeasured. Chord voicings and lyric word endings are not verified.</p>
      </details>}
      {job.status === "needs_attention" && <button type="button" disabled={busy}
        onClick={() => void action("local-resume")}>Resume cached analysis</button>}
      {!terminal.has(job.status) && <button type="button" disabled={busy}
        onClick={() => void action("local-cancel")}>Cancel Pi analysis</button>}
      {terminal.has(job.status) && <button type="button" onClick={() => {
        localStorage.removeItem(STORAGE); setId(""); setJob(null); setError("");
      }}>Dismiss local job</button>}
    </>}
    {id && !job && <p role="status">Checking local analysis…</p>}
    {id && !job && error === "Local analysis job not found." && <button type="button" onClick={() => {
      localStorage.removeItem(STORAGE); setId(""); setError("");
    }}>Clear missing local job</button>}
    <p className="hint">Progress is saved on the Pi and resumes after a restart. Analysis pauses during recording.
      Agreement checks do not guarantee every cue; the draft identifies uncertain timings.</p>
  </section>;
}
