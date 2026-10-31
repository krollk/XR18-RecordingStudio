import { useState } from "react";
import type { Revision } from "./types";
import { Modal } from "./Modal";
import { useApp } from "./store";

export function EditHistory({
  value,
  disabled,
  onAction,
  onReload,
}: {
  value: Revision;
  disabled: boolean;
  onAction: (action: "undo" | "redo") => void;
  onReload: () => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <div className="actions edit-history">
        <button
          disabled={disabled || !value.can_undo}
          onClick={() => onAction("undo")}
        >
          Undo
        </button>
        <button
          disabled={disabled || !value.can_redo}
          onClick={() => onAction("redo")}
        >
          Redo
        </button>
        <button onClick={() => setOpen(true)}>History</button>
      </div>
      {open && (
        <Modal title="Edit history" onClose={() => setOpen(false)}>
          <p>
            Up to 50 versions are kept for this document. Undo and redo also
            check for changes from other browsers.
          </p>
          <ol className="history-list">
            {value.history.map((e) => (
              <li key={e.id} className={e.current ? "current" : ""}>
                <strong>
                  {e.label}
                  {e.current ? " · current" : ""}
                </strong>
                <small>
                  {e.at ? new Date(e.at).toLocaleString() : "Earlier version"}
                </small>
              </li>
            ))}
          </ol>
          {!value.history.length && (
            <p className="hint">No saved changes yet.</p>
          )}
          <div className="dialog-actions">
            <button
              disabled={disabled}
              onClick={() => {
                onReload();
                setOpen(false);
              }}
            >
              Reload latest
            </button>
            <button onClick={() => setOpen(false)}>Close</button>
          </div>
        </Modal>
      )}
    </>
  );
}

export function ConflictDialog() {
  const { conflict, setConflict, reloadEdits } = useApp();
  if (!conflict) return null;
  return (
    <Modal
      title="This was changed in another browser"
      onClose={() => setConflict(null)}
    >
      <p>
        Your edit was not saved. Your draft is still in the form and a copy is
        kept in this browser. Copy it below if needed, then reload the latest
        version before editing again.
      </p>
      <textarea
        className="conflict-draft"
        aria-label="Unsaved draft"
        readOnly
        value={JSON.stringify(conflict.payload, null, 2)}
        onFocus={(e) => e.target.select()}
      />
      <div className="actions">
        <button onClick={() => setConflict(null)}>Keep draft open</button>
        <button onClick={reloadEdits}>Reload latest and close draft</button>
      </div>
    </Modal>
  );
}

export function SavedDraft() {
  const [draft, setDraft] = useState<string | null>(null);
  return (
    <>
      <button
        onClick={() => {
          try {
            setDraft(
              localStorage.getItem("xr18-unsaved-edit") ||
                "No rejected edit has been saved in this browser.",
            );
          } catch {
            setDraft("Browser storage is unavailable.");
          }
        }}
      >
        View last rejected edit
      </button>
      {draft !== null && (
        <Modal
          title="Last rejected edit in this browser"
          onClose={() => setDraft(null)}
        >
          <p>
            This copy is for reference. Compare it with the current version
            before reapplying any changes.
          </p>
          <textarea
            className="conflict-draft"
            aria-label="Saved rejected edit"
            readOnly
            value={draft}
            onFocus={(e) => e.target.select()}
          />
        </Modal>
      )}
    </>
  );
}
