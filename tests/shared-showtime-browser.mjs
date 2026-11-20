import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { once } from "node:events";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const bundle = new URL("../studio/static/ui/", import.meta.url);
const api = "/api/showtime/v1/";
const requests = [];
const clients = new Set();
const song = {
  id: "fixture", title: "Fixture reference", artist: "Fixture band", bpm: 120, meter: "4/4",
  arrangement: { sections: [{ id: "intro", name: "Intro", bars: 8, lyrics: [] }], cues: [] },
};
const anchor = { seconds: 0, bar: 1, beat: 1, section_id: "intro" };
const chart = {
  revision: "chart", map_revision: "map", song,
  reference: { anchors: [anchor, { ...anchor, seconds: .5, beat: 2 }] },
};
const state = { instance: "pi", revision: 1, run_id: null, controller: false, available: true };
let broadcasting = true;
let clockRequests = 0;
const json = (response, value, status = 200) =>
  response.writeHead(status, { "Content-Type": "application/json" }).end(JSON.stringify(value));
const send = response => response.write("data: " + JSON.stringify(state) + "\n\n");
const publish = () => { if (broadcasting) for (const response of clients) send(response); };

const server = createServer(async (request, response) => {
  const path = new URL(request.url, "http://localhost").pathname;
  if (path === "/") return response.writeHead(200).end("Studio fixture");
  if (path === api + "events") {
    response.writeHead(200, { "Content-Type": "text/event-stream" }).flushHeaders();
    clients.add(response);
    response.on("close", () => clients.delete(response));
    if (broadcasting) send(response);
    return;
  }
  if (path === api + "clock") {
    clockRequests++;
    return json(response, { error: "Clock fixture unavailable" }, 503);
  }
  if (path === api + "catalog") return json(response, { songs: [song] });
  if (path === api + "chart/playing") return json(response, chart);
  if (path === api + "command") {
    const buffers = [];
    for await (const chunk of request) buffers.push(chunk);
    const command = JSON.parse(Buffer.concat(buffers));
    requests.push(command);
    if (command.revision !== state.revision || command.run_id !== state.run_id ||
        command.instance !== state.instance || !state.controller) {
      return json(response, { error: "Playback state changed" }, 409);
    }
    state.revision++;
    if (command.action === "play") {
      Object.assign(state, { run_id: "playing", mode: "reference", available: false, controllable: true,
        chart_revision: chart.revision, map_revision: chart.map_revision,
        cursor: { song_id: song.id, seconds: 0, anchor, paused: false, pending: false },
        gains: { reference: .65 } });
    } else if (command.action === "pause" || command.action === "resume") {
      state.cursor.paused = command.action === "pause";
    } else if (command.action === "stop") {
      Object.assign(state, { run_id: null, available: true });
    }
    publish();
    return json(response, { state });
  }
  const file = path === "/showtime" ? "index.html" : path === "/practice-worker.js" ? "practice-worker.js"
    : /^\/static\/ui\/[\w./-]+$/.test(path) ? path.slice("/static/ui/".length) : null;
  const types = { html: "text/html", js: "application/javascript", css: "text/css", json: "application/json" };
  if (file) {
    try {
      const body = await readFile(new URL(file, bundle));
      return response.writeHead(200, { "Content-Type": types[file.split(".").at(-1)] || "application/octet-stream" }).end(body);
    } catch {}
  }
  response.writeHead(404).end();
});
const heartbeats = setInterval(publish, 250);
server.listen(0, "127.0.0.1");
await once(server, "listening");
const origin = "http://127.0.0.1:" + server.address().port;
let browser;
try {
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH });
  const page = await browser.newPage({ viewport: { width: 1240, height: 780 } });
  page.setDefaultTimeout(9000);
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.addInitScript(() => {
    // Match the message sent by Android when the embedded screen calls ready().
    window.XRPersonalMix = { ready() {
      const message = JSON.stringify({ type: "xr-personal-mix-binding",
        binding: { token: "fixture", studio_id: "fixture" } });
      window.postMessage(message, location.origin);
    } };
  });
  await page.goto(origin + "/showtime");
  const button = name => page.getByRole("button", { name, exact: true });
  await page.getByText(/Following only/).waitFor();
  assert.equal(await button("Practice packs").count(), 0);
  assert.equal(await button("Play on Pi").count(), 0);

  state.controller = true;
  state.available = false;
  publish();
  const songPicker = page.getByLabel("Song", { exact: true });
  await songPicker.selectOption(song.id);
  await page.getByLabel("Playback", { exact: true }).selectOption("reference");
  const playOnPi = button("Play on Pi");
  const confirmMap = page.getByRole("checkbox", { name: "Use the retained reference timing map" });
  await page.getByText(/Studio must be idle/).waitFor();
  await confirmMap.check();
  assert.equal(await playOnPi.isDisabled(), true);
  await confirmMap.uncheck();
  state.available = true;
  publish();
  await page.getByText("Waiting for song", { exact: true }).waitFor();
  assert.equal(await playOnPi.isDisabled(), true);

  // Once the state stream goes stale, an old available revision must not open transport.
  broadcasting = false;
  await confirmMap.check();
  await page.getByText("Connecting to the Pi…", { exact: true }).waitFor();
  assert.equal(await playOnPi.isDisabled(), true);
  broadcasting = true;
  publish();
  await playOnPi.click();
  await button("Pause").click();
  await button("Play").click();
  await button("More").click();
  await page.getByRole("dialog", { name: "More" }).waitFor();
  assert.equal(await button("Practice packs").count(), 0);
  await page.keyboard.press("Escape");
  await button("Stop").click();
  await page.getByText("Waiting for song", { exact: true }).waitFor();

  assert.deepEqual(requests.map(command => command.action), ["play", "pause", "resume", "stop"]);
  assert.deepEqual(requests.map(command => command.revision), [1, 2, 3, 4]);
  assert.equal(requests[0].song_id, song.id);
  assert.equal(requests[0].mode, "reference");
  assert.equal(requests[0].accept_unverified, true);
  assert.ok(clockRequests > 0);

  await page.goto(origin + "/showtime?view=practice");
  await page.getByRole("heading", { name: "Practice downloads" }).waitFor();
  await button("Download").waitFor();
  assert.equal(await playOnPi.count(), 0);
  const browserShowtime = await browser.newPage();
  await browserShowtime.goto(origin + "/showtime");
  await browserShowtime.getByRole("button", { name: "Exit Showtime" }).click();
  await browserShowtime.waitForURL(origin + "/");
  assert.deepEqual(errors, []);
  console.log("Shared Showtime Reference start, pause, resume and stop passed with the clock unavailable. Stale state, permissions and the separate download page passed.");
} finally {
  clearInterval(heartbeats);
  await browser?.close();
  server.close();
  server.closeAllConnections();
}
