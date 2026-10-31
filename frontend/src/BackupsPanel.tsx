import { useEffect, useState } from "react";
import { NavLink } from "react-router-dom";
import { useApp } from "./store";
import { api } from "./api";
import { Modal } from "./Modal";
import type { Take } from "./types";
type Snapshot = {
  id: string;
  created_at: string;
  verified_at: string;
  takes: Take[];
};
export function BackupNotice() {
  const { status } = useApp();
  const b = status?.backups;
  useEffect(() => {
    void api("backup-check", {}).catch(() => {});
  }, []);
  return b?.path && !b.available ? (
    <div className="notice" role="status">
      Saved backup storage is unavailable: {b.message}.{" "}
      <NavLink to="/setup?section=storage">Check backup settings</NavLink>
    </div>
  ) : null;
}
export function BackupsPanel() {
  const { status: s, busy, connected, run } = useApp();
  const b = s?.backups;
  const [path, setPath] = useState<string | null>(null),
    [enabled, setEnabled] = useState<boolean | null>(null),
    [snapshots, setSnapshots] = useState<Snapshot[]>([]),
    [restore, setRestore] = useState<{ snapshot: string; take: Take } | null>(
      null,
    ),
    [destination, setDestination] = useState("");
  const disabled = !connected || !!busy || s?.state !== "idle";
  async function list() {
    const r = await run<{ snapshots: Snapshot[] }>("backup-list", {});
    if (r) setSnapshots(r.snapshots);
  }
  return (
    <section className="backup-panel">
      <div className="section-heading">
        <div>
          <span className="eyebrow">PROTECT YOUR RECORDINGS</span>
          <h2>Verified backups</h2>
        </div>
        <span className="badge">{b?.enabled ? "Enabled" : "Disabled"}</span>
      </div>
      <p>
        Copy completed takes to a separate mounted drive or NAS. Each file is
        read back and checked before the snapshot is marked verified. Audio,
        sections, notes, playlists and show checklists are included.
      </p>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          if (
            await run("backup-settings", {
              path: path ?? b?.path ?? "",
              enabled: enabled ?? b?.enabled ?? false,
            })
          ) {
            setPath(null);
            setEnabled(null);
            setSnapshots([]);
          }
        }}
      >
        <label>
          Backup drive or NAS mount
          <input
            placeholder="/mnt/xr18-backup"
            value={path ?? b?.path ?? ""}
            disabled={disabled}
            onChange={(e) => setPath(e.target.value)}
          />
        </label>
        <p className="hint">
          Choose an existing mount under /mnt or /media with write access for
          the recorder. The recording drive and Pi system card cannot be backup
          destinations.
        </p>
        <label className="check">
          <input
            type="checkbox"
            checked={enabled ?? b?.enabled ?? false}
            disabled={disabled}
            onChange={(e) => setEnabled(e.target.checked)}
          />
          Enable backups
        </label>
        <div className="actions">
          <button disabled={disabled}>Save backup settings</button>
          <button
            type="button"
            disabled={disabled}
            onClick={() => run("backup-check")}
          >
            Check storage
          </button>
        </div>
      </form>
      <p
        className={b?.path && !b.available ? "error-text" : "hint"}
        role="status"
      >
        {b?.message || "Checking saved storage…"}
        {b?.checked_at
          ? ` · checked ${new Date(b.checked_at).toLocaleTimeString()}`
          : ""}
      </p>
      <div className="actions">
        <button
          className="primary"
          disabled={disabled || !b?.enabled || !b.available}
          onClick={() => run("backup", { action: "create" })}
        >
          Back up now
        </button>
        <button disabled={disabled || !b?.available} onClick={list}>
          Browse saved backups
        </button>
      </div>
      {b?.job && b.job.state !== "idle" && (
        <div className="backup-progress" role="status">
          <strong>
            {b?.job.action} · {b?.job.state}
          </strong>
          <p>{b?.job.message}</p>
          {b?.job.state === "running" && (
            <>
              <progress
                max={b.job.total_bytes || 1}
                value={b.job.copied_bytes || 0}
              />
              <button onClick={() => run("backup-cancel")}>
                Cancel operation
              </button>
            </>
          )}
          {b?.job.result?.take && (
            <p>
              Restored to {b.job.result.session} / {b.job.result.take}
            </p>
          )}
        </div>
      )}
      {snapshots.map((x) => (
        <details key={x.id} className="backup-snapshot">
          <summary>
            {new Date(x.created_at).toLocaleString()} · {x.takes.length} takes
          </summary>
          <p className="hint">
            Last verified {new Date(x.verified_at).toLocaleString()}
          </p>
          <button
            disabled={disabled || !b?.enabled}
            onClick={() => run("backup", { action: "verify", snapshot: x.id })}
          >
            Verify again
          </button>
          {x.takes.map((t) => (
            <div className="backup-take" key={t.session + "/" + t.take}>
              <span>
                {t.session} / {t.take}
              </span>
              <button
                disabled={disabled || !b?.enabled}
                onClick={() => {
                  setRestore({ snapshot: x.id, take: t });
                  setDestination(t.session);
                }}
              >
                Restore a copy
              </button>
            </div>
          ))}
        </details>
      ))}
      {restore && (
        <Modal
          title="Restore recording from backup"
          onClose={() => setRestore(null)}
        >
          <p>
            Restore {restore.take.session} / {restore.take.take} as a new
            numbered take. Existing recordings stay in place.
          </p>
          <label>
            Destination session
            <input
              required
              maxLength={80}
              value={destination}
              onChange={(e) => setDestination(e.target.value)}
            />
          </label>
          <div className="actions">
            <button onClick={() => setRestore(null)}>Cancel</button>
            <button
              className="primary"
              disabled={disabled || !destination.trim()}
              onClick={async () => {
                if (
                  await run("backup", {
                    action: "restore",
                    snapshot: restore.snapshot,
                    session: restore.take.session,
                    take: restore.take.take,
                    destination: destination.trim(),
                    confirmed: true,
                  })
                )
                  setRestore(null);
              }}
            >
              Verify and restore copy
            </button>
          </div>
        </Modal>
      )}
    </section>
  );
}
