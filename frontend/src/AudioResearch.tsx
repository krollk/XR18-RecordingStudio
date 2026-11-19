import { useToastNotice } from "./Feedback";
import { useEffect, useState } from "react";
import { NavLink } from "react-router-dom";
import { integration, type Connection } from "./openai-client";
import type { Song } from "./song-types";

type Job = {
  id: string;
  status: string;
  message: string;
  session_id?: string;
  song?: Song;
  assessment?: { text_rows: number; chord_events: number; status: string };
};
const STORAGE = "xr18-song-agent-job";
const finished = new Set([
  "ready",
  "incomplete",
  "failed",
  "cancelled",
  "needs_attention",
]);

export function AudioResearch({
  title,
  artist,
  recording,
  initial,
  onResult,
  onClose,
}: {
  title: string;
  artist: string;
  recording: string;
  initial: Song | null;
  onResult: (song: Song) => void;
  onClose: () => void;
}) {
  const [id, setId] = useState(() => localStorage.getItem(STORAGE) || "");
  const [job, setJob] = useState<Job | null>(null);
  const [connection, setConnection] = useState<Connection | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useToastNotice(error, "error");
  useEffect(() => {
    integration<Connection>("status")
      .then(setConnection)
      .catch(() => {});
  }, []);
  useEffect(() => {
    if (!id) return;
    let live = true;
    let timer: number | undefined;
    const poll = async () => {
      try {
        const next = await integration<Job>("agent-status", { job_id: id });
        if (!live) return;
        setJob(next);
        setError("");
        if (!finished.has(next.status)) timer = window.setTimeout(poll, 5000);
      } catch (failure) {
        if (live) {
          setError(
            failure instanceof Error
              ? failure.message
              : "Could not read analysis progress.",
          );
          timer = window.setTimeout(poll, 10000);
        }
      }
    };
    void poll();
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [id]);
  async function action(operation: string) {
    setBusy(true);
    setError("");
    try {
      const jobId = id || crypto.randomUUID();
      if (!id) {
        localStorage.setItem(STORAGE, jobId);
        setId(jobId);
      }
      const result = await integration<Job>(operation, {
        job_id: jobId,
        ...(operation === "agent-start"
          ? {
              title,
              artist,
              recording,
              source_map: initial?.source_map || null,
            }
          : {}),
      });
      setJob(result);
    } catch (failure) {
      setError(
        failure instanceof Error ? failure.message : "Analysis request failed.",
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <section
      className="song-audio-research"
      aria-label="Audio timing verification"
    >
      <h3>Hosted audio analysis</h3>
      <p>
        The Pi calls your saved OpenAI agent to find the official album
        recording, analyse its audio, and check lyric and chord timing. No MP3
        upload or PC is needed. This uses API credit and may take a long time.
      </p>
      {!connection?.unlocked && (
        <p className="notice">
          <NavLink to="/setup?section=openai" onClick={onClose}>
            Unlock song lookup
          </NavLink>{" "}
          to start, resume or cancel analysis.
        </p>
      )}
      {!id && (
        <button
          type="button"
          className="primary"
          disabled={
            busy || !title.trim() || !artist.trim() || !connection?.unlocked
          }
          onClick={() => void action("agent-start")}
        >
          Analyse album audio · uses API credit
        </button>
      )}
      {job && (
        <>
          <p role="status">{job.message}</p>
          {job.session_id && (
            <p>
              <a
                href={`https://platform.openai.com/agents/agent_6af4f84cc1148191ae8ab01792871d23/sessions/${encodeURIComponent(job.session_id)}?project_id=proj_6AaJeYo9tlpWAaFs5YvnsMal`}
                target="_blank"
                rel="noreferrer"
              >
                Open hosted run
              </a>
            </p>
          )}
          {job.assessment && (
            <p>
              {job.assessment.text_rows} lyric rows ·{" "}
              {job.assessment.chord_events} chord events ·{" "}
              {job.assessment.status}. Review the evidence and remaining
              uncertainty before saving.
            </p>
          )}
          {job.status === "ready" && job.song && (
            <button
              type="button"
              className="primary"
              onClick={() => onResult(job.song!)}
            >
              Review audio-analysed draft
            </button>
          )}
          {job.status === "resume_required" && (
            <button
              type="button"
              disabled={busy || !connection?.unlocked}
              onClick={() => void action("agent-resume")}
            >
              Resume existing analysis
            </button>
          )}
          {!finished.has(job.status) && (
            <button
              type="button"
              disabled={busy || !connection?.unlocked}
              onClick={() => void action("agent-cancel")}
            >
              Cancel analysis
            </button>
          )}
          {finished.has(job.status) && (
            <button
              type="button"
              onClick={() => {
                localStorage.removeItem(STORAGE);
                setId("");
                setJob(null);
              }}
            >
              Dismiss completed job
            </button>
          )}
        </>
      )}
      {id && !job && <p role="status">Checking the saved analysis job…</p>}
      {!job && error === "Analysis job not found." && (
        <button
          type="button"
          onClick={() => {
            localStorage.removeItem(STORAGE);
            setId("");
            setError("");
          }}
        >
          Clear missing job reference
        </button>
      )}
      <p className="hint">
        The job continues when this dialog closes. A Pi restart requires an
        unlock to resume monitoring the same hosted job.
      </p>
    </section>
  );
}
