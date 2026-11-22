import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { api } from "./api";
import { SongRepairButton } from "./SongRepair";
import { TimingTimeline, type TimelineDraftChange } from "./TimingTimeline";
import { equalSongValue } from "./song-draft";
import { ranges, type Song, type SongLibrary, type SongOptions } from "./song-types";
import type { TimelineData } from "./timing-timeline";

type Job = {
  id: string;
  status: string;
  message?: string;
  section_ids: string[];
  stale?: boolean;
  timeline?: TimelineData;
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
  canRecoverReference,
  initialLane = "chords",
  mixerOptions,
  mixerStemsReady,
  mixerPreview = false,
  repairDisabled = false,
  onRepairSaved = onSaved,
}: {
  song: Song;
  library: SongLibrary | null;
  onSaved: (v: SongLibrary) => void;
  onDraftChange?: TimelineDraftChange;
  disabled: boolean;
  sectionScope?: SectionScope;
  referenceIssue?: string;
  referenceChecking?: boolean;
  onOpenReference?: (sectionId: string, recover: boolean) => void;
  canRecoverReference?: boolean;
  initialLane?: "chords" | "lyrics";
  mixerOptions?: SongOptions;
  mixerStemsReady?: boolean;
  mixerPreview?: boolean;
  repairDisabled?: boolean;
  onRepairSaved?: (value: SongLibrary) => void;
}) {
  const [job, setJob] = useState<(Job & { openedFor?: string }) | null>(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const [researchJob, setResearchJob] = useState<(Job & { revision: string }) | null>(null);
  const [researchAction, setResearchAction] = useState<"start" | "cancel" | "review" | null>(null);
  const [researchError, setResearchError] = useState("");
  const researchHeading = useId();
  const [chosen, setChosen] = useState(
    sectionScope?.sectionId || song.arrangement?.sections[0]?.id || "",
  );
  const [attempt, setAttempt] = useState(0);
  const ownSave = useRef<string | null>(null);
  const sectionId = song.arrangement?.sections.some((s) => s.id === chosen)
    ? chosen
    : song.arrangement?.sections[0]?.id || "";
  const saved = library?.songs.find((s) => s.id === song.id),
    dirty = !equalSongValue(saved, song);
  // Saving updates the parent song, which briefly rechecks its reference.
  // Keep our just-saved workbench mounted until the check resolves.
  const openKey = `${song.id}:${sectionId}:${library?.revision}:${attempt}`;
  const currentOpen = useRef<string | null>(openKey);
  useLayoutEffect(() => {
    currentOpen.current = openKey;
    return () => { currentOpen.current = null; };
  }, [openKey]);
  const ownRevision = ownSave.current === openKey;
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
      include_timeline: true,
    })
      .then((value) => {
        if (!stopped) setJob({ ...value, openedFor: openKey });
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
    openKey,
  ]);
  const runningResearchId = researchJob?.status === "running" && researchAction !== "cancel"
    ? researchJob.id : null;
  useEffect(() => {
    if (!runningResearchId) return;
    let stopped = false,
      pending = false;
    const timer = setInterval(() => {
      if (pending) return;
      pending = true;
      api<Job>("songs", { action: "timing-repair-status", id: runningResearchId })
        .then((value) => {
          if (!stopped) {
            setResearchJob(current => current?.id === runningResearchId
              ? { ...value, revision: current.revision } : current);
            setResearchError("");
          }
        })
        .catch((e) => {
          if (!stopped) setResearchError(e instanceof Error ? e.message : String(e));
        })
        .finally(() => {
          pending = false;
        });
    }, 1500);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [runningResearchId]);
  async function research(ids: string[]) {
    if (!library) return;
    const { revision } = library;
    setResearchAction("start");
    setResearchError("");
    try {
      const started = await api<Job>("songs", {
        action: "timing-repair-start",
        song_id: song.id,
        section_ids: ids,
        revision,
      });
      setResearchJob({
        ...started, revision,
        message: started.status === "running" ? "Research in progress…" : started.message,
      });
    } catch (e) {
      setResearchError(e instanceof Error ? e.message : String(e));
    } finally {
      setResearchAction(null);
    }
  }
  async function cancel() {
    if (!researchJob) return;
    setResearchAction("cancel");
    setResearchError("");
    try {
      const cancelled = await api<Job>("songs", { action: "timing-repair-cancel", id: researchJob.id });
      setResearchJob({ ...cancelled, revision: researchJob.revision });
    } catch (e) {
      setResearchError(e instanceof Error ? e.message : String(e));
    } finally {
      setResearchAction(null);
    }
  }
  async function reviewSuggestions() {
    if (!researchJob || !library) return;
    setResearchAction("review");
    setResearchError("");
    try {
      const timeline = await api<TimelineData>("songs", {
        action: "timing-repair-timeline",
        id: researchJob.id,
        section_id: sectionId,
        revision: library.revision,
      });
      if (currentOpen.current === openKey) {
        setJob({ ...researchJob, timeline, openedFor: openKey });
        setResearchJob(null);
      }
    } catch (e) {
      setResearchError(e instanceof Error ? e.message : String(e));
    } finally {
      setResearchAction(null);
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
  function renderResearch(draftChanged: boolean, editingLocked: boolean) {
    const running = researchJob?.status === "running";
    const ready = researchJob?.status === "ready" && researchJob.id !== job?.id;
    const stale = researchJob?.stale || researchJob?.revision !== library?.revision;
    const covered = researchJob?.section_ids.includes(sectionId);
    const startDisabled = editingLocked || mixerPreview || !!researchAction || running;
    const message = researchAction === "start" ? "Starting research…"
      : researchAction === "cancel" ? "Cancelling research…"
      : researchAction === "review" ? "Preparing suggestions for review…"
      : ready && stale ? "The saved song changed. Run research again for the current version."
      : ready && !covered ? "Research is ready for another section. Choose that section to review it."
      : ready && draftChanged ? "Undo your timeline edits to review these suggestions, or save your edits and run research again."
      : ready ? "Suggestions are ready to review."
      : researchJob?.status !== "ready" ? researchJob?.message : undefined;
    return (
      <section className="tw-panel" aria-labelledby={researchHeading}>
        <h3 id={researchHeading}>Research new suggestions</h3>
        <p className="hint">Lyric excerpts go to ElevenLabs. Chord analysis runs locally.</p>
        <div className="tw-tools">
          <button type="button" disabled={startDisabled} onClick={() => void research([sectionId])}>
            Research this section
          </button>
          {combined.length > 1 && (
            <button type="button" disabled={startDisabled} onClick={() => void research(combined)}>
              Research these sections together
            </button>
          )}
        </div>
        {message && <p role={researchJob?.status === "failed" || researchJob?.status === "interrupted" ? "alert" : "status"}>{message}</p>}
        {researchError && <p role="alert">{researchError}</p>}
        {running && (
          <button type="button" disabled={!!researchAction} onClick={() => void cancel()}>Cancel research</button>
        )}
        {ready && !stale && covered && (
          <button type="button" disabled={editingLocked || mixerPreview || !!researchAction || draftChanged}
            onClick={() => void reviewSuggestions()}>
            Review suggestions
          </button>
        )}
      </section>
    );
  }
  return (
    <div className="timing-repair" role="region" aria-label="Section timeline">
      {library && saved && sectionId && (
        <div className="timeline-ai-repair">
          <SongRepairButton key={sectionId} songId={song.id} revision={library.revision}
            section={saved.arrangement?.sections.find(s => s.id === sectionId) ??
              { id: sectionId, name: "Section" }}
            disabled={disabled || dirty || mixerPreview || repairDisabled} onSaved={onRepairSaved} />
        </div>
      )}
      {choices.length === 1 && (
        <p className="hint timeline-bar-range">{choices[0].start == null || choices[0].end == null
          ? "Bar range unknown"
          : `Bars ${choices[0].start}–${choices[0].end}`}</p>
      )}
      {choices.length > 1 && (
        <label>
          Timeline section
          <select
            value={sectionId}
            disabled={locked || mixerPreview || !!researchAction || !!runningResearchId}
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
            <button onClick={() => onOpenReference(sectionId, !!canRecoverReference)}>
              {canRecoverReference ? "Recover section timing" : "Open reference controls"}
            </button>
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
        job.section_ids.includes(sectionId) &&
        (job.openedFor === openKey || ownRevision) &&
        library &&
        !dirty &&
        (!referenceChecking || ownRevision) &&
        !referenceIssue && (
          <TimingTimeline
            jobId={job.id}
            sectionId={sectionId}
            revision={library.revision}
            disabled={locked || researchAction === "review"}
            initialData={job.openedFor === openKey ? job.timeline : undefined}
            onSaved={(value) => {
              ownSave.current = `${song.id}:${sectionId}:${value.revision}:${attempt}`;
              onSaved(value);
            }}
            initialLane={initialLane}
            onDraftChange={onDraftChange}
            renderResearch={renderResearch}
            mixerOptions={mixerOptions}
            mixerStemsReady={mixerStemsReady ?? !!song._reference_stems}
          />
        )}
      {error && (
        <p role="alert">
          {error}{" "}
          <button onClick={() => setAttempt((n) => n + 1)}>
            Retry timeline
          </button>
          {onOpenReference && /reference|alignment|map/i.test(error) && (
            <button onClick={() => onOpenReference(sectionId, /beat map rebuilt|continuous reference beats/i.test(error))}>
              {/beat map rebuilt|continuous reference beats/i.test(error) ? "Recover section timing" : "Open reference controls"}
            </button>
          )}
        </p>
      )}
    </div>
  );
}
