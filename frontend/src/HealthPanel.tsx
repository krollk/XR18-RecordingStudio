import { useApp } from "./store";
import { time } from "./api";
import { headroom } from "./recording-headroom";
export function HealthPanel({ inputs }: { inputs?: number }) {
  const { status, prefs, run, busy, connected } = useApp();
  const s = connected ? status : null;
  const count = (s?.active || s?.armed)?.channels.length ?? inputs ?? prefs.inputs.length;
  const remaining = s ? headroom(s, count).seconds : null;
  const clips = (s?.engine.clipped_samples || []).reduce((a, b) => a + b, 0);
  return (
    <section className="health-panel compact-health">
      <div className="health-summary">
        <span>
          <strong>
            {s?.storage_error
              ? "Drive unavailable"
              : remaining != null
                ? `≈ ${Math.floor(remaining / 3600)}h ${Math.floor(remaining / 60) % 60}m available`
                : count ? "Recording time unavailable" : "Select inputs to estimate space"}
          </strong>
        </span>
        <span className={!s?.engine_online ? "error-text" : ""}>
          Audio engine {!connected ? "unverified" : s?.engine_online ? "ready" : "offline"}
        </span>
        {!!(s?.engine.xruns || clips) && (
          <span className="clip-alert">
            {s?.engine.xruns || 0} overruns · {clips} near-full-scale samples
          </span>
        )}
      </div>
      {s?.health?.usb === "Not detected" && (
        <p className="error-text" role="alert">
          XR18 USB audio is not detected.
        </p>
      )}
      {s?.health?.power &&
        !["Healthy", "Unavailable"].includes(s.health.power) && (
          <p className="error-text" role="status">
            Pi health: {s.health.power}
          </p>
        )}
      <details className="inline-details">
        <summary>Recording health details</summary>
        <button disabled={!connected || !!busy} onClick={() => run("clear-meters")}>
          Reset peaks
        </button>
        <div className="health-grid">
          <div>
            <span>RECORDING SPACE</span>
            <strong>
              {s?.storage_error
                ? "Drive unavailable"
                : remaining != null
                  ? `≈ ${time(remaining)}`
                  : count ? "Unverified" : "Select inputs"}
            </strong>
            <small>{count} inputs · reserve excluded</small>
          </div>
          <div>
            <span>USB AUDIO</span>
            <strong>
              {s?.engine.simulated
                ? "Simulated"
                : s?.health?.usb || "Checking…"}
            </strong>
            <small>
              Engine {s?.engine_online ? "ready" : "offline"} ·{" "}
              {s?.engine.xruns || 0} overruns · {clips} near-full-scale samples
            </small>
          </div>
          <div>
            <span>CONSOLE NETWORK</span>
            <strong>
              {s?.console.state || s?.console.status || "Unknown"}
            </strong>
            <small>{s?.mixer.ip || "No address"}</small>
          </div>
          <div>
            <span>PI HEALTH</span>
            <strong>
              {s?.health?.temperature_c != null
                ? `${s.health.temperature_c.toFixed(1)} °C`
                : "Temperature unavailable"}
            </strong>
            <small>{s?.health?.power || "Checking…"}</small>
          </div>
        </div>
        {s?.storage_error && (
          <p className="error-text" role="alert">
            {s.storage_error}
          </p>
        )}
        <p className="hint">
          Peak hold and clip indicators reset at the start of monitoring or
          recording.
        </p>
      </details>
    </section>
  );
}
