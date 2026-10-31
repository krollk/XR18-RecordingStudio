import { useEffect, useState } from "react";
import type { Annotations, Take } from "./types";
import { useApp } from "./store";
import { EditHistory } from "./EditHistory";
export function TakeNotes({
  take,
  onChange,
  disabled,
}: {
  take: Take;
  onChange: (a: Annotations) => void;
  disabled: boolean;
}) {
  const { run, reloadVersion, reloadEdits } = useApp();
  const [draft, setDraft] = useState<Annotations | null>(null);
  useEffect(
    () => setDraft(null),
    [take.session, take.take, take.generation, reloadVersion],
  );
  const value = draft ?? take.annotations;
  const target = {
    session: take.session,
    take: take.take,
    generation: take.generation,
  };
  return (
    <>
      <label className="notes">
        Take notes
        <textarea
          value={value.notes}
          maxLength={10000}
          disabled={disabled}
          onChange={(e) => setDraft({ ...value, notes: e.target.value })}
        />
      </label>
      <div className="actions">
        <button
          disabled={disabled || !draft}
          onClick={async () => {
            const r = await run<Annotations>("annotations", {
              ...target,
              annotations: value,
            });
            if (r) {
              onChange(r);
              setDraft(null);
            }
          }}
        >
          Save notes
        </button>
        {draft && <button onClick={() => setDraft(null)}>Discard draft</button>}
      </div>
      <EditHistory
        value={take.annotations}
        disabled={disabled || !!draft}
        onReload={reloadEdits}
        onAction={async (action) => {
          const r = await run<Annotations>("annotations", {
            ...target,
            revision: take.annotations.revision,
            action,
          });
          if (r) onChange(r);
        }}
      />
    </>
  );
}
