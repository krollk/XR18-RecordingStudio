import { useEffect, useRef, useState } from "react";
import { formatTime, parseTime } from "./timecode";
export function TimeField({
  label,
  value,
  max,
  onChange,
  disabled = false,
}: {
  label: string;
  value: number;
  max: number;
  onChange: (n: number) => void;
  disabled?: boolean;
}) {
  const [text, setText] = useState(formatTime(value));
  const [error, setError] = useState(false);
  const input=useRef<HTMLInputElement>(null);
  function publish(n:number){setText(formatTime(n));setError(false);input.current?.setCustomValidity("");onChange(n)}
  useEffect(() => {
    setText(formatTime(value));
    setError(false);
    input.current?.setCustomValidity("");
  }, [value]);
  function commit() {
    const n = parseTime(text);
    if (n === null || n < 0 || n > max) {
      setError(true);
      input.current?.setCustomValidity("Enter a valid time inside the take");
      return;
    }
    publish(n);
  }
  return (
    <label className="time-field">
      {label}
      <input
        ref={input}
        aria-label={label}
        aria-invalid={error}
        disabled={disabled}
        value={text}
        onChange={(e) => {setText(e.target.value);const n=parseTime(e.target.value);e.target.setCustomValidity(n===null||n>max?"Enter a valid time inside the take":"")}}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            commit();
          }
          if (e.key === "Escape") {
            setText(formatTime(value));
            setError(false);
            input.current?.setCustomValidity("");
          }
        }}
      />
      {error && (
        <small role="alert">
          Use hh:mm:ss.mmm or seconds, within the take.
        </small>
      )}
      <span className="time-nudge">
        <button
          type="button"
          disabled={disabled}
          aria-label={`${label} minus 10 milliseconds`}
          onClick={() => publish(Math.max(0, value - 0.01))}
        >
          −10 ms
        </button>
        <button
          type="button"
          disabled={disabled}
          aria-label={`${label} plus 10 milliseconds`}
          onClick={() => publish(Math.min(max, value + 0.01))}
        >
          +10 ms
        </button>
      </span>
    </label>
  );
}
