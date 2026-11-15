import {
  memo,
  useEffect,
  useRef,
  useState,
  type ReactNode,
  type CSSProperties,
} from "react";
import { deskPosition, deskDb } from "./fader";
import { FaderTouch } from "./fader-touch";
import { InstrumentIcon } from "./InstrumentIcon";
import { Modal } from "./Modal";

export const instruments: Record<string, string> = {
  auto: "Auto",
  vocals: "Vocals",
  drums: "Drums",
  kick: "Kick",
  snare: "Snare",
  toms: "Toms",
  cymbals: "Cymbals",
  percussion: "Percussion",
  guitar: "Guitar",
  bass: "Bass",
  keys: "Keys",
  strings: "Strings",
  winds: "Winds",
  playback: "Playback",
  mixer: "Mixer",
  rack_tom: "Rack tom",
  floor_tom: "Floor tom",
  hi_hat: "Hi hat",
  cymbal: "Cymbal",
  ride: "Ride",
  overhead: "Overhead",
  congas: "Congas",
  tambourine: "Tambourine",
  shaker: "Shaker",
  cowbell: "Cowbell",
  electric_guitar: "Electric guitar",
  ukulele: "Ukulele",
  violin: "Violin",
  cello: "Cello",
  piano: "Piano",
  trumpet: "Trumpet",
  trombone: "Trombone",
  saxophone: "Saxophone",
  flute: "Flute",
  clarinet: "Clarinet",
};
export function picture(icon: string, name: string) {
  return <InstrumentIcon kind={icon} name={name} />;
}
const palette = [
  "var(--channel-neutral)",
  "var(--channel-vocals)",
  "var(--channel-guitars)",
  "var(--channel-bass)",
  "var(--channel-drums)",
  "var(--channel-effects)",
  "var(--channel-other)",
  "var(--channel-master)",
];
export function stripColor(index: number) {
  return palette[Math.abs(index) % palette.length];
}
export const dbText = (value: number, off = -90) =>
  value <= off ? "−∞" : `${value > 0 ? "+" : ""}${value.toFixed(1)}`;
export const Meter = memo(function Meter({
  level = 0,
  label = "Signal level",
  peak,
}: {
  level?: number;
  label?: string;
  peak?: number;
}) {
  const db = level > 0 ? 20 * Math.log10(level) : -90;
  return (
    <div
      className="desk-meter"
      role="meter"
      aria-label={label}
      aria-valuemin={-60}
      aria-valuemax={0}
      aria-valuenow={Math.max(-60, Math.min(0, db))}
      aria-valuetext={level > 0 ? `${db.toFixed(1)} dBFS` : "No signal"}
      style={
        {
          "--meter-level": Math.max(0, Math.min(1, (db + 60) / 60)),
        } as CSSProperties
      }
    >
      <span
        style={{
          background:
            db > -3
              ? "var(--signal-hot)"
              : db > -12
                ? "var(--signal-warm)"
                : "var(--signal-good)",
        }}
      />
      {peak !== undefined && peak > 0 && (
        <i
          className="meter-peak"
          style={
            {
              "--peak-position": `${Math.max(0, Math.min(100, ((20 * Math.log10(peak) + 60) / 60) * 100))}%`,
            } as CSSProperties
          }
        />
      )}
    </div>
  );
});
export function Fader({
  name,
  value,
  min = -90,
  max = 10,
  offAtMin = min !== -60 || max !== 12,
  offDetent = false,
  off = false,
  disabled,
  onChange,
  onCommit,
}: {
  name: string;
  value: number;
  min?: number;
  max?: number;
  offAtMin?: boolean;
  offDetent?: boolean;
  off?: boolean;
  disabled: boolean;
  onChange: (n: number, off?: boolean) => void;
  onCommit: (n: number, off?: boolean) => void;
}) {
  const isOff = offDetent ? off : offAtMin && value <= min;
  const last = useRef({ db: value, off: isOff });
  last.current = { db: value, off: isOff };
  const edited = useRef(false);
  const touch = useRef<FaderTouch | null>(null);
  const pointerType = useRef("");
  const commit = () => {
    if (!edited.current || disabled) return;
    edited.current = false;
    onCommit(last.current.db, last.current.off);
  };
  useEffect(() => {
    if (disabled) {
      touch.current = null;
      edited.current = false;
    }
  }, [disabled]);
  const position = (n: number) => deskPosition(n, min, max, offDetent);
  const change = (db: number, atOff = false) => {
    if (disabled || (db === last.current.db && atOff === last.current.off))
      return;
    edited.current = true;
    last.current = { db, off: atOff };
    onChange(db, atOff);
  };
  const changePosition = (p: number) => {
    if (offDetent && p < position(min) / 2) change(last.current.db, true);
    else {
      const n = deskDb(p, min, max, offDetent);
      change(n, !offDetent && offAtMin && n <= min);
    }
  };
  const finishPointer = (id: number) => {
    if (touch.current && touch.current.pointerId !== id) return;
    touch.current = null;
    // Cancellation after a deliberate drag keeps its last audible value.
    // A cancelled swipe/tap has no edits and never acquires an editing lease.
    commit();
  };
  const nudge = (amount: number) => {
    if (offDetent && isOff && amount < 0) return;
    const next = offDetent && isOff ? min : value + amount;
    const n = Math.round(Math.max(min, Math.min(max, next)) * 10) / 10;
    change(n, !offDetent && offAtMin && n <= min);
    commit();
  };
  const stepButtons = (direction: 1 | -1) => (
    <div
      className={`level-nudges ${direction > 0 ? "level-up" : "level-down"}`}
    >
      {[0.1, 1].map((step) => (
        <button
          key={step}
          type="button"
          aria-label={`${direction > 0 ? "Raise" : "Lower"} ${name} by ${step.toFixed(1)} dB`}
          disabled={disabled}
          onClick={() => nudge(direction * step)}
        >
          {direction > 0 ? "+" : "−"}
          {step.toFixed(1)}
        </button>
      ))}
    </div>
  );
  return (
    <div className="fader-control">
      <input
        className="db-entry"
        aria-label={`${name} level in dB`}
        type="number"
        step="0.1"
        min={min}
        max={max}
        value={isOff ? "" : Math.round(value * 10) / 10}
        placeholder={isOff ? "Off" : undefined}
        disabled={disabled}
        onChange={(e) => {
          if (e.target.value !== "") {
            const n = Math.max(min, Math.min(max, Number(e.target.value)));
            change(n, !offDetent && offAtMin && n <= min);
          }
        }}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") commit();
        }}
      />
      {stepButtons(1)}
      <div className="fader-well">
        <div className="fader-scale" aria-hidden="true">
          {[max, 0, -10, -20, -30, min].map((n, i) => (
            <span
              key={i}
              style={{
                top: `${(1 - (n === min && offDetent ? 0 : position(n))) * 100}%`,
              }}
            >
              {n === min && (offAtMin || offDetent) ? "Off" : n}
            </span>
          ))}
        </div>
        <input
          className="desk-fader"
          type="range"
          aria-label={`${name} fader`}
          aria-orientation="vertical"
          aria-valuetext={isOff ? "Off" : `${dbText(value, -Infinity)} dB`}
          min={0}
          max={1000}
          step={1}
          value={isOff ? 0 : Math.round(position(value) * 1000)}
          disabled={disabled}
          onPointerDown={(e) => {
            pointerType.current = e.pointerType;
            if (e.pointerType !== "touch") return;
            e.preventDefault();
            if (!e.isPrimary || disabled) return;
            const thumb = parseFloat(
              getComputedStyle(e.currentTarget).getPropertyValue(
                "--fader-thumb-size",
              ),
            );
            touch.current = new FaderTouch(
              e.pointerId,
              e.clientX,
              e.clientY,
              isOff ? 0 : position(value),
              e.currentTarget.getBoundingClientRect().height - thumb,
            );
          }}
          onPointerMove={(e) => {
            if (disabled || !touch.current) return;
            const p = touch.current.move(
              e.pointerId,
              e.clientX,
              e.clientY,
              last.current.off ? 0 : position(last.current.db),
            );
            if (p !== null) changePosition(p);
          }}
          onKeyDown={(e) => {
            pointerType.current = "keyboard";
            const step = e.shiftKey ? 1 : 0.1;
            if (
              offDetent &&
              (e.key === "Home" ||
                ((e.key === "ArrowDown" ||
                  e.key === "ArrowLeft" ||
                  e.key === "PageDown") &&
                  (off || value <= min)))
            ) {
              e.preventDefault();
              change(value, true);
              return;
            }
            if (
              offDetent &&
              off &&
              ["ArrowUp", "ArrowRight", "PageUp"].includes(e.key)
            ) {
              e.preventDefault();
              change(min, false);
              return;
            }
            const next =
              e.key === "Home"
                ? min
                : e.key === "End"
                  ? max
                  : e.key === "ArrowUp" || e.key === "ArrowRight"
                    ? value + step
                    : e.key === "ArrowDown" || e.key === "ArrowLeft"
                      ? value - step
                      : e.key === "PageUp"
                        ? value + 1
                        : e.key === "PageDown"
                          ? value - 1
                          : null;
            if (next !== null) {
              e.preventDefault();
              const n =
                Math.round(Math.max(min, Math.min(max, next)) * 10) / 10;
              change(n, !offDetent && offAtMin && n <= min);
            }
          }}
          onChange={(e) => {
            if (!touch.current) changePosition(+e.target.value / 1000);
          }}
          onPointerUp={(e) => finishPointer(e.pointerId)}
          onPointerCancel={(e) => finishPointer(e.pointerId)}
          onLostPointerCapture={(e) => finishPointer(e.pointerId)}
          onKeyUp={commit}
          onBlur={commit}
          onDoubleClick={() => {
            if (pointerType.current === "touch") return;
            change(0, false);
            commit();
          }}
        />
      </div>
      {stepButtons(-1)}
    </div>
  );
}
export function Strip({
  name,
  number,
  color,
  icon = "auto",
  value,
  min,
  max,
  offAtMin,
  offDetent,
  off,
  level,
  meter,
  disabled,
  onChange,
  onCommit,
  children,
  foot,
  onPicture,
  master = false,
  persistentFoot = false,
  onOpen,
  focusTools,
  inlineTools,
  headerAction,
  groupId,
}: {
  name: string;
  number: string;
  color: number;
  icon?: string;
  value: number;
  min?: number;
  max?: number;
  offAtMin?: boolean;
  offDetent?: boolean;
  off?: boolean;
  level?: number;
  meter?: ReactNode;
  disabled: boolean;
  onChange: (n: number, off?: boolean) => void;
  onCommit: (n: number, off?: boolean) => void;
  children?: ReactNode;
  foot?: ReactNode;
  onPicture?: () => void;
  master?: boolean;
  persistentFoot?: boolean;
  onOpen?: () => void;
  focusTools?: ReactNode;
  inlineTools?: ReactNode;
  headerAction?: ReactNode;
  groupId?: string;
}) {
  const [focused, setFocused] = useState(false);
  const controls = (
    <>
      {" "}
      <button
        className="strip-picture"
        aria-label={`${name} instrument picture${onPicture ? ", edit" : ""}`}
        disabled={!onPicture}
        onClick={onPicture}
      >
        {picture(icon, name)}
      </button>
      <div className="strip-controls">{children}</div>
      <div className="strip-level">
        <Fader
          name={name}
          value={value}
          min={min}
          max={max}
          offAtMin={offAtMin}
          offDetent={offDetent}
          off={off}
          disabled={disabled}
          onChange={onChange}
          onCommit={onCommit}
        />
        {meter ??
          (level !== undefined && (
            <Meter level={level} label={`${name} meter`} />
          ))}
      </div>
      {(!persistentFoot || focused) && <div className="strip-foot">{foot}</div>}
    </>
  );
  return (
    <section
      className={`desk-strip ${master ? "desk-master" : ""}`}
      data-group-id={groupId}
      style={
        {
          "--strip-color": master ? "var(--channel-master)" : stripColor(color),
        } as CSSProperties
      }
    >
      <div
        className={
          headerAction ? "strip-heading strip-heading-action" : "strip-heading"
        }
      >
        <button
          type="button"
          className="strip-title"
          aria-label={onOpen ? `Open ${name} inputs` : `Open ${name} controls`}
          title={name}
          onClick={onOpen ?? (() => setFocused(true))}
        >
          <small>{number}</small>
          <strong>
            {name}
            {onOpen && (
              <span className="strip-drill" aria-hidden="true">
                {" "}
                ›
              </span>
            )}
          </strong>
        </button>
        {headerAction}
      </div>
      <output className="master-value">
        {off || value <= (min ?? -90)
          ? "Off"
          : `${dbText(value, -Infinity)} dB`}
      </output>
      {master && (
        <button className="focus-channel" onClick={() => setFocused(true)}>
          Adjust master
        </button>
      )}
      {!focused && <div className="strip-content">{controls}</div>}
      {!focused && persistentFoot && (
        <div className="strip-foot strip-persistent-foot">{foot}</div>
      )}
      {!focused && (
        <div className="strip-inline-tools">
          <div className="strip-inline-content">{inlineTools}</div>
        </div>
      )}
      {focused && (
        <Modal title={`${name} controls`} onClose={() => setFocused(false)}>
          {focusTools}
          <div
            className="focused-channel"
            style={
              {
                "--strip-color": master
                  ? "var(--channel-master)"
                  : stripColor(color),
              } as CSSProperties
            }
          >
            {disabled && (
              <p className="notice">
                These controls are locked. Check the group state or system
                status before adjusting.
              </p>
            )}
            {controls}
          </div>
          <div className="actions">
            <button onClick={() => setFocused(false)}>Done</button>
          </div>
        </Modal>
      )}
    </section>
  );
}
