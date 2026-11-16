import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { TimingTimeline, type TimelineDraftChange } from "./TimingTimeline";
import type { ChordClipboard } from "./timing-timeline";
import { equalSongValue } from "./song-draft";
import { ranges, type Song, type SongLibrary } from "./song-types";

type Job = {
  id: string;
  status: string;
  message: string;
  section_ids: string[];
  stale?: boolean;
};
type SectionScope = { sectionId: string; combinedIds: string[] };

export function TimingRepair({
  song,
  library,
  onSaved,
  onDraftChange,
  disabled,
  sectionScope,
  referenceIssue,
  referenceChecking = false,
  onOpenReference,
  initialLane = "chords",
  clipboard,
}: {
  song: Song;
  library: SongLibrary | null;
  onSaved: (v: SongLibrary) => void;
  onDraftChange?: TimelineDraftChange;
  disabled: boolean;
  sectionScope?: SectionScope;
  referenceIssue?: string;
  referenceChecking?: boolean;
  onOpenReference?: () => void;
  initialLane?: "chords" | "lyrics";
  clipboard: ChordClipboard;
}) {
  const [job, setJob] = useState<Job | null>(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const [chosen, setChosen] = useState(
    sectionScope?.sectionId || song.arrangement?.sections[0]?.id || "",
  );
  const [attempt, setAttempt] = useState(0);
  const [saveNotice, setSaveNotice] = useState("");
  const ownSave = useRef<string | null>(null);
  const sectionId = song.arrangement?.sections.some((s) => s.id === chosen)
    ? chosen
    : song.arrangement?.sections[0]?.id || "";
  const saved = library?.songs.find((s) => s.id === song.id),
    dirty = !equalSongValue(saved, song);
  // Saving updates the parent song, which briefly rechecks its reference.
  // Keep our just-saved workbench mounted until the check resolves.
  const ownRevision = ownSave.current === `${song.id}:${sectionId}:${library?.revision}:${attempt}`;
  const locked = disabled || dirty || busy || referenceChecking;
  useEffect(() => {
    if (!library || !sectionId || dirty || disabled || referenceIssue || referenceChecking || ownRevision) return;
    let stopped = false;
    setBusy(true);
    setError("");
    setJob(null);
    api<Job>("songs", {
      action: "timing-repair-timeline-open",
      song_id: song.id,
      section_id: sectionId,
      revision: library.revision,
    })
      .then((value) => {
        if (!stopped) setJob(value);
      })
      .catch((e) => {
        if (!stopped) setError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        if (!stopped) setBusy(false);
      });
    return () => {
      stopped = true;
    };
  }, [
    song.id,
    sectionId,
    library?.revision,
    dirty,
    disabled,
    referenceIssue,
    referenceChecking,
    ownRevision,
    attempt,
  ]);
  useEffect(() => {
    if (job?.status !== "running") return;
    let stopped = false,
      pending = false;
    const timer = setInterval(() => {
      if (pending) return;
      pending = true;
      api<Job>("songs", { action: "timing-repair-status", id: job.id })
        .then((value) => {
          if (!stopped) setJob(value);
        })
        .catch((e) => {
          if (!stopped) setError(String(e));
        })
        .finally(() => {
          pending = false;
        });
    }, 1500);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [job?.id, job?.status]);
  async function research(ids: string[]) {
    setBusy(true);
    setError("");
    try {
      setJob(
        await api<Job>("songs", {
          action: "timing-repair-start",
          song_id: song.id,
          section_ids: ids,
          revision: library?.revision,
        }),
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  async function cancel() {
    setBusy(true);
    try {
      await api("songs", { action: "timing-repair-cancel", id: job?.id });
      setAttempt((n) => n + 1);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  const entries = ranges(song),
    combined = sectionScope?.combinedIds || [sectionId];
  const choices = sectionScope
    ? entries.filter(
        (e) =>
          combined.includes(e.section.id) ||
          job?.section_ids.includes(e.section.id),
      )
    : entries;
  return (
    <section className="timing-repair" aria-label="Section timeline">
      {saveNotice && <p role="status">{saveNotice}</p>}
      {choices.length > 1 && (
        <label>
          Timeline section
          <select
            value={sectionId}
            disabled={locked || job?.status === "running"}
            onChange={(e) => setChosen(e.target.value)}
          >
            {choices.map(({ section, start, end }) => (
              <option key={section.id} value={section.id}>
                {section.name}
                {start != null && end != null ? ` · bars ${start}–${end}` : ""}
              </option>
            ))}
          </select>
        </label>
      )}
      {dirty && (
        <p role="status">Save the song to open this section’s timeline.</p>
      )}
      {disabled && !dirty && (
        <p role="status">Stop playback to edit the timeline.</p>
      )}
      {referenceIssue && (
        <p role="status">
          {referenceIssue}{" "}
          {onOpenReference && (
            <button onClick={onOpenReference}>Open reference controls</button>
          )}
        </p>
      )}
      {referenceChecking && !ownRevision && <p role="status">Checking the reference recording…</p>}
      {busy && !job && <p role="status">Opening section timeline…</p>}
      {job?.stale && (
        <p role="alert">
          The saved song changed.{" "}
          <button onClick={() => setAttempt((n) => n + 1)}>
            Reload timeline
          </button>
        </p>
      )}
      {job?.status === "ready" &&
        !job.stale &&
        library &&
        !dirty &&
        (!referenceChecking || ownRevision) &&
        !referenceIssue && (
          <TimingTimeline
            jobId={job.id}
            sectionId={sectionId}
            revision={library.revision}
            disabled={locked}
            onSaved={(value) => {
              ownSave.current = `${song.id}:${sectionId}:${value.revision}:${attempt}`;
              setSaveNotice("Review saved to the song. Closing this editor keeps your changes.");
              onSaved(value);
            }}
            initialLane={initialLane}
            clipboard={clipboard}
            onDraftChange={onDraftChange}
          />
        )}
      {job?.status === "running" && (
        <p role="status">
          {job.message}{" "}
          <button disabled={busy} onClick={cancel}>
            Cancel research
          </button>
        </p>
      )}
      {job && ["failed", "interrupted"].includes(job.status) && (
        <p role="alert">
          {job.message}{" "}
          <button onClick={() => setAttempt((n) => n + 1)}>
            Return to saved timeline
          </button>
        </p>
      )}
      {error && (
        <p role="alert">
          {error}{" "}
          <button onClick={() => setAttempt((n) => n + 1)}>
            Retry timeline
          </button>
          {onOpenReference && /reference|alignment|map/i.test(error) && (
            <button onClick={onOpenReference}>Open reference controls</button>
          )}
        </p>
      )}
      <details className="timeline-research-options">
        <summary>Research new suggestions</summary>
        <p className="hint">
          Optional: lyric excerpts go to ElevenLabs; chord analysis runs
          locally. Results open in this timeline for review.
        </p>
        <button
          disabled={
            locked || !library || !!referenceIssue || job?.status === "running"
          }
          onClick={() => research([sectionId])}
        >
          Research this section
        </button>
        {combined.length > 1 && (
          <button
            disabled={
              locked ||
              !library ||
              !!referenceIssue ||
              job?.status === "running"
            }
            onClick={() => research(combined)}
          >
            Research these sections together
          </button>
        )}
      </details>
    </section>
  );
}
