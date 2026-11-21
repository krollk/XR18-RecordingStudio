import { useToastNotice } from "./Feedback";
import { useEffect, useState } from "react";
import { integration } from "./openai-client";

type Result = { model: string; stage: string; status: string; seconds?: number;
  usage?: { input_tokens?: number; output_tokens?: number; total_tokens?: number } };
type Job = { id: string; status: string; message: string; results: Result[] };
const STORAGE = "xr18-cloud-audio-test";

export function CloudAudioResearch() {
  const [id, setId] = useState(() => localStorage.getItem(STORAGE) || "");
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState("");
  useToastNotice(error, "error");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!id) return;
    let live = true;
    let timer: number | undefined;
    async function poll() {
      try {
        const value = await integration<Job>("cloud-status", { job_id: id });
        if (!live) return;
        setJob(value); setError("");
        if (value.status === "running") timer = window.setTimeout(poll, 3000);
      } catch (failure) {
        if (live) setError(failure instanceof Error ? failure.message : "Cloud status unavailable.");
      }
    }
    void poll();
    return () => { live = false; window.clearTimeout(timer); };
  }, [id, job?.status]);
  async function start(resume = false) {
    setBusy(true); setError("");
    const next = resume ? id : crypto.randomUUID();
    try {
      const value = await integration<Job>("cloud-start", { job_id: next, mode: "cloud-timing", resume });
      localStorage.setItem(STORAGE, next); setId(next); setJob(value);
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Cloud test could not start."); }
    finally { setBusy(false); }
  }
  return <section className="song-audio-research" aria-label="Cloud audio test">
    <h3>Cloud audio analysis · Sympathy for the Devil</h3>
    <p>The Pi automatically sends the official digital album recording and sourced lyrics and chords to OpenAI.
      A short excerpt must pass the measurement checks before full-song analysis runs in the cloud.
      Astra 6 and Sol 6.1 are compared using the same evidence. API and cloud compute charges apply.</p>
    <button type="button" className="primary" disabled={busy || job?.status === "running"}
      onClick={() => void start()}>Analyse album audio in cloud</button>
    {job && ["interrupted","needs_attention","failed"].includes(job.status) && <button type="button" disabled={busy}
      onClick={() => void start(true)}>Resume saved cloud job</button>}
    {job && <>
      <p role="status">{job.message}</p>
      {job.results.length > 0 && <table><thead><tr><th>Model</th><th>Test</th><th>Result</th><th>Tokens</th></tr></thead>
        <tbody>{job.results.map((row, i) => <tr key={i}><td>{row.model}</td><td>{row.stage}</td>
          <td>{row.status}</td><td>{row.usage?.total_tokens ?? "—"}</td></tr>)}</tbody></table>}
    </>}
  </section>;
}
