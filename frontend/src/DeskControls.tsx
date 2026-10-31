import {
  memo,
  useEffect,
  useRef,
  type ReactNode,
  type CSSProperties,
} from "react";
import { deskPosition, deskDb } from "./fader";
import { FaderTouch } from "./fader-touch";

export const instruments: Record<string, string> = {
  auto: "◈",
  vocals: "🎤",
  drums: "🥁",
  kick: "◉",
  snare: "🥁",
  toms: "◉",
  cymbals: "◎",
  percussion: "◌",
  guitar: "🎸",
  bass: "🎸",
  keys: "🎹",
  strings: "🎻",
  winds: "🎷",
  playback: "▶",
  mixer: "☷",
  rack_tom: "🥁",
  floor_tom: "🥁",
  hi_hat: "◎",
  cymbal: "◎",
  ride: "◉",
  overhead: "🎙",
  congas: "🪘",
  tambourine: "◌",
  shaker: "🪇",
  cowbell: "♧",
  electric_guitar: "🎸",
  ukulele: "🎸",
  violin: "🎻",
  cello: "🎻",
  piano: "🎹",
  trumpet: "🎺",
  trombone: "🎺",
  saxophone: "🎷",
  flute: "🪈",
  clarinet: "♩",
};
export function picture(icon: string, name: string) {
  if (icon !== "auto") return instruments[icon] || "◈";
  const text = name.toLowerCase();
  const specific: [RegExp, string][] = [
    [/kick|\bbd\b|bass[ -]?drum/, "kick"],
    [/snare|\bsnr\b/, "snare"],
    [/hi[ -]?hat|\bhh\b/, "hi_hat"],
    [/floor[ -]?tom|tom16/, "floor_tom"],
    [/tom/, "rack_tom"],
    [/overhead|\boh\b/, "overhead"],
    [/ride/, "ride"],
    [/cymbal|crash|splash|china/, "cymbal"],
    [/conga|bongo/, "congas"],
    [/tambourine|\btamb\b/, "tambourine"],
    [/shaker|maraca/, "shaker"],
    [/cowbell/, "cowbell"],
    [/trumpet|\btpt\b/, "trumpet"],
    [/trombone|\btbn\b/, "trombone"],
    [/sax/, "saxophone"],
    [/flute/, "flute"],
    [/clarinet/, "clarinet"],
    [/violin|fiddle/, "violin"],
    [/cello/, "cello"],
    [/ukulele|\buke\b/, "ukulele"],
    [/electric|\begtr\b/, "electric_guitar"],
    [/piano/, "piano"],
    [/track|playback|click|sample/, "playback"],
  ];
  const found = specific.find(([pattern]) => pattern.test(text));
  if (found) return instruments[found[1]];
  const kind = /kick/.test(text)
    ? "kick"
    : /snare|drum|tom|hat|crash/.test(text)
      ? "drums"
      : /voc|vox|singer/.test(text)
        ? "vocals"
        : /bass/.test(text)
          ? "bass"
          : /guitar|gtr/.test(text)
            ? "guitar"
            : /key|piano/.test(text)
              ? "keys"
              : "mixer";
  return instruments[kind];
}
const palette = [
  "#8295ad",
  "#ec626d",
  "#86c985",
  "#e2c85e",
  "#639ce0",
  "#c284d6",
  "#57c8c6",
  "#cad5df",
];
export function stripColor(index: number) {
  return palette[Math.abs(index) % palette.length];
}
export const dbText = (value: number, off = -90) =>
  value <= off ? "−∞" : `${value > 0 ? "+" : ""}${value.toFixed(1)}`;
export const Meter = memo(function Meter({
  level = 0,
  label = "Signal level",
}: {
  level?: number;
  label?: string;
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
    >
      <span
        style={{
          transform: `scaleY(${Math.max(0, Math.min(1, (db + 60) / 60))})`,
          background: db > -3 ? "#ed6f62" : db > -12 ? "#d4c768" : "#70d0b2",
        }}
      />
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
}) {
  return (
    <section
      className={`desk-strip ${master ? "desk-master" : ""}`}
      style={{ "--strip-color": stripColor(color) } as CSSProperties}
    >
      <div className="strip-title">
        <small>{number}</small>
        <strong>{name}</strong>
      </div>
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
      <div className="strip-foot">{foot}</div>
    </section>
  );
}
