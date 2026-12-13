import { useEffect, useState } from "react";
import { HardDrive, Network, RefreshCw } from "lucide-react";
import { api } from "./api";
import { useToast } from "./Feedback";
import { Modal } from "./Modal";
import { useApp } from "./store";
import type { BackupStatus } from "./types";
import "./backup-drive.css";

type Drive = {
  name: string;
  path: string;
  kind: "drive" | "network";
  filesystem: string;
  free_bytes: number | null;
  total_bytes: number | null;
  token: string;
  eligible: boolean;
  reason: string;
  saved: boolean;
};
type Listing = { revision: string; destinations: Drive[] };

function size(bytes: number) {
  const index = bytes >= 1e12 ? 4 : bytes >= 1e9 ? 3 : bytes >= 1e6 ? 2 : bytes >= 1e3 ? 1 : 0;
  const value = bytes / 1000 ** index;
  return value.toLocaleString(undefined, { maximumFractionDigits: 2 }) + " " +
    ["B", "KB", "MB", "GB", "TB"][index];
}

function format(fs?: string) {
  if (!fs) return "";
  return fs === "exfat" ? "exFAT" : fs === "ntfs3" ? "NTFS" : fs.toUpperCase();
}

function driveName(name: string) {
  return name === "xr18backup" ? "Studio backup drive" : name;
}

function Space({ free, total }: { free?: number | null; total?: number | null }) {
  if (free == null) return null;
  return <span className="drive-space">
    {size(free)} free{total ? " of " + size(total) : ""}
    {!!total && <span className="drive-meter" aria-hidden="true">
      <span style={{ width: Math.max(0, Math.min(100, 100 * (1 - free / total))) + "%" }} />
    </span>}
  </span>;
}

function DrivePicker({ saved, close }: { saved: BackupStatus; close: () => void }) {
  const { status, busy, connected, setStatus } = useApp();
  const [listing, setListing] = useState<Listing>();
  const [chosen, setChosen] = useState<string>();
  const [enabled, setEnabled] = useState(saved.path ? saved.enabled : true);
  const [refresh, setRefresh] = useState(0);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [revision] = useState(saved.revision);
  const changed = saved.revision !== revision || (!!listing && listing.revision !== revision);
  const paused = !connected || status?.state !== "idle" || !!busy;

  useEffect(() => {
    if (paused || changed) return;
    let ignore = false;
    setListing(undefined);
    setError("");
    api<Listing>("backup-destinations", {}).then(result => {
      if (ignore) return;
      setListing(result);
      setChosen(previous => {
        const current = result.destinations.find(d => d.saved && d.eligible);
        if (previous === undefined) return current?.token ?? "";
        return result.destinations.some(d => d.eligible && d.token === previous) ? previous : "";
      });
    }).catch(e => {
      if (!ignore) setError(e.message || "Unable to check mounted drives.");
    });
    return () => { ignore = true; };
  }, [refresh, paused, changed]);

  const drives = listing?.destinations ?? [];
  const selected = drives.find(d => d.eligible && !!chosen && d.token === chosen);
  const disabling = !selected && saved.enabled && !!saved.path && !enabled;
  const canSave = !paused && !changed && !saving && !!listing &&
    (disabling || (selected && (!selected.saved || enabled !== saved.enabled)));
  async function save() {
    if (!canSave) return;
    setSaving(true);
    setError("");
    try {
      const result = await api<BackupStatus>("backup-settings", {
        path: selected?.path ?? saved.path, enabled, token: selected?.token, revision,
      });
      setStatus(current => current?.backups?.revision === revision && current
        ? { ...current, backups: result } : current);
      close();
    } catch (e) {
      setError((e as Error).message || "Could not save the backup drive.");
      setChosen("");
    } finally {
      setSaving(false);
    }
  }
  return <Modal title="Choose backup drive" className="backup-picker" onClose={() => { if (!saving) close(); }}>
    <div className="drive-scan">
      <span>Mounted drives and network storage</span>
      <button type="button" onClick={() => setRefresh(i => i + 1)}
        disabled={paused || changed || saving || (!listing && !error)}>
        <RefreshCw size={16} />Refresh drives
      </button>
    </div>
    {changed ? <p className="error-text" role="alert">Backup settings changed. Close this window and choose again.</p>
      : paused ? <p role="status">Reconnect to Studio and wait until the recorder is idle.</p>
      : !listing && !error ? <p role="status">Checking drives…</p> : null}
    {error && <p role="alert" className="error-text">{error}</p>}
    {listing && !changed && <>
      {saved.path && !drives.some(d => d.saved) && <p className="drive-warning">
        Saved drive unavailable · {saved.path}. Reconnect it or choose another drive.
      </p>}
      <div className="drive-choices" role="radiogroup" aria-label="Backup destination">
        {drives.map(d => {
          const Icon = d.kind === "network" ? Network : HardDrive;
          return <label key={d.path} className="drive-card" data-selected={selected === d}
            data-eligible={d.eligible}>
            <input type="radio" name="backup-drive" checked={selected === d}
              disabled={!d.eligible || paused || saving} onChange={() => {setChosen(d.token); setError("");}} />
            <Icon size={22} aria-hidden="true" />
            <span className="drive-info">
              <strong>{d.path === "/mnt/xr18" && !d.eligible ? "Recording drive" : driveName(d.name)}{d.saved && <span className="drive-tag">Saved</span>}</strong>
              <span className="drive-meta">{[format(d.filesystem), d.path].filter(Boolean).join(" · ")}</span>
              {d.eligible ? <Space free={d.free_bytes} total={d.total_bytes} />
                : <span className="drive-reason">{d.reason || "Unavailable for backups"}</span>}
            </span>
          </label>;
        })}
      </div>
      {!drives.some(d => d.eligible) && <p role="status">
        No usable backup drives. Connect a separate configured disk or mount a network share, then refresh.
      </p>}
    </>}
    <label className="check drive-enable">
      <input type="checkbox" checked={enabled} disabled={paused || changed || saving}
        onChange={e => setEnabled(e.target.checked)} />
      Enable backups
    </label>
    <p className="hint">Saving changes the destination. Use Back up now to start a copy.</p>
    <div className="actions">
      <button disabled={saving} onClick={close}>Cancel</button>
      <button className="primary" disabled={!canSave} onClick={save}>{saving ? "Saving…" : "Save changes"}</button>
    </div>
  </Modal>;
}

export function BackupDrive({ backup, disabled }: { backup?: BackupStatus; disabled: boolean }) {
  const [open, setOpen] = useState(false);
  const { run } = useApp();
  const { dismissScope } = useToast();
  const name = backup?.path.split("/").pop();
  const fs = backup?.identity?.fstype;
  const Icon = ["nfs", "nfs4", "cifs", "smb3"].includes(fs ?? "") ? Network : HardDrive;
  return <>
    <div className="drive-current">
      <Icon size={25} aria-hidden="true" />
      <div className="drive-info">
        <strong>{name ? driveName(name) : "Choose a backup drive"}</strong>
        {name && <span className="drive-meta">{[format(fs), backup?.path].filter(Boolean).join(" · ")}</span>}
        {backup?.available && <Space free={backup.free_bytes} total={backup.total_bytes} />}
        {!name && <span>Select a mounted drive or NAS to store verified copies.</span>}
        <span role="status" className={name && !backup?.available ? "error-text" : "drive-meta"}>
          {name && (!backup?.available ? backup?.message || "Drive unavailable" : "Drive available")}
          {name && backup?.checked_at && " · Checked " + new Date(backup.checked_at).toLocaleTimeString()}
        </span>
      </div>
      <div className="drive-tools">
        <button disabled={disabled || !backup} onClick={() => { dismissScope("backup-storage"); setOpen(true); }}>{name ? "Change drive" : "Choose drive"}</button>
        {name && <button disabled={disabled} onClick={() => run("backup-check")}>Check storage</button>}
      </div>
    </div>
    {open && backup && <DrivePicker saved={backup} close={() => setOpen(false)} />}
  </>;
}
