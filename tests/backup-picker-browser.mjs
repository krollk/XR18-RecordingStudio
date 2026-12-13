import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { preview } from "../frontend/node_modules/vite/dist/node/index.js";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const vite = await preview({
  root: fileURLToPath(new URL("../frontend/", import.meta.url)),
  preview: { host: "127.0.0.1", port: 0, proxy: {} },
});
const [origin] = vite.resolvedUrls.local;

async function exercise(browser, width, height) {
  const page = await browser.newPage({ viewport: { width, height }, hasTouch: width === 390 });
  page.setDefaultTimeout(5000);
  const errors = [], commands = [], saves = [];
  page.on("pageerror", e => errors.push(e.message));
  const frame = {
    state: "idle", engine_online: true, sample_rate: 48000, free_bytes: 1e11,
    engine: { mode: "idle", meters: [], seconds: 0, xruns: 0 },
    routing: { mode: "recording" }, mixer: { channels: [] },
    console: { device: "Test desk", state: "online", last_read_age_ms: 120 },
    soundcheck: { active: false }, sharing: {}, render: { state: "idle" },
    appliance: { links: [], network: [] },
    backups: {
      enabled: false, available: false, path: "", identity: null, revision: "empty",
      message: "Backups are not configured", job: { state: "idle" },
    },
  };
  const disk = {
    path: "/mnt/external", name: "Tour disk", kind: "drive", filesystem: "exfat",
    total_bytes: 2e12, free_bytes: 1.5e12, eligible: true, reason: "", token: "before", saved: false,
  };
  const recorder = {
    ...disk, name: "Recording drive", path: "/mnt/recorder", filesystem: "ntfs3",
    eligible: false, token: "", reason: "Recording drive in use",
  };
  const nas = {
    ...disk, name: "Rehearsal NAS", path: "/media/rehearsal", kind: "network",
    filesystem: "cifs", token: "share",
  };
  let volumes = [recorder, disk, nas];
  let socket;
  const send = () => socket.send(JSON.stringify(frame));
  await page.routeWebSocket("**/ws**", ws => {
    socket = ws;
    ws.onMessage(payload => { if (JSON.parse(payload).command) commands.push(payload); });
    send();
  });
  await page.route("**/api/**", route => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (path === "/api/backup-destinations") {
      assert.equal(req.method(), "POST");
      return route.fulfill({ json: { destinations: volumes, revision: frame.backups.revision } });
    }
    if (path === "/api/backup-settings") {
      assert.equal(req.method(), "POST");
      const body = req.postDataJSON();
      saves.push(body);
      frame.backups = {
        ...frame.backups, enabled: body.enabled, available: true, path: body.path,
        identity: { source: "new-volume", fstype: "exfat" }, revision: "saved",
        message: "Backup storage is available", free_bytes: disk.free_bytes,
      };
      send();
      return route.fulfill({ json: frame.backups });
    }
    if (path === "/api/backup-check") return route.fulfill({ json: frame.backups });
    if (path === "/api/backup" || path === "/api/backup-cancel") commands.push(path);
    return route.fulfill({ json: { sessions: [], takes: [], snapshots: [] } });
  });

  const panel = page.locator(".backup-panel");
  const button = (parent, name) => parent.getByRole("button", { name, exact: true });
  const dialog = page.getByRole("dialog", { name: "Choose backup drive" });
  const radio = name => dialog.getByRole("radio", { name });
  const save = button(dialog, "Save changes");
  const change = button(panel, "Change drive");
  const fits = async () => {
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    assert.ok(await dialog.evaluate(d => d.scrollWidth <= d.clientWidth && d.getBoundingClientRect().width <= innerWidth));
  };

  await page.goto(origin + "#/setup?section=storage");
  await button(panel, "Choose drive").waitFor();
  frame.backups = {
    ...frame.backups, enabled: true, path: "/mnt/absent", revision: "previous",
    identity: { source: "previous-volume", fstype: "ntfs3" },
    message: "Backup destination is missing, unmounted or read-only",
  };
  send();
  await change.waitFor();
  assert.ok(await button(panel, "Back up now").isDisabled());
  assert.match(await panel.innerText(), /missing|unavailable|offline|disconnected/i);
  assert.equal(await panel.getByRole("textbox").count(), 0);
  await change.click();
  await radio(/Tour disk/).waitFor();
  assert.equal(await dialog.getByRole("textbox").count(), 0);
  assert.ok(await radio(/Recording drive/).isDisabled());
  assert.ok(await radio(/Rehearsal NAS/).isEnabled());
  assert.match(await dialog.innerText(), /free|available/i);
  assert.match(await dialog.innerText(), /T[i]?B/i);
  await fits();
  assert.equal(await dialog.getByText(/Saved backup storage is unavailable/).count(), 0);
  const footer = await save.boundingBox();
  for (const toast of await dialog.locator(".feedback-toast").all()) {
    const box = await toast.boundingBox();
    if (box) assert.ok(box.y + box.height <= footer.y);
  }
  await radio(/Tour disk/).check();
  await button(dialog, "Cancel").click();
  await dialog.waitFor({ state: "hidden" });
  assert.deepEqual(saves, []);
  assert.ok(await button(panel, "Back up now").isDisabled());

  await change.click();
  await radio(/Tour disk/).check();
  assert.ok(await save.isEnabled());
  // A replacement at exactly the same mount path must require a fresh choice.
  volumes = [recorder, { ...disk, name: "Replacement disk", token: "after" }, nas];
  await button(dialog, "Refresh drives").click();
  await radio(/Replacement disk/).waitFor();
  assert.ok(!await radio(/Replacement disk/).isChecked());
  assert.ok(await save.isDisabled());
  assert.deepEqual(saves, []);
  await radio(/Replacement disk/).check();
  await save.click();
  await dialog.waitFor({ state: "hidden" });
  assert.deepEqual(saves, [{ path: disk.path, enabled: true, token: "after", revision: "previous" }]);
  assert.ok(await button(panel, "Back up now").isEnabled());
  assert.deepEqual(commands, []);
  assert.deepEqual(errors, []);
  await page.close();
  console.log(width + "px backup picker passed for offline, ineligible, swapped and saved drives");
}

let browser;
try {
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
  await exercise(browser, 390, 844);
  await exercise(browser, 1280, 800);
} finally {
  await browser?.close();
  await vite.close();
}
