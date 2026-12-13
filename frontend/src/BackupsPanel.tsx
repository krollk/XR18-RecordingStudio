import { useEffect, useState } from "react";
import { useApp } from "./store";
import { api } from "./api";
import { Modal } from "./Modal";
import { useToastNotice } from "./Feedback";
import type { BackupEvidence, Take } from "./types";

function Evidence({ result }: { result: BackupEvidence }) {
  const c = result.coverage;
  return <>
    {result.scope === "state-only" && <strong>Settings rescue only. No recordings or Songs.</strong>}
    {c && <p>{c.takes} takes / {c.songs} songs / {c.profiles} member profiles / {c.room_documents} Room documents</p>}
    {result.verified_at && <p>Files verified {new Date(result.verified_at).toLocaleString()}</p>}
    <p>{result.restored_at ? "Isolated restore passed " + new Date(result.restored_at).toLocaleString()
      : "Isolated restore untested"}</p>
  </>;
}

type Snapshot = BackupEvidence & {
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
  useToastNotice(b?.path && !b.available
    ? `Saved backup storage is unavailable. ${b.message} Check Setup → Storage.`
    : undefined, "warning");
  return null;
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
        Songs, member profiles and Room documents are included. Devices must pair
        again after recovery. Test restore needs room for a temporary copy on
        the backup drive. It leaves the live library untouched.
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
        <button
          disabled={disabled || !b?.enabled || !b.available}
          onClick={() => run("backup", { action: "create-state" })}
        >
          Rescue settings only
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
          {b.job.result?.snapshot && <Evidence result={b.job.result} />}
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
          <Evidence result={b?.job.state === "complete" && b.job.result?.snapshot === x.id
            ? b.job.result : x} />
          <button
            disabled={disabled || !b?.enabled}
            onClick={() => run("backup", { action: "verify", snapshot: x.id })}
          >
            Test restore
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
