import { useEffect, useState, type FormEvent } from "react";
import { Sparkles } from "lucide-react";
import { NavLink } from "react-router-dom";
import { Modal } from "./Modal";
import { integration } from "./openai-client";
import type { SongLibrary } from "./song-types";

type Location = {
  section: string;
  seconds: number | null;
  end: number | null;
  bar: number | null;
  beat: number | null;
};
type Chord = { chord: string; bar: number | null; beat: number | null; duration: number | null };
type Value = string | Location | Chord[] | null;
type Proposal = {
  id: string;
  revision: string;
  status: "running" | "ready" | "applying" | "failed";
  message: string;
  findings: string;
  methods: string[];
  warnings: string[];
  sources: { url: string; title: string }[];
  changes: { label: string; before: Value; after: Value; detail?: string }[];
};
type Scope = {
  songId: string;
  section?: { id: string; name: string };
  revision: string;
  disabled: boolean;
  onSaved: (value: SongLibrary) => void;
};
const decimal = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });

function describe(value: Value) {
  if (value == null) return "Unknown";
  if (typeof value === "string") return value || "Blank";
  if (Array.isArray(value)) {
    return value.length ? (
      <ul className="repair-chords">
        {value.map((row, index) => (
          <li key={index}>
            <strong>{row.chord}</strong>{" · "}
            {row.bar != null && row.beat != null
              ? "bar " + row.bar + ", beat " + decimal.format(row.beat)
              : "unplaced"}
            {row.duration != null && " · " + decimal.format(row.duration) + " beats"}
          </li>
        ))}
      </ul>
    ) : "No chords";
  }
  return [
    value.section,
    value.bar != null && value.beat != null
      ? (value.bar < 1 ? "pickup" : "bar " + value.bar) + ", beat " + decimal.format(value.beat)
      : "unmapped",
    value.seconds != null
      ? decimal.format(value.seconds) + (value.end != null ? "–" + decimal.format(value.end) : "") + " s"
      : null,
  ].filter(Boolean).join(" · ");
}

export function SongRepairButton(props: Scope) {
  const [open, setOpen] = useState(false);
  const label = props.section ? "Ask AI to fix this section" : "Ask AI to fix song";
  return (
    <>
      <button type="button" aria-haspopup="dialog" disabled={props.disabled}
        title={props.disabled ? "Save pending edits and stop playback before starting AI repair." : undefined}
        onClick={() => setOpen(true)}>
        <Sparkles size={16} aria-hidden="true" /> {label}
      </button>
      {open && <RepairDialog {...props} onClose={() => setOpen(false)} />}
    </>
  );
}

function RepairDialog({ songId, section, revision, disabled, onSaved, onClose }: Scope & { onClose: () => void }) {
  const sectionId = section?.id;
  const [prompt, setPrompt] = useState("");
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [action, setAction] = useState<"load" | "start" | "cancel" | "apply" | null>("load");
  const [error, setError] = useState("");
  const activeId = proposal?.status === "running" || proposal?.status === "applying" ? proposal.id : undefined;
  const stale = !!proposal && proposal.revision !== revision;

  useEffect(() => {
    let active = true;
    integration<Proposal | null>("repair-status", { song_id: songId, section_id: sectionId })
      .then((result) => { if (active) setProposal(result); })
      .catch((failure: Error) => { if (active) setError(failure.message); })
      .finally(() => { if (active) setAction(null); });
    return () => { active = false; };
  }, [songId, sectionId]);

  useEffect(() => {
    if (!activeId || action) return;
    let active = true;
    let pending = false;
    const timer = window.setInterval(async () => {
      if (pending) return;
      pending = true;
      try {
        const result = await integration<Proposal | null>("repair-status", { song_id: songId, section_id: sectionId });
        if (active) {
          setProposal(result);
          setError("");
        }
      } catch (failure) {
        if (active) setError(failure instanceof Error ? failure.message : "Could not check repair progress.");
      } finally {
        pending = false;
      }
    }, 1500);
    return () => { active = false; window.clearInterval(timer); };
  }, [activeId, action, songId, sectionId]);

  async function start(event: FormEvent) {
    event.preventDefault();
    if (action || activeId || disabled || !prompt.trim()) return;
    setAction("start");
    setError("");
    try {
      setProposal(await integration<Proposal>("repair-start", {
        song_id: songId, section_id: sectionId, revision, prompt,
      }));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not start AI repair.");
    } finally {
      setAction(null);
    }
  }

  async function finish(apply: boolean) {
    if (!proposal || action || (apply && (stale || disabled))) return;
    setAction(apply ? "apply" : "cancel");
    setError("");
    const payload = { id: proposal.id, song_id: songId, section_id: sectionId, revision };
    try {
      if (apply) {
        onSaved(await integration<SongLibrary>("repair-apply", payload));
        onClose();
      } else {
        await integration<null>("repair-cancel", payload);
        setProposal(null);
      }
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not update the repair proposal.");
    } finally {
      setAction(null);
    }
  }

  return (
    <Modal title={section ? "AI repair · " + section.name : "AI song repair"}
      className="song-repair-dialog" onClose={() => { if (!action || action === "load") onClose(); }}>
      <div>
        <form onSubmit={(event) => void start(event)}>
          <label>
            What would you like fixed?
            <textarea rows={3} maxLength={2000} required value={prompt} disabled={!!activeId || !!action}
              placeholder={section ? "Check where the lyrics start in this section." : "Keep the structure. Remap the lyrics to the right sections."}
              onChange={(event) => setPrompt(event.target.value)} />
          </label>
          <p className="hint">
            OpenAI reads your request and song details. Lyric alignment may send excerpts and saved lyrics to ElevenLabs.
          </p>
          <button type="submit" className="primary" disabled={!!action || !!activeId || disabled || !prompt.trim()}>
            {action === "start" ? "Starting research…" : "Research fix"}
          </button>
        </form>
      </div>
      {error && <p role="alert">{error}{" "}
        {/song lookup|connection|credentials/i.test(error) && <NavLink to="/setup?section=openai">Song lookup settings</NavLink>}
      </p>}
      {action === "load" && <p role="status">Checking for an existing repair…</p>}
      {proposal && (
        <section className="song-repair-results" aria-label="Repair findings">
          <h3>{proposal.status === "ready" ? "Findings" : "Research status"}</h3>
          <p role={proposal.status === "failed" ? "alert" : "status"}>
            {stale ? "The saved library changed. Research the current version before applying." : proposal.message}
          </p>
          {proposal.findings && <p>{proposal.findings}</p>}
          <p className="hint">{proposal.methods.join(" · ")}</p>
          {!!proposal.sources.length && (
            <ul aria-label="Research sources">
              {proposal.sources.map((source) => (
                <li key={source.url}><a href={source.url} target="_blank" rel="noopener noreferrer">{source.title}</a></li>
              ))}
            </ul>
          )}
          {!!proposal.warnings.length && <ul>{proposal.warnings.map((warning, index) => (
            <li key={index}>{warning}</li>
          ))}</ul>}
          {!!proposal.changes.length && (
            <>
              <h4>Proposed changes ({proposal.changes.length})</h4>
              <ol className="repair-changes">
                {proposal.changes.map((change, index) => (
                  <li key={index}>
                    <strong>{change.label}</strong>
                    {change.detail && <p className="hint">{change.detail}</p>}
                    <dl>
                      <div><dt>Current</dt><dd>{describe(change.before)}</dd></div>
                      <div><dt>Proposed</dt><dd>{describe(change.after)}</dd></div>
                    </dl>
                  </li>
                ))}
              </ol>
            </>
          )}
        </section>
      )}
      <div className="dialog-actions">
        <button type="button" disabled={!!action && action !== "load"} onClick={onClose}>Close</button>
        {proposal && proposal.status !== "applying" && (
          <button type="button" disabled={!!action} onClick={() => void finish(false)}>
            {proposal.status === "running" ? "Cancel research" : "Dismiss proposal"}
          </button>
        )}
        {proposal?.status === "ready" && !!proposal.changes.length && (
          <button type="button" className="primary" disabled={!!action || disabled || stale} onClick={() => void finish(true)}>
            {action === "apply" ? "Applying…" : "Apply changes"}
          </button>
        )}
      </div>
    </Modal>
  );
}
