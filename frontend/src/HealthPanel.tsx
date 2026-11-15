import { useApp } from "./store";
import { time } from "./api";
export function HealthPanel() {
  const { status: s, prefs, run, busy } = useApp();
  const count = (s?.armed || s?.active)?.channels.length ?? prefs.inputs.length;
  const remaining =
    s?.free_bytes && count
      ? Math.max(0, s.free_bytes - (s.reserve_bytes || 0)) /
        (count * s.sample_rate * 3)
      : 0;
  const clips = (s?.engine.clipped_samples || []).reduce((a, b) => a + b, 0);
  return (
    <section className="health-panel compact-health">
      <div className="health-summary">
        <span>
          <strong>
            {s?.storage_error
              ? "Drive unavailable"
              : count
                ? `≈ ${Math.floor(remaining / 3600)}h ${Math.floor(remaining / 60) % 60}m available`
                : "Select inputs to estimate space"}
          </strong>
        </span>
        <span className={!s?.engine_online ? "error-text" : ""}>
          Audio engine {s?.engine_online ? "ready" : "offline"}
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
        <button disabled={!!busy} onClick={() => run("clear-meters")}>
          Reset peaks
        </button>
        <div className="health-grid">
          <div>
            <span>RECORDING SPACE</span>
            <strong>
              {s?.storage_error
                ? "Drive unavailable"
                : count
                  ? `≈ ${time(remaining)}`
                  : "Select inputs"}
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
