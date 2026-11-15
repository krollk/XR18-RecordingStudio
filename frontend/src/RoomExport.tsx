import { useEffect, useState } from "react";
import { NavLink } from "react-router-dom";
import { api, enc } from "./api";
import { useApp } from "./store";
import { Modal } from "./Modal";
import { formatTime } from "./timecode";
import type {
  RoomExport as ExportFile,
  RoomExportStatus,
  RoomState,
  Take,
} from "./types";

const active = (value?: RoomExportStatus) =>
  !!value && ["preparing", "capturing", "finalising"].includes(value.state);
const url = (entry: ExportFile, format: "wav" | "mp3", download = false) =>
  `/api/room-exports/${enc(entry.session)}/${enc(entry.take)}/${enc(entry.generation)}/${entry.id}/main-lr.${format}${download ? "?download=1" : ""}`;

export function RoomExport({
  room,
  onClose,
}: {
  room: RoomState | null;
  onClose: () => void;
}) {
  const { prefs, status: s, connected, busy, run } = useApp();
  const passage = prefs.passage;
  const [take, setTake] = useState<Take | null>(null);
  const [entries, setEntries] = useState<ExportFile[]>([]);
  const [progress, setProgress] = useState<RoomExportStatus>(
    s?.room_export || { state: "idle" },
  );
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    if (!s?.room_export) return;
    const value = s.room_export;
    setProgress((previous) =>
      !active(previous) || previous.id === value.id ? value : previous,
    );
  }, [s?.room_export]);
  useEffect(() => {
    let current = true;
    setTake(null);
    setEntries([]);
    setError("");
    if (!passage) return;
    setLoading(true);
    Promise.all([
      api<Take>(`takes/${enc(passage.session)}/${enc(passage.take)}`),
      api<{ exports: ExportFile[] }>("room-export", {
        action: "list",
        session: passage.session,
        take: passage.take,
        generation: passage.generation,
      }),
    ])
      .then(([next, list]) => {
        if (current) {
          setTake(next);
          setEntries(list.exports);
        }
      })
      .catch((e) => {
        if (current) setError(e.message);
      })
      .finally(() => {
        if (current) setLoading(false);
      });
    return () => {
      current = false;
    };
  }, [passage?.session, passage?.take, passage?.generation, progress.state]);
  const selected = passage?.section;
  const marker =
    selected?.kind === "marker" && selected.index !== undefined
      ? take?.annotations.markers[selected.index]
      : undefined;
  const valid = !!(
    passage &&
    take &&
    take.generation === passage.generation &&
    selected &&
    (selected.kind !== "marker" ||
      (marker?.seconds === selected.start &&
        marker?.end_seconds === selected.end))
  );
  const title =
    marker?.name ||
    (selected?.kind === "whole" ? "Whole take" : "Custom section");
  const otherPlayback =
    ["playing", "paused"].includes(s?.state || "") &&
    (s?.playback_mode !== "multitrack" ||
      s.loaded?.session !== passage?.session ||
      s.loaded?.take !== passage?.take ||
      s.playback_generation !== passage?.generation);
  const latest =
    progress.state === "complete" &&
    progress.export?.generation === passage?.generation &&
    progress.export?.session === passage?.session &&
    progress.export?.take === passage?.take
      ? progress.export
      : entries[0];
  return (
    <Modal title="Export Main LR" onClose={onClose}>
      <p>
        Capture the Main LR mix heard through the speakers, including the
        console’s processing, effects and master level.
      </p>
      {loading && <p role="status">Reading the selected Soundcheck section…</p>}
      {error && (
        <p className="notice" role="alert">
          {error}
        </p>
      )}
      {!passage ? (
        <p className="notice">Choose a take and section in Soundcheck first.</p>
      ) : (
        <div className="export-section-summary">
          <small>
            {passage.session} / {passage.take}
          </small>
          <h3>{title}</h3>
          <span>
            {formatTime(selected?.start || 0)} –{" "}
            {formatTime(selected?.end || 0)}
          </span>
          {!valid && !loading && (
            <p role="status">
              The take or section changed. Select it again in Soundcheck before
              exporting.
            </p>
          )}
        </div>
      )}
      <NavLink className="button quiet" to="/soundcheck" onClick={onClose}>
        Choose section in Soundcheck
      </NavLink>
      {active(progress) ? (
        <div className="export-capture-progress" role="status">
          <strong>
            {progress.state === "preparing"
              ? "Preparing Main LR capture…"
              : progress.state === "finalising"
                ? "Creating downloads…"
                : "Replaying and capturing Main LR…"}
          </strong>
          <progress
            aria-label="Main LR export progress"
            max={progress.total_frames || 1}
            value={progress.frames || 0}
          />
          <p>{progress.section?.name}</p>
          <button
            disabled={!connected || !!busy}
            onClick={() =>
              void run("room-export", { action: "cancel", id: progress.id })
            }
          >
            Cancel export
          </button>
          <small>
            You can close this panel and adjust Room Control while the pass
            runs. Those changes are included in the recording.
          </small>
        </div>
      ) : (
        <>
          <p className="notice">
            Export replays the selected section once through the speakers, then
            stops. The current Soundcheck loop will stop. Live inputs remain
            live and are included in the capture.
          </p>
          {otherPlayback && (
            <p role="status">
              Stop the other take or playback mode before exporting this
              section.
            </p>
          )}
          <button
            className="primary"
            disabled={
              !valid ||
              !room?.ready ||
              !connected ||
              !!busy ||
              otherPlayback ||
              !["idle", "playing", "paused"].includes(s?.state || "")
            }
            onClick={async () => {
              if (!passage || !take || !room) return;
              const value = await run<RoomExportStatus>("room-export", {
                action: "start",
                confirmed: true,
                session: passage.session,
                take: passage.take,
                generation: passage.generation,
                section: passage.section,
                annotations_revision: take.annotations.revision,
                live_inputs: passage.live_inputs,
                identity: room.identity,
                epoch: room.epoch,
              });
              if (value) setProgress(value);
            }}
          >
            Replay &amp; export selected section
          </button>
        </>
      )}
      {progress.state === "error" && (
        <p className="notice" role="alert">
          {progress.error}
        </p>
      )}
      {progress.state === "cancelled" && (
        <p role="status">
          Export cancelled. No incomplete download was published.
        </p>
      )}
      {latest && (
        <section className="room-export-result">
          <h3>
            {latest.simulated ? "Simulated export" : "Export ready"} ·{" "}
            {latest.section.name}
          </h3>
          <p>
            {formatTime(latest.frames / latest.sample_rate)} ·{" "}
            {latest.sample_rate / 1000} kHz · Stereo Main LR
          </p>
          {latest.simulated && (
            <p className="notice">
              Simulation only. This file contains no real console audio.
            </p>
          )}
          {latest.clipped_samples > 0 && (
            <p className="notice">
              Clipping was captured in Main LR. Review the console levels before
              exporting another pass.
            </p>
          )}
          <div className="actions">
            <a className="button" href={url(latest, "wav", true)} download>
              Download WAV
            </a>
            <a className="button" href={url(latest, "mp3", true)} download>
              Download MP3
            </a>
          </div>
          <details>
            <summary>Listen on this device</summary>
            <audio
              controls
              preload="none"
              aria-label="Main LR export browser preview"
              src={url(latest, "mp3")}
            />
          </details>
        </section>
      )}
      {entries.length > 1 && (
        <details>
          <summary>Previous exports · {entries.length - 1}</summary>
          <ul className="room-export-list">
            {entries
              .filter((e) => e.id !== latest?.id)
              .map((e) => (
                <li key={e.id}>
                  <span>
                    {e.section.name} · {new Date(e.created_at).toLocaleString()}
                  </span>
                  <a href={url(e, "wav", true)} download>
                    WAV
                  </a>
                  <a href={url(e, "mp3", true)} download>
                    MP3
                  </a>
                </li>
              ))}
          </ul>
        </details>
      )}
      <div className="actions">
        <button onClick={onClose}>Back to room controls</button>
      </div>
    </Modal>
  );
}
