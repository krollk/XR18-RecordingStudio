import { useEffect, useRef, useState } from "react";
import { Modal } from "./Modal";

export function PanControl({
  name,
  value,
  disabled,
  onChange,
  onCommit,
}: {
  name: string;
  value: number;
  disabled: boolean;
  onChange: (n: number) => void;
  onCommit: (n: number) => void;
}) {
  const [open, setOpen] = useState(false);
  const last = useRef(value),
    dirty = useRef(false);
  const touch = useRef<{
    id: number;
    x: number;
    y: number;
    moved: boolean;
  } | null>(null);
  const pointerType = useRef("");
  last.current = value;
  useEffect(() => {
    if (disabled) {
      dirty.current = false;
      touch.current = null;
    }
  }, [disabled]);
  const label =
    value === 0
      ? "Centre"
      : `${Math.round(Math.abs(value) * 100)}${value < 0 ? " L" : " R"}`;
  function change(n: number) {
    if (disabled || last.current === n) return;
    last.current = n;
    dirty.current = true;
    onChange(n);
  }
  function commit() {
    if (!dirty.current || disabled) return;
    dirty.current = false;
    onCommit(last.current);
  }
  function close() {
    commit();
    setOpen(false);
  }
  const range = { type: "range", min: -1, max: 1, step: 0.01, value, disabled };
  return (
    <>
      <div className="pan-control">
        <span className="pan-inline-label">{label}</span>
        <button
          className="pan-touch-button"
          disabled={disabled}
          aria-label={`${name} pan: ${label}, edit`}
          onClick={() => setOpen(true)}
        >
          Pan · {label}
        </button>
        <input
          {...range}
          className="pan-inline"
          aria-label={`${name} pan`}
          onPointerDown={(e) => {
            pointerType.current = e.pointerType;
            if (e.pointerType !== "touch") return;
            e.preventDefault();
            if (e.isPrimary)
              touch.current = {
                id: e.pointerId,
                x: e.clientX,
                y: e.clientY,
                moved: false,
              };
          }}
          onPointerMove={(e) => {
            const t = touch.current;
            if (
              t?.id === e.pointerId &&
              Math.hypot(e.clientX - t.x, e.clientY - t.y) > 8
            )
              t.moved = true;
          }}
          onPointerUp={(e) => {
            const t = touch.current;
            if (e.pointerType === "touch") {
              if (t?.id === e.pointerId && !t.moved) setOpen(true);
              touch.current = null;
            } else commit();
          }}
          onPointerCancel={() => {
            touch.current = null;
            commit();
          }}
          onChange={(e) => {
            if (pointerType.current !== "touch") change(+e.target.value);
          }}
          onKeyDown={() => {
            pointerType.current = "keyboard";
          }}
          onKeyUp={commit}
          onBlur={commit}
          onDoubleClick={() => {
            if (pointerType.current !== "touch") {
              change(0);
              commit();
            }
          }}
        />
      </div>
      {open && (
        <Modal title={`${name} pan`} onClose={close}>
          <div className="pan-editor">
            <output aria-live="polite">{label}</output>
            <input
              {...range}
              aria-label={`${name} pan position`}
              onChange={(e) => change(+e.target.value)}
              onPointerUp={commit}
              onPointerCancel={commit}
              onKeyUp={commit}
              onBlur={commit}
            />
            <div className="actions">
              <button
                disabled={disabled}
                onClick={() => {
                  change(-1);
                  commit();
                }}
              >
                Left
              </button>
              <button
                disabled={disabled}
                onClick={() => {
                  change(0);
                  commit();
                }}
              >
                Centre
              </button>
              <button
                disabled={disabled}
                onClick={() => {
                  change(1);
                  commit();
                }}
              >
                Right
              </button>
            </div>
            <div className="actions">
              <button className="primary" onClick={close}>
                Done
              </button>
            </div>
          </div>
        </Modal>
      )}
    </>
  );
}
