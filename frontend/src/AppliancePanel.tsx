import { useEffect, useState } from "react";
import { useApp } from "./store";
import { Modal } from "./Modal";
import type { Status } from "./types";
type Appliance = NonNullable<Status["appliance"]>;
export function AppliancePanel({ onOpenPower }: { onOpenPower: () => void }) {
  const { status: s, busy, connected, run } = useApp();
  const appliance = (s?.appliance || {}) as Appliance;
  const [action, setAction] = useState(""),
    [release, setRelease] = useState(""),
    [checks, setChecks] = useState<
      { name: string; ok: boolean; message: string }[]
    >([]);
  const idle = connected && s?.state === "idle" && !busy && appliance.job?.state !== "running";
  const canSwitch = idle && appliance.available && !s?.armed && !s?.active &&
    !s?.soundcheck.return_available && !s?.soundcheck.recovery_required &&
    !s?.storage_error && s?.engine_online;
  const canInstall = canSwitch && !appliance.activation_pending;
  const [deviceNow, setDeviceNow] = useState(Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setDeviceNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const clock = appliance.clock;
  const formatTime = (value: number) => new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium", timeStyle: "short", timeZone: clock?.timezone || "UTC",
  }).format(value);
  const canSetClock = idle && appliance.available && clock?.available && !s?.soundcheck.return_available;
  const names: Record<string, string> = {
    clock: "Set time from this device",
    eject: "Eject recording drive",
    update: "Install prepared update",
    rollback: "Restore previous release",
  };
  return (
    <section className="appliance-panel">
      <div className="section-heading">
        <h2>Appliance & diagnostics</h2>
        <span className="badge">{appliance.current || "Local studio"}</span>
      </div>
      <div className="appliance-grid">
        <div>
          <h3>Date & time</h3>
          <p>Pi: {clock?.available ? formatTime(clock.unix_ms) : "Unavailable"}<br />
            This device: {formatTime(deviceNow)}<br />
            Time zone: {clock?.timezone || "UTC"}</p>
          <p className="hint">
            {clock?.source === "internet" ? "Network time synchronized."
              : clock?.source === "device" ? "Time set from a device during this startup."
                : "Check the Pi's clock before recording offline."}
          </p>
          <button disabled={!canSetClock} onClick={() => setAction("clock")}>
            Set time from this device…
          </button>
          <p className="hint">
            After each offline power-on, set the time from your phone or tablet before recording.
            No internet is needed. Stop the transport and Return Live first.
          </p>
          {clock?.error && <p className="error-text">{clock.error}</p>}
        </div>
        <div>
          <h3>Connection check</h3>
          <p>
            Checks the mounted drive, USB audio and console routing without
            changing the mixer.
          </p>
          <button
            disabled={!idle}
            onClick={async () => {
              const r = await run<{ checks: typeof checks }>("diagnostics");
              if (r) setChecks(r.checks);
            }}
          >
            Run diagnostics
          </button>
          {checks.map((c) => (
            <p key={c.name} className={c.ok ? "check-good" : "error-text"}>
              {c.ok ? "✓" : "!"} {c.name}: {c.message}
            </p>
          ))}
          {appliance.network?.map((n) => (
            <small className="network-address" key={n.interface + n.address}>
              {n.interface}: {n.address}
            </small>
          ))}
        </div>
        <div>
          <h3>Updates & rollback</h3>
          {appliance.activation_pending && <div className="appliance-warning" role="alert">
            <strong>Rollback pending</strong>
            <p>Check transport and Return Live. When the drive and engine are ready,
              choose Roll back to restore the previous release.</p>
          </div>}
          <label>
            Prepared release
            <select
              disabled={!canInstall}
              value={release}
              onChange={(e) => setRelease(e.target.value)}
            >
              <option value="">Choose release</option>
              {appliance.releases
                ?.filter((r) => r.id !== appliance.current)
                .map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.label}
                  </option>
                ))}
            </select>
          </label>
          <div className="actions">
            <button
              disabled={!canInstall || !release}
              onClick={() => setAction("update")}
            >
              Install update…
            </button>
            <button
              disabled={!canSwitch || !appliance.previous}
              onClick={() => setAction("rollback")}
            >
              Roll back…
            </button>
          </div>
          <p className="hint">
            Releases are prepared locally by the administrator. Installation
            verifies checksums and checks the controller, engine and drive.
            If startup fails, rollback waits until it is safe to stop Studio.
          </p>
        </div>
        <div>
          <h3>Power & drive</h3>
          <div className="actions">
            <button
              disabled={!idle || !appliance.available}
              onClick={() => setAction("eject")}
            >
              Eject drive…
            </button>
            <button
              type="button"
              aria-haspopup="dialog"
              onClick={onOpenPower}
            >
              Pi power…
            </button>
          </div>
          <p className="hint">
            Return Live first. Eject waits for drive writes and stops Windows
            sharing. After reconnecting an ejected drive, restart the Pi to
            mount it again.
          </p>
        </div>
      </div>
      {appliance.job?.message && (
        <p
          role="status"
          className={appliance.job.state === "failed" ? "error-text" : ""}
        >
          {appliance.job.message}
        </p>
      )}
      {!appliance.available && (
        <p className="hint">
          Appliance controls are not installed or are unavailable on this host.
        </p>
      )}
      {action && (
        <Modal title={names[action]} onClose={() => setAction("")}>
          <p>
            {action === "clock"
              ? `Set the Pi to ${formatTime(deviceNow)} (${clock?.timezone || "UTC"})? Check that this device's date and time are correct. Existing recording timestamps will stay as they are.`
              : action === "eject"
                ? "Sharing will stop and the app will briefly restart to release the drive. Wait for “safely ejected” after reconnecting before unplugging it."
                : `The app will briefly disconnect while switching to ${action === "rollback" ? appliance.previous : release}. Recordings stay on the recording drive.`}
          </p>
          <div className="actions">
            <button onClick={() => setAction("")}>Cancel</button>
            <button
              className="primary"
              disabled={action === "clock" ? !canSetClock : action === "update" ? !canInstall
                : action === "rollback" ? !canSwitch : !idle}
              onClick={async () => {
                const result = action === "clock"
                  ? await run("clock", { unix_ms: Date.now(), confirmed: true })
                  : await run("appliance", { action, release, confirmed: true });
                if (result) setAction("");
              }}
            >
              {names[action]}
            </button>
          </div>
        </Modal>
      )}
    </section>
  );
}
