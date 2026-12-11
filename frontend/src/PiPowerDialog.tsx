import { Modal } from "./Modal";
import { useApp } from "./store";

export function PiPowerDialog({ onClose }: { onClose: () => void }) {
  const { status, connected, busy, run } = useApp();
  let blocked = "";
  if (!connected || !status?.appliance?.available) {
    blocked = "Pi power controls are unavailable. Check the Studio connection.";
  } else if (busy || status.appliance.job?.state === "running" || status.state !== "idle"
      || status.render.state === "queued" || status.render.state === "rendering") {
    blocked = "Stop or disarm the transport and wait for other Studio activity to finish.";
  } else if (status.soundcheck.return_available) {
    blocked = "Use Return Live before restarting or shutting down the Pi.";
  }

  async function requestPower(action: "restart" | "shutdown") {
    if (!blocked && await run("appliance", { action, confirmed: true })) onClose();
  }

  return (
    <Modal title="Pi power" onClose={onClose}>
      <p><strong>Restart Pi</strong> restarts the Pi and briefly disconnects Studio.</p>
      <p><strong>Shut down Pi</strong> turns it off until you power it on again.</p>
      {blocked && <p role="status" className="hint">{blocked}</p>}
      <div className="actions">
        <button type="button" onClick={onClose}>Cancel</button>
        <button type="button" className="primary" disabled={!!blocked} onClick={() => void requestPower("restart")}>
          Restart Pi
        </button>
        <button type="button" disabled={!!blocked} onClick={() => void requestPower("shutdown")}>
          Shut down Pi
        </button>
      </div>
    </Modal>
  );
}
