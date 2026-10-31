import { useApp } from "./store";

export function UsbAudioCheck() {
  const { status: s, busy, connected, run } = useApp();
  const check = s?.usb_check;
  const running = check?.state === "running";
  const recovery = !!check?.recovery_required;
  const canCheck =
    connected &&
    !busy &&
    s?.state === "idle" &&
    s.engine_online &&
    s.console.state === "online" &&
    !s.soundcheck.return_available &&
    !["queued", "rendering"].includes(s.render.state) &&
    !running;
  return (
    <section className="usb-audio-check">
      <h2>USB audio check</h2>
      <p>
        Checks audio through the XR18 and restores its settings afterward.
        Briefly reserves the Aux 17/18 input.
      </p>
      <button disabled={!canCheck} onClick={() => run("usb-check")}>
        {running ? "Checking USB audio…" : "Check USB audio"}
      </button>
      {!canCheck && !running && !recovery && (
        <p className="hint">
          Connect the console, stop/disarm and Return Live before checking.
        </p>
      )}
      {check && (
        <p
          role="status"
          aria-live="polite"
          className={
            check.state === "failed"
              ? "error-text"
              : check.state === "passed"
                ? "check-good"
                : "hint"
          }
        >
          {check.message}
          {check.checked_at && (
            <> Checked {new Date(check.checked_at).toLocaleTimeString()}.</>
          )}
        </p>
      )}
      {recovery && (
        <p className="error-text" role="alert">
          Console settings still need recovery. Use Return Live before
          continuing.
        </p>
      )}
      <p className="hint">
        A pass describes this short test. Run it again after reconnecting or
        restarting the mixer.
      </p>
    </section>
  );
}
