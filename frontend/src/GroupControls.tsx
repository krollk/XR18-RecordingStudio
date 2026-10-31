import { useState, type ReactNode } from "react";
import { Modal } from "./Modal";
import { Strip, Fader, instruments } from "./DeskControls";
import type { RoomGroup } from "./types";

export function inputGroups(groups: RoomGroup[], inputs: number[]) {
  const used = new Set(groups.flatMap((g) => g.members));
  const rest = inputs.filter((i) => !used.has(i));
  return [
    ...groups,
    ...(rest.length
      ? [{ id: "ungrouped", name: "Ungrouped", icon: "auto", members: rest }]
      : []),
  ];
}

export function replaceGroup(groups: RoomGroup[], group: RoomGroup) {
  return [
    ...groups
      .filter((g) => g.id !== group.id)
      .map((g) => ({
        ...g,
        members: g.members.filter((i) => !group.members.includes(i)),
      }))
      .filter((g) => g.members.length),
    group,
  ];
}

export function GroupStrip({
  group,
  displayLevel,
  highestName,
  allOff,
  off,
  room = false,
  color,
  disabled,
  editingDisabled,
  meter,
  level,
  memberLabel,
  onLevel,
  onOff,
  onRestore,
  onOpen,
  onEdit,
}: {
  group: RoomGroup;
  displayLevel: number;
  highestName?: string;
  allOff: boolean;
  off: boolean;
  room?: boolean;
  color: number;
  disabled: boolean;
  editingDisabled: boolean;
  meter?: ReactNode;
  level?: number;
  memberLabel?: (n: number) => string;
  onLevel: (db: number, commit?: boolean) => void;
  onOff: (commit?: boolean) => void;
  onRestore: () => void;
  onOpen: () => void;
  onEdit: () => void;
}) {
  return (
    <Strip
      name={group.name}
      number={`${group.members.length} INPUTS`}
      icon={group.icon}
      color={color}
      value={off ? (room ? -90 : -120) : displayLevel}
      min={room ? -90 : -120}
      max={room ? 10 : 12}
      offAtMin={room}
      offDetent={!room}
      off={off}
      disabled={disabled || allOff}
      meter={meter}
      level={level}
      onChange={(n, atOff) =>
        atOff || (room && n <= -90) ? onOff() : onLevel(n)
      }
      onCommit={(n, atOff) =>
        atOff || (room && n <= -90) ? onOff(true) : onLevel(n, true)
      }
      onPicture={onOpen}
      foot={
        <div className={`group-actions${allOff ? " stacked" : ""}`}>
          {allOff ? (
            <button onClick={onOpen}>Open inputs</button>
          ) : (
            <button
              disabled={disabled}
              className={off ? "active mute" : ""}
              onClick={() => (off ? onRestore() : onOff(true))}
            >
              {off ? "Restore" : "Off"}
            </button>
          )}
          {group.id !== "ungrouped" && (
            <button disabled={editingDisabled} onClick={onEdit}>
              Edit
            </button>
          )}
        </div>
      }
    >
      <div className="group-summary">
        <span
          className="group-members"
          title={group.members
            .map((n) => (memberLabel ? memberLabel(n) : n))
            .join(" · ")}
        >
          {group.members
            .map((n) => (memberLabel ? memberLabel(n) : n))
            .join(" · ")}
        </span>
        <span className="group-highest" title={highestName}>
          {allOff
            ? "Set an input level first."
            : `Highest: ${highestName || "Input"}`}
        </span>
      </div>
    </Strip>
  );
}

export function InputPicture({
  name,
  disabled,
  onSelect,
  onClose,
}: {
  name: string;
  disabled: boolean;
  onSelect: (icon: string) => void;
  onClose: () => void;
}) {
  return (
    <Modal title={`Picture · ${name}`} onClose={onClose}>
      <div className="picture-grid">
        {Object.entries(instruments).map(([key, symbol]) => (
          <button key={key} disabled={disabled} onClick={() => onSelect(key)}>
            <span>{symbol}</span>
            {key.replaceAll("_", " ")}
          </button>
        ))}
      </div>
    </Modal>
  );
}

export function InputBaseEditor({
  name,
  value,
  off,
  room = false,
  disabled,
  onSave,
  onClose,
}: {
  name: string;
  value: number;
  off: boolean;
  room?: boolean;
  disabled: boolean;
  onSave: (value: number, off: boolean) => void;
  onClose: () => void;
}) {
  const [draft, setDraft] = useState({ value, off });
  return (
    <Modal title={`Retained level · ${name}`} onClose={onClose}>
      <p>
        The group is Off. This edits the retained input level for when the group
        is restored.
      </p>
      <Fader
        name={`${name} retained base`}
        value={draft.value}
        min={room ? -90 : -60}
        max={room ? 10 : 12}
        offDetent={!room}
        off={draft.off}
        disabled={disabled}
        onChange={(n, atOff) => setDraft({ value: n, off: !!atOff })}
        onCommit={(n, atOff) => setDraft({ value: n, off: !!atOff })}
      />
      <div className="actions">
        <button
          disabled={disabled}
          onClick={() => {
            onSave(draft.value, draft.off);
            onClose();
          }}
        >
          Save retained level
        </button>
        <button onClick={onClose}>Cancel</button>
      </div>
    </Modal>
  );
}

export function GroupEditor({
  inputs,
  groups,
  pairs = [],
  disabled = false,
  group,
  onSave,
  onClose,
  onDelete,
}: {
  inputs: { input: number; name: string; label?: string }[];
  groups: RoomGroup[];
  pairs?: number[][];
  disabled?: boolean;
  group?: RoomGroup;
  onSave: (g: RoomGroup) => void;
  onClose: () => void;
  onDelete: () => void;
}) {
  const [name, setName] = useState(group?.name || ""),
    [icon, setIcon] = useState(group?.icon || "auto"),
    [members, setMembers] = useState(group?.members || []),
    [changed, setChanged] = useState(false),
    [discard, setDiscard] = useState(false);
  const toggle = (input: number) => {
    const pair = pairs.find((p) => p.includes(input)) || [input];
    setMembers((old) =>
      old.includes(input)
        ? old.filter((i) => !pair.includes(i))
        : [...new Set([...old, ...pair])],
    );
    setChanged(true);
  };
  return (
    <Modal
      title={group ? "Edit input group" : "Create input group"}
      onClose={() => (changed ? setDiscard(true) : onClose())}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSave({
            id: group?.id || `group-${Date.now()}`,
            name,
            icon,
            members,
          });
        }}
      >
        <label>
          Group name
          <input
            required
            maxLength={80}
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              setChanged(true);
            }}
          />
        </label>
        <label>
          Instrument picture
          <select
            value={icon}
            onChange={(e) => {
              setIcon(e.target.value);
              setChanged(true);
            }}
          >
            {Object.entries(instruments).map(([k, v]) => (
              <option key={k} value={k}>
                {v} {k.replaceAll("_", " ")}
              </option>
            ))}
          </select>
        </label>
        <p>
          Choose the inputs to control together. Moving an input preserves its
          base level and applies this group’s gain.
        </p>
        <div className="group-inputs">
          {inputs.map(({ input, name, label }) => {
            const prior = groups.find((g) => g.members.includes(input));
            return (
              <label key={input}>
                <input
                  type="checkbox"
                  checked={members.includes(input)}
                  onChange={() => toggle(input)}
                />
                <span>
                  <b>
                    {label || input} · {name}
                  </b>
                  <small>{prior?.name || "Ungrouped"}</small>
                </span>
              </label>
            );
          })}
        </div>
        {discard ? (
          <div className="notice">
            <p>Discard your group changes?</p>
            <button type="button" onClick={onClose}>
              Discard changes
            </button>
            <button type="button" onClick={() => setDiscard(false)}>
              Keep editing
            </button>
          </div>
        ) : (
          <div className="actions">
            {group && (
              <button type="button" className="danger" onClick={onDelete}>
                Delete group…
              </button>
            )}
            <button
              type="button"
              onClick={() => (changed ? setDiscard(true) : onClose())}
            >
              Cancel
            </button>
            <button
              className="primary"
              disabled={disabled || !name.trim() || !members.length}
            >
              Save group
            </button>
          </div>
        )}
      </form>
    </Modal>
  );
}
