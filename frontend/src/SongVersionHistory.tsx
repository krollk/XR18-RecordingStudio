import { useToastNotice } from "./Feedback";
import { useEffect, useState } from "react";
import { api } from "./api";
import { Modal } from "./Modal";
import type { SongLibrary } from "./song-types";

const labels = { legacy: "Legacy", minor: "Minor", major: "Major", recovery: "Recovery", restore: "Restored" };
const sidecarLabels: Record<string, string> = {
  beat_map: "beat map", alignment: "saved alignment", listening_checks: "checks by ear", legacy_checks: "older checks by ear",
};

type Version = {
  id: string;
  kind: keyof typeof labels;
  at: string | null;
  title: string;
  bpm: number | null;
  section?: string;
  lanes?: string[];
  reason?: string;
  source?: string;
};
type Preview = Version & {
  revision: string;
  basis: string;
  audio: "none" | "retained" | "missing";
  reference: string[];
  sections: number;
  approved: {chords: number; lyrics: number};
};

export function SongVersionHistory({ songId, canRestore, onRestore, onClose }: {
  songId: string;
  canRestore: boolean;
  onRestore: (library: SongLibrary) => void;
  onClose: () => void;
}) {
  const [versions, setVersions] = useState<Version[] | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useToastNotice(error, "error");
  const [confirm, setConfirm] = useState(false);

  useEffect(() => {
    let live = true;
    api<{ versions: Version[] }>("songs", { action: "version-list", song_id: songId })
      .then(value => { if (live) setVersions(value.versions); })
      .catch(e => { if (live) setError(e.message); });
    return () => { live = false; };
  }, [songId]);

  async function select(version: Version) {
    setBusy(true); setError(""); setConfirm(false); setPreview(null);
    try {
      setPreview(await api<Preview>("songs", { action: "version-preview", song_id: songId, version_id: version.id }));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally { setBusy(false); }
  }

  async function restore(selected: Preview) {
    setBusy(true); setError("");
    try {
      onRestore(await api<SongLibrary>("songs", { action: "version-restore", song_id: songId,
        version_id: selected.id, revision: selected.revision, basis: selected.basis, song_only: selected.audio === "missing" }));
    } catch (e) {
      setConfirm(false);
      setError(e instanceof Error ? e.message : String(e));
    } finally { setBusy(false); }
  }

  return <Modal title="Version history" onClose={() => { if (!busy) onClose(); }}>
    <p>Restore a checkpoint to this song only. The current saved song will also be kept in history.</p>
    {!versions && !error && <p role="status">Loading version history…</p>}
    {versions?.length === 0 && <p>No checkpoints yet.</p>}
    {versions?.length ? <ul className="song-version-list">
      {versions.map(v => <li key={v.id}>
        <button type="button" disabled={busy} aria-pressed={preview?.id === v.id} onClick={() => void select(v)}>
          <strong>{labels[v.kind]}</strong> · {v.at ? new Date(v.at).toLocaleString() : "Date unavailable"} · {v.bpm ?? "Unknown"} BPM
          {v.section && ` · ${v.section}`}{v.lanes?.length ? ` (${v.lanes.join(" and ")})` : ""}
          {v.reason && ` · ${v.reason}`}{v.source && ` · ${v.source.slice(0, 8)}`}
        </button>
      </li>)}
    </ul> : null}
    {preview && <div className="notice">
      <strong>{preview.title} · {preview.bpm ?? "Unknown"} BPM · {preview.sections} sections</strong>
      <p>Approved lanes: {preview.approved.chords} chord · {preview.approved.lyrics} lyric.</p>
      <p>{preview.kind === "legacy" ? "Legacy: the old undo journal did not archive reference timing. Compatible data available now: " : "Archived reference data: "}
        {preview.reference.map(key => sidecarLabels[key] ?? key).join(", ") || "none"}.</p>
      <p>{preview.audio === "missing" ? "The original reference recording is missing or failed verification. You can restore the song and its lane approvals without activating reference timing." :
        preview.audio === "retained" ? "The original reference recording is available." : "This checkpoint has no identified recording."}</p>
      {!canRestore && <p>Stop playback and save or discard pending edits before restoring.</p>}
      {confirm && <p>Confirm restoring this version as the current saved song.</p>}
    </div>}
    <div className="actions">
      {preview && <button type="button" className="primary" disabled={!canRestore || busy} onClick={() => {
        if (confirm) void restore(preview);
        else setConfirm(true);
      }}>{confirm ? (preview.audio === "missing" ? "Confirm song-only restore" : "Confirm restore") : "Restore this version"}</button>}
      <button type="button" disabled={busy} onClick={() => confirm ? setConfirm(false) : onClose()}>{confirm ? "Cancel restore" : "Close"}</button>
    </div>
  </Modal>;
}
