import { useEffect, useState } from "react";
import {
  FolderOpen,
  Plus,
  SlidersHorizontal,
  Pencil,
  Copy,
  Trash2,
  Save,
} from "lucide-react";
import { Modal } from "./Modal";
import { dbText } from "./DeskControls";
import type { RoomPreset, RoomState } from "./types";

type Editor = {
  action: string;
  title: string;
  id?: string;
  name: string;
  scenario: string;
  revision: string;
};
const titles: Record<string, string> = {
  "create-scenario": "New scenario",
  "rename-scenario": "Rename scenario",
  "delete-scenario": "Delete scenario",
  "save-preset": "Save current mix as a scene",
  "edit-preset": "Rename or move scene",
  "duplicate-preset": "Copy scene",
  "update-preset": "Update scene from current mix",
  "delete-preset": "Delete scene",
};
function savedAt(value?: string) {
  return value
    ? new Date(value).toLocaleString(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
      })
    : "Previously saved";
}
function countLabel(count: number, noun: string) {
  return `${count} ${noun}${count === 1 ? "" : "s"}`;
}
function readSelection(key: string) {
  try {
    const saved = JSON.parse(localStorage.getItem(key) || "null");
    if (
      saved?.version === 1 &&
      typeof saved.scenario === "string" &&
      typeof saved.scene === "string"
    )
      return {
        scenario: saved.scenario,
        scene: saved.scene,
        step: saved.scene ? "detail" : "takes",
      };
  } catch {
    /* Selection remains usable without browser storage. */
  }
  return { scenario: "", scene: "", step: "sessions" };
}

export function RoomScenes({
  room,
  disabled,
  command,
  preview,
}: {
  room: RoomState;
  disabled: boolean;
  command: (action: Record<string, unknown>) => Promise<RoomState | undefined>;
  preview: (id: string) => void;
}) {
  const selectionKey = `xr18-room-scenes:${room.identity}:${room.destination}`;
  const [initialSelection] = useState(() => readSelection(selectionKey));
  const [scenarioId, setScenarioId] = useState(initialSelection.scenario);
  const [sceneId, setSceneId] = useState(initialSelection.scene);
  const [scenarioSearch, setScenarioSearch] = useState("");
  const [sceneSearch, setSceneSearch] = useState("");
  const [step, setStep] = useState(initialSelection.step);
  useEffect(() => {
    try {
      localStorage.setItem(
        selectionKey,
        JSON.stringify({ version: 1, scenario: scenarioId, scene: sceneId }),
      );
    } catch {
      /* Storage is optional. */
    }
  }, [selectionKey, scenarioId, sceneId]);
  const [editor, setEditor] = useState<Editor | null>(null);
  const [message, setMessage] = useState("");
  const scenarios = [
    { id: "", name: "Unfiled" },
    ...(room.value.scenarios || []),
  ];
  const scenario = scenarios.find((s) => s.id === scenarioId) || scenarios[0];
  const scenes = room.value.presets.filter(
    (p) => (p.scenario || "") === scenario.id,
  );
  const selected = scenes.find((p) => p.id === sceneId);
  const matching = scenes.filter((p) =>
    p.name.toLocaleLowerCase().includes(sceneSearch.toLocaleLowerCase()),
  );
  const visibleScenarios = scenarios.filter((s) =>
    s.name.toLocaleLowerCase().includes(scenarioSearch.toLocaleLowerCase()),
  );
  const destination =
    room.destination === "main"
      ? "Main LR"
      : `Aux ${room.destination} · ${room.labels[room.destination]}`;
  function open(action: string, scene?: RoomPreset) {
    setMessage("");
    setEditor({
      action,
      title: titles[action],
      id:
        scene?.id ??
        (action === "rename-scenario" || action === "delete-scenario"
          ? scenario.id
          : undefined),
      name:
        scene?.name ||
        (action === "rename-scenario" || action === "delete-scenario"
          ? scenario.name
          : ""),
      scenario: scenario.id,
      revision: room.revision,
    });
  }
  const isScenario = editor?.action.endsWith("scenario");
  const isDelete = editor?.action.startsWith("delete-");
  const isUpdate = editor?.action === "update-preset";
  return (
    <div className="saved-mixes-panel scene-workspace">
      <div className="section-heading scene-heading">
        <div>
          <span className="eyebrow">MIX LIBRARY · {destination}</span>
          <h2>Scenarios &amp; scenes</h2>
        </div>
        <button
          className="primary"
          disabled={disabled}
          onClick={() => open("save-preset")}
        >
          <Plus size={16} />
          Save current mix
        </button>
      </div>
      <p className="hint">
        Choose a setting, then a scene. Each scene saves input levels, groups
        and pictures for this destination. Preview before applying; the output
        master stays where it is.
      </p>
      {message && (
        <p className="scene-feedback" role="status">
          {message}
        </p>
      )}
      <div
        className={`library-layout scene-library mobile-step-${step === "detail" && !selected ? "takes" : step}`}
      >
        <nav className="mobile-breadcrumb" aria-label="Saved mix selection">
          <button
            aria-current={step === "sessions" ? "step" : undefined}
            onClick={() => setStep("sessions")}
          >
            Scenarios
          </button>
          <button
            aria-current={step === "takes" ? "step" : undefined}
            onClick={() => setStep("takes")}
          >
            Scenes
          </button>
          <button
            disabled={!selected}
            aria-current={step === "detail" ? "step" : undefined}
            onClick={() => setStep("detail")}
          >
            Details
          </button>
        </nav>
        <section className="session-list" aria-label="Scenarios">
          <div className="section-heading">
            <h2>Scenarios</h2>
            <span>{scenarios.length}</span>
          </div>
          <input
            className="session-search"
            aria-label="Find scenario"
            placeholder="Find scenario…"
            value={scenarioSearch}
            onChange={(e) => setScenarioSearch(e.target.value)}
          />
          <div className="scene-scenarios">
            {visibleScenarios.map((s) => (
              <button
                key={s.id}
                className={s.id === scenario.id ? "chosen" : ""}
                aria-pressed={s.id === scenario.id}
                onClick={() => {
                  setScenarioId(s.id);
                  setSceneId("");
                  setSceneSearch("");
                  setStep("takes");
                }}
              >
                <FolderOpen size={18} />
                <span>
                  {s.name}
                  <small>
                    {countLabel(
                      room.value.presets.filter(
                        (p) => (p.scenario || "") === s.id,
                      ).length,
                      "scene",
                    )}
                  </small>
                </span>
              </button>
            ))}
          </div>
          {!visibleScenarios.length && (
            <p className="empty compact">No matching scenarios.</p>
          )}
          <button
            className="scene-add"
            disabled={disabled}
            onClick={() => open("create-scenario")}
          >
            <Plus size={16} />
            New scenario
          </button>
        </section>
        <section className="take-list scene-list" aria-label="Scenes">
          <div className="section-heading">
            <div>
              <span className="eyebrow">SCENARIO</span>
              <h2>{scenario.name}</h2>
              <small>{countLabel(scenes.length, "scene")}</small>
            </div>
            {scenario.id && (
              <details className="management-menu">
                <summary>Manage</summary>
                <div className="actions">
                  <button
                    disabled={disabled}
                    onClick={() => open("rename-scenario")}
                  >
                    <Pencil size={14} />
                    Rename scenario
                  </button>
                  <button
                    disabled={disabled || scenes.length > 0}
                    title={
                      scenes.length
                        ? "Move or delete the scenes first"
                        : undefined
                    }
                    onClick={() => open("delete-scenario")}
                  >
                    <Trash2 size={14} />
                    Delete empty scenario
                  </button>
                </div>
              </details>
            )}
          </div>
          <div className="scene-search">
            <input
              aria-label="Find scene"
              placeholder={`Find a scene in ${scenario.name}…`}
              value={sceneSearch}
              onChange={(e) => setSceneSearch(e.target.value)}
            />
          </div>
          <div className="scene-rows">
            {matching.map((p) => (
              <button
                key={p.id}
                aria-pressed={selected?.id === p.id}
                className={selected?.id === p.id ? "chosen" : ""}
                onClick={() => {
                  setSceneId(p.id);
                  setStep("detail");
                }}
              >
                <SlidersHorizontal size={20} />
                <span>
                  <strong>{p.name}</strong>
                  <small>
                    {countLabel(p.controls.groups.length, "group")} ·{" "}
                    {savedAt(p.updated_at)}
                  </small>
                </span>
                <span aria-hidden="true">›</span>
              </button>
            ))}
          </div>
          {!matching.length && (
            <div className="empty compact">
              <FolderOpen size={28} />
              <h3>
                {sceneSearch ? "No matching scenes" : "No scenes here yet"}
              </h3>
              <p>
                {sceneSearch
                  ? "Try a different scene name."
                  : "Set up your mix, then save it here as a scene."}
              </p>
              {sceneSearch ? (
                <button onClick={() => setSceneSearch("")}>Clear search</button>
              ) : (
                <button disabled={disabled} onClick={() => open("save-preset")}>
                  Save current mix
                </button>
              )}
            </div>
          )}
        </section>
        <section
          className="take-detail scene-detail"
          aria-label="Scene details"
        >
          {selected ? (
            <>
              <span className="eyebrow">SELECTED SCENE</span>
              <h2>{selected.name}</h2>
              <p>
                {scenario.name} · {destination}
              </p>
              <p className="hint">
                {savedAt(selected.updated_at)} ·{" "}
                {countLabel(selected.controls.groups.length, "group")}
              </p>
              <button
                className="primary wide"
                disabled={disabled}
                onClick={() => preview(selected.id)}
              >
                <SlidersHorizontal size={16} />
                Preview &amp; apply
              </button>
              <button
                className="wide"
                disabled={disabled}
                onClick={() => open("update-preset", selected)}
              >
                <Save size={16} />
                Update from current mix
              </button>
              <details className="management-menu">
                <summary>Manage scene</summary>
                <div className="actions">
                  <button
                    disabled={disabled}
                    onClick={() => open("edit-preset", selected)}
                  >
                    <Pencil size={14} />
                    Rename / move
                  </button>
                  <button
                    disabled={disabled}
                    onClick={() => open("duplicate-preset", selected)}
                  >
                    <Copy size={14} />
                    Copy to scenario
                  </button>
                  <button
                    disabled={disabled}
                    onClick={() => open("delete-preset", selected)}
                  >
                    <Trash2 size={14} />
                    Delete scene
                  </button>
                </div>
              </details>
              <details className="scene-inputs">
                <summary>Saved input levels</summary>
                <dl>
                  {selected.controls.bases.map((base, i) => {
                    const group = selected.controls.groups.find((g) =>
                      g.members.includes(i + 1),
                    );
                    const gain =
                      selected.controls.gains[group?.id || "ungrouped"] ?? 0;
                    return (
                      <div key={i}>
                        <dt>
                          {i === 16 ? "17/18" : String(i + 1).padStart(2, "0")}{" "}
                          · {selected.names[i]}
                        </dt>
                        <dd>
                          {dbText(
                            base <= -90 || gain <= -60 ? -90 : base + gain,
                          )}{" "}
                          dB
                        </dd>
                      </div>
                    );
                  })}
                </dl>
              </details>
            </>
          ) : (
            <div className="empty compact">
              <SlidersHorizontal size={28} />
              <h3>Select a scene</h3>
              <p>Review a saved mix, update it or preview it on the console.</p>
            </div>
          )}
        </section>
      </div>
      {editor && (
        <Modal title={editor.title} onClose={() => setEditor(null)}>
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              if (disabled) return;
              const result = await command({
                action: editor.action,
                id: editor.id,
                name: editor.name,
                scenario: editor.scenario,
                confirmed: true,
                revision: editor.revision,
              });
              if (!result) return;
              if (editor.action === "create-scenario") {
                setScenarioId(result.value.scenarios?.at(-1)?.id || "");
                setSceneId("");
                setSceneSearch("");
                setScenarioSearch("");
                setStep("takes");
              } else if (editor.action === "delete-scenario") {
                setScenarioId("");
                setSceneId("");
                setStep("sessions");
              } else if (
                ["save-preset", "duplicate-preset", "edit-preset"].includes(
                  editor.action,
                )
              ) {
                setScenarioId(editor.scenario);
                setSceneSearch("");
                setSceneId(
                  editor.action === "edit-preset"
                    ? editor.id!
                    : result.value.presets.at(-1)!.id,
                );
                setStep("detail");
              } else if (editor.action === "delete-preset") {
                setSceneId("");
                setStep("takes");
              }
              setMessage(
                isUpdate
                  ? `“${editor.name}” updated from the current mix.`
                  : isDelete
                    ? `“${editor.name}” deleted.`
                    : `“${editor.name.trim()}” saved.`,
              );
              setEditor(null);
            }}
          >
            {isDelete ? (
              <p>
                Delete <strong>{editor.name}</strong>? The current console mix
                will stay as it is.
              </p>
            ) : isUpdate ? (
              <p>
                Replace the saved levels, groups and pictures in{" "}
                <strong>{editor.name}</strong> with the current{" "}
                <strong>{destination}</strong> mix?
              </p>
            ) : (
              <>
                <label>
                  {isScenario ? "Scenario name" : "Scene name"}
                  <input
                    required
                    maxLength={80}
                    value={editor.name}
                    placeholder={
                      isScenario
                        ? "e.g. Home, Rehearsal room, Pub gig"
                        : "e.g. Full band, Acoustic set"
                    }
                    onChange={(e) =>
                      setEditor({ ...editor, name: e.target.value })
                    }
                  />
                </label>
                {!isScenario && (
                  <label>
                    Scenario
                    <select
                      value={editor.scenario}
                      onChange={(e) =>
                        setEditor({ ...editor, scenario: e.target.value })
                      }
                    >
                      {scenarios.map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.name}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                <p className="hint">
                  {editor.action === "duplicate-preset"
                    ? "Copies the saved scene. Choose a new name or a different scenario."
                    : isScenario
                      ? `Scenarios organise the scenes saved for ${destination}.`
                      : `Saved for ${destination}. Output master, EQ and routing are not included.`}
                </p>
              </>
            )}
            <div className="actions">
              <button type="button" onClick={() => setEditor(null)}>
                Cancel
              </button>
              <button
                className={isDelete ? "danger" : "primary"}
                disabled={
                  disabled || (!isDelete && !isUpdate && !editor.name.trim())
                }
              >
                {isDelete
                  ? "Delete"
                  : isUpdate
                    ? "Replace saved scene"
                    : "Save"}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}
