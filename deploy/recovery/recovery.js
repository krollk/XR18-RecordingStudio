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
let nextCheck;

function showJob(job) {
  feedback.textContent = job.message || '';
  feedback.dataset.state = job.state;
}

async function request(path, options) {
  const response = await fetch(`/recovery/api/${path}`, { cache: 'no-store', ...options });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Recovery diagnostics are unavailable.');
  return data;
}

async function check() {
  clearTimeout(nextCheck);
  refresh.disabled = true;
  diskCheck.disabled = true;
  retry.disabled = true;
  try {
    const data = await request('status');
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
    if (data.job.state === 'running') nextCheck = setTimeout(check, 1600);
  } catch {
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
