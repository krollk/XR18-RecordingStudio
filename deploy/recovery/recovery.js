const routing = document.getElementById('routing');
const routingMessages = {
  recover: 'Live routing unverified. Check the mixer, then use Return Live in Studio if available.',
  return: 'Studio reports a saved return. Use Return Live after playback and verify the input sources.',
  live: 'Studio reports live routing. Verify inputs at the desk before performing.',
  unknown: 'Routing unknown. Check the XR18 directly before performing.',
};
const capture = document.getElementById('capture');
const captureMessages = {
  unconfirmed: 'An audio writer may still be active. Keep the Pi powered and the drive attached. Use Retry Stop in Studio.',
  interrupted: 'Recording interrupted. Inspect Library > Trash & recovery in Studio.',
  busy: 'Studio is busy. Check transport in Studio before any drive maintenance.',
  idle: 'Studio reports idle.',
  unknown: 'Recording status unknown. Keep the drive connected and check Studio.',
};
const drive = document.getElementById('drive');
const feedback = document.getElementById('feedback');
const diskCheck = document.getElementById('check-drive');
const retry = document.getElementById('retry');
const refresh = document.getElementById('refresh');
const services = ['web', 'engine', 'sharing'];
const labels = {
  active: 'Online', inactive: 'Offline', failed: 'Failed to start', activating: 'Starting',
  deactivating: 'Stopping', reloading: 'Reloading', unresponsive: 'Not responding', unknown: 'Unknown',
};
document.getElementById('protocol').textContent = location.protocol === 'https:' ? 'HTTPS' : 'HTTP only';
function networkStatus(data = {}) {
  const desk = data.console;
  document.getElementById('links').textContent = data.links?.map(l =>
    l.interface + ' · ' + (l.carrier == null ? 'unknown' : l.carrier ? 'connected' : 'no carrier')).join(', ') || 'Unknown';
  document.getElementById('addresses').textContent = data.network?.map(n =>
    n.interface + ' · ' + n.address).join(', ') || 'Unverified';
  document.getElementById('console').textContent = desk ?
    (desk.device || 'Mixer') + ' · ' + desk.state +
    (desk.last_read_age_ms == null ? '' : ' · ' + (desk.last_read_age_ms / 1000).toFixed(1) + ' s ago') +
    (desk.retry_seconds ? ' · retry in ' + desk.retry_seconds + ' s' : '') : 'Unknown';
}
let nextCheck;
let lastRequest = 0;
async function supportSummary() {
  // This endpoint is independent of live controller and drive checks.
  const requestId = ++lastRequest;
  const panel = document.getElementById("support");
  const lines = [];
  function line(message, warn = false) {
    const p = document.createElement("p");
    p.textContent = message;
    if (warn) p.className = "warning";
    lines.push(p);
  }
  try {
    const data = await request("support");
    if (!Number.isInteger(data.boots) || !Number.isInteger(data.incidents)) throw new Error();
    line(data.boots + (data.boots === 1 ? " boot" : " boots") + " / " + data.incidents +
      (data.incidents === 1 ? " change" : " changes") + " retained.");
    if (data.stale) line("Last sample is stale. Check the live controls before acting.", true);
    else line("Last sample " + Math.floor(data.observed_ms / 1000) + " s after startup.");
    if (data.storage === "unavailable") line("History cannot be saved. The current sample is in memory only.", true);
    if (data.storage === "invalid") line("Earlier history was unreadable. New history has started.", true);
    if (data.storage === "pending") line("Recent changes are waiting to be saved.");
    if (data.last_change) {
      const change = data.last_change;
      line("Last change this boot at " + Math.floor((change.last_ms ?? change.at_ms) / 1000) +
        " s. " + change.component + " / " + change.state + ".");
    }
    if (data.build === "mixed") line("Build differs from its record. Check the component fingerprints before updating.", true);
    else if (data.build === "matched") line("Files matched the build record at the last check.");
    else if (data.build === "deferred") line("Build check deferred until idle.");
    else line("Build identity is incomplete. Check the report before updating.", true);
    if (data.activation === "rolled_back") line("Previous release restored at the last recorded rollback. Check the active build before updating.");
    if (data.activation === "pending" || data.activation === "rollback_failed")
      line("Rollback unverified. Keep the Pi powered and check Studio before another update.", true);
  } catch {
    lines.length = 0;
    line("Diagnostic summary unavailable. Check again after Recovery starts.", true);
  }
  if (requestId === lastRequest) panel.replaceChildren(...lines);
}

function showJob(job) {
  feedback.textContent = job.message || '';
  feedback.dataset.state = job.state;
}

async function request(path, options) {
  const response = await fetch(`/recovery/api/${path}`, { cache: 'no-store', signal: AbortSignal.timeout(8000), ...options });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Recovery diagnostics are unavailable.');
  return data;
}

async function check() {
  clearTimeout(nextCheck);
  void supportSummary();
  refresh.disabled = true;
  diskCheck.disabled = true;
  retry.disabled = true;
  try {
    const data = await request('status');
    networkStatus(data);
    routing.textContent = routingMessages[data.routing] || routingMessages.unknown;
    capture.textContent = captureMessages[data.capture] || captureMessages.unknown;
    drive.textContent = data.drive.message;
    for (const name of services) {
      const field = document.getElementById(name);
      const state = data.services[name];
      field.textContent = labels[state] || labels.unknown;
      field.dataset.state = state;
    }
    const job = data.job;
    showJob(job.state === 'failed' && job.message === data.drive.message
      ? { state: 'failed', message: 'The retry finished. The drive is still offline.' }
      : job);
    retry.disabled = !data.can_retry;
    diskCheck.disabled = !data.can_check;
    nextCheck = setTimeout(check, data.job.state === 'running' ? 1600 : 5000);
  } catch {
    networkStatus();
    nextCheck = setTimeout(check, 5000);
    routing.textContent = routingMessages.unknown;
    capture.textContent = captureMessages.unknown;
    drive.textContent = 'Pi diagnostics did not respond. Check again in a moment.';
    for (const name of services) {
      const field = document.getElementById(name);
      field.textContent = labels.unknown;
      field.dataset.state = 'unknown';
    }
  } finally {
    refresh.disabled = false;
  }
}

async function runDriveOperation(action, pendingMessage) {
  diskCheck.disabled = true;
  retry.disabled = true;
  refresh.disabled = true;
  clearTimeout(nextCheck);
  showJob({ state: 'running', message: pendingMessage });
  try {
    await request(action, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Studio-Client': '1' },
      body: '{}',
    });
    await check();
  } catch (error) {
    await check();
    showJob({ state: 'failed', message: error instanceof SyntaxError ? 'Pi recovery controls are unavailable.' : error.message });
  }
}

diskCheck.addEventListener('click', () => runDriveOperation('check-drive', 'Starting the read-only filesystem check…'));
retry.addEventListener('click', () => runDriveOperation('retry-drive', 'Requesting drive retry…'));
refresh.addEventListener('click', check);
void check();
