import { useContext, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { api } from "./api";
import { SongRepairButton } from "./SongRepair";
import { TimingTimeline, type TimelineDraftChange, type TimelineResearchControls } from "./TimingTimeline";
import { TimelineHeadingTarget } from "./TimelineDialog";
import { equalSongValue } from "./song-draft";
import { ranges, type Song, type SongLibrary, type SongOptions } from "./song-types";
import type { TimelineData, TimelineDraft, TimelineResearch } from "./timing-timeline";

type Job = {
  id: string;
  status: string;
  message?: string;
  section_ids: string[];
  stale?: boolean;
  timeline?: TimelineData;
  has_research?: boolean;
  legacy_draft_baseline?: TimelineDraft;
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
  sectionGaps,
  timelineDirty,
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
  sectionGaps?: { previous: string; following: string }[];
  timelineDirty?: boolean;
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
  const setHeading = useContext(TimelineHeadingTarget);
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
  const entries = ranges(song);
  const index = entries.findIndex(entry => entry.section.id === sectionId);
  const entry = entries[index];
  const meter = entry?.section.meter || song.meter;
  const bpm = entry?.section.bpm || song.bpm;
  const heading = entry ? `Timeline · ${song.title}, section ${index + 1}, ${entry.section.name || "Unnamed section"} · ` +
    `${entry.start != null && entry.end != null ? `Bars ${entry.start}–${entry.end}` : "Bar range unknown"} · ` +
    `${meter || "Meter unknown"} · ${bpm == null ? "Tempo unknown" : `${Math.round(bpm)} BPM`}` : `Timeline · ${song.title}`;
  useLayoutEffect(() => { setHeading?.(heading); }, [setHeading, heading]);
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
      view: "saved",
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
  const readyJob = researchJob?.status === "ready" ? researchJob
    : job?.has_research ? { ...job, revision: library?.revision } : null;
  async function reviewSuggestions(show: TimelineResearchControls["show"]) {
    if (!readyJob || !library) return;
    setResearchAction("review");
    setResearchError("");
    try {
      const proposal = await api<TimelineResearch>("songs", {
        action: "timing-repair-timeline",
        id: readyJob.id,
        section_id: sectionId,
        revision: library.revision,
        view: "preview",
      });
      if (currentOpen.current === openKey) {
        setResearchError(show(proposal, readyJob.id));
      }
    } catch (e) {
      setResearchError(e instanceof Error ? e.message : String(e));
    } finally {
      setResearchAction(null);
    }
  }
  const combined = sectionScope?.combinedIds || [sectionId];
  const choices = sectionScope
    ? entries.filter(
        (e) =>
          combined.includes(e.section.id) ||
          job?.section_ids.includes(e.section.id) || researchJob?.section_ids.includes(e.section.id),
      )
    : entries;
  function renderResearch({ draftChanged, locked: editingLocked, preview, show, apply, cancel: cancelPreview }: TimelineResearchControls) {
    const running = researchJob?.status === "running";
    const ready = !!readyJob && !running;
    const stale = readyJob?.stale || readyJob?.revision !== library?.revision;
    const covered = readyJob?.section_ids.includes(sectionId);
    const startDisabled = editingLocked || preview || mixerPreview || !!researchAction || running;
    const message = researchAction === "start" ? "Starting research…"
      : researchAction === "cancel" ? "Cancelling research…"
      : researchAction === "review" ? "Preparing suggestions for review…"
      : ready && stale ? "The saved song changed. Run research again for the current version."
      : ready && !covered ? "Research is ready for another section. Choose that section to review it."
      : preview ? "Listen to the preview, then apply it to the draft or cancel."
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
          {library && saved && sectionId && (
            <SongRepairButton key={sectionId} songId={song.id} revision={library.revision}
              section={saved.arrangement?.sections.find(s => s.id === sectionId) ?? { id: sectionId, name: "Section" }}
              disabled={startDisabled || draftChanged || repairDisabled} onSaved={onRepairSaved} />
          )}
        </div>
        {message && <p role={researchJob?.status === "failed" || researchJob?.status === "interrupted" ? "alert" : "status"}>{message}</p>}
        {researchError && <p role="alert">{researchError}</p>}
        {running && (
          <button type="button" disabled={!!researchAction} onClick={() => void cancel()}>Cancel research</button>
        )}
        {ready && !stale && covered && !preview && (
          <button type="button" disabled={editingLocked || !!researchAction}
            onClick={() => void reviewSuggestions(show)}>
            Review suggestions
          </button>
        )}
        {preview && <div className="tw-tools">
          <button type="button" className="primary" disabled={editingLocked} onClick={apply}>Apply preview</button>
          <button type="button" onClick={cancelPreview}>Cancel preview</button>
        </div>}
      </section>
    );
  }
  return (
    <div className="timing-repair" role="region" aria-label="Section timeline">
      {!setHeading && <h3 className="timeline-track-heading" title={heading}>{heading}</h3>}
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
      {sectionGaps?.some(gap => gap.previous === sectionId || gap.following === sectionId) && onOpenReference && (
        <p>Measured bars are missing at this section boundary.{" "}
          <button type="button" disabled={locked || !!timelineDirty || !canRecoverReference || mixerPreview}
            onClick={() => onOpenReference(sectionId, true)}>Review gap between sections</button>
          {timelineDirty && " Finish your timeline edits before reviewing the gap."}
        </p>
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
            songId={song.id}
            jobId={job.id}
            sectionId={sectionId}
            revision={library.revision}
            disabled={locked || researchAction === "review"}
            initialData={job.openedFor === openKey ? job.timeline : undefined}
            legacyDraftBaseline={job.legacy_draft_baseline}
            onSaved={(value, usedJobId) => {
              ownSave.current = `${song.id}:${sectionId}:${value.revision}:${attempt}`;
              if (usedJobId === researchJob?.id) {
                setJob({ ...researchJob, has_research: true });
                setResearchJob(current => current?.id === usedJobId ? { ...current, revision: value.revision } : current);
              }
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
