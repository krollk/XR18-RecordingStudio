import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { once } from "node:events";
import { build } from "../frontend/node_modules/vite/dist/node/index.js";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const frontend = fileURLToPath(new URL("../frontend/", import.meta.url));
const bundle = await build({
  configFile: false,
  root: frontend,
  publicDir: false,
  base: "/static/ui/",
  build: {
    write: false,
    manifest: "showtime-build.json",
    rollupOptions: {
      input: [resolve(frontend, "tests/shared-showtime.html"), resolve(frontend, "embedded-showtime.html")],
    },
  },
});
const files = new Map((Array.isArray(bundle) ? bundle : [bundle]).flatMap(result =>
  result.output.map(file => [file.fileName, file.type === "chunk" ? file.code : file.source]),
));
files.set("practice-worker.js", await readFile(resolve(frontend, "mobile-public/practice-worker.js")));
const manifest = JSON.parse(files.get("showtime-build.json"));
const workletAsset = manifest["src/stem-pcm-worklet.js"]?.file;
assert.match(workletAsset, /^assets\/stem-pcm-worklet-.*\.js$/);
assert.ok(files.has(workletAsset));
assert.ok(Object.values(manifest).some(entry =>
  entry.assets?.includes(workletAsset) && files.get(entry.file)?.includes("/static/ui/" + workletAsset),
), "The mobile bundle must resolve the same-origin worklet and list it for offline caching");
const embeddedPath = "/xr-personal-mix-native/showtime/";
const embeddedBundle = process.env.EMBEDDED_SHOWTIME_BUNDLE &&
  pathToFileURL(resolve(process.env.EMBEDDED_SHOWTIME_BUNDLE) + "/");
const api = "/api/showtime/v1/";
const requests = [];
const clients = new Set();
const song = {
  id: "fixture", title: "Fixture reference", artist: "Fixture band", bpm: 120, meter: "4/4",
  arrangement: { sections: [{ id: "intro", name: "Intro", bars: 8,
    lyrics: [{text: "Halfway through the beat", repair_position: {start: .125, end: .25}}],
    chords: [{chord: "Am", bar: 1, beat: 1.5, timing_basis: "transcription"}],
  }], cues: [] },
};
const longSong = { ...song, id: "long", title: "A very long closing song title for the phone stage next to Exit",
  artist: "Closing artist", audio_availability: "reference_and_stems" };
const songs = [{ ...song, audio_availability: "reference" },
  { id: "zulu", title: "Zulu", artist: "Alpha", meter: "4/4", bpm: 95, audio_availability: "none" }, longSong,
  ...Array.from({ length: 16 }, (_, i) => ({ id: "other-" + i, title: "Other song " + i, artist: "Other band" }))];
const anchor = { seconds: 0, bar: 1, beat: 1, section_id: "intro" };
const chart = {
  revision: "chart", map_revision: "map", song,
  reference: { anchors: [anchor, { ...anchor, seconds: .5, beat: 2 }] },
};
const state = { instance: "pi", revision: 1, run_id: null, controller: false, available: true };
let broadcasting = false;
let rejectEvents = false;
let rejectCatalog = false;
let refuseStart = false;
let pauseStart;
let finishStart;
let playingSong = song;
let clockRequests = 0;
let clockAvailable = false;
let sampleAgeMs = 0;
const json = (response, value, status = 200) =>
  response.writeHead(status, { "Content-Type": "application/json" }).end(JSON.stringify(value));
const send = response => response.write("data: " + JSON.stringify({...state, sampled_ms: performance.now() - sampleAgeMs}) + "\n\n");
const publish = () => { if (broadcasting) for (const response of clients) send(response); };

const server = createServer(async (request, response) => {
  const path = new URL(request.url, "http://localhost").pathname;
  if (path === "/") return response.writeHead(200).end("Studio fixture");
  if (path === api + "events") {
    if (rejectEvents) return json(response, { error: "Stream fixture unavailable" }, 503);
    response.writeHead(200, { "Content-Type": "text/event-stream" }).flushHeaders();
    clients.add(response);
    response.on("close", () => clients.delete(response));
    if (broadcasting) send(response);
    return;
  }
  if (path === api + "clock") {
    clockRequests++;
    if (clockAvailable) {
      const now = performance.now();
      return json(response, {instance: "pi", received_ms: now, sent_ms: now});
    }
    return json(response, { error: "Clock fixture unavailable" }, 503);
  }
  if (path === api + "catalog") {
    return rejectCatalog ? json(response, { error: "Catalog fixture unavailable" }, 503) : json(response, { songs });
  }
  if (path === api + "chart/playing") {
    const result = state.mode === "reference" ? chart : { revision: chart.revision };
    return json(response, { ...result, song: playingSong });
  }
  if (path === api + "command") {
    const buffers = [];
    for await (const chunk of request) buffers.push(chunk);
    const command = JSON.parse(Buffer.concat(buffers));
    requests.push(command);
    if (command.revision !== state.revision || command.run_id !== state.run_id ||
        command.instance !== state.instance || !state.controller) {
      return json(response, { error: "Playback state changed" }, 409);
    }
    if (command.action === "play") {
      if (refuseStart) return json(response, { error: "Fixture playback failed" }, 409);
      await pauseStart;
      playingSong = songs.find(item => item.id === command.song_id);
    }
    state.revision++;
    if (command.action === "play") {
      Object.assign(state, { run_id: "playing", mode: command.mode, available: false, controllable: true,
        chart_revision: chart.revision, map_revision: command.mode === "reference" ? chart.map_revision : undefined,
        cursor: command.mode === "reference" ? { song_id: song.id, seconds: 0, anchor, paused: false, pending: false } : undefined,
        gains: { reference: .65 } });
    } else if (command.action === "pause" || command.action === "resume") {
      state.cursor.paused = command.action === "pause";
    } else if (command.action === "stop") {
      Object.assign(state, { run_id: null, available: true });
    }
    publish();
    return json(response, { state });
  }
  const embeddedFile = embeddedBundle && path.startsWith(embeddedPath) && /^[/\w.-]+$/.test(path);
  const file = embeddedFile ? path.slice(embeddedPath.length) : path === "/showtime" ? "tests/shared-showtime.html"
    : path === embeddedPath + "index.html" ? "embedded-showtime.html" : path === "/practice-worker.js" ? "practice-worker.js"
    : /^\/static\/ui\/[\w./-]+$/.test(path) ? path.slice("/static/ui/".length) : null;
  const types = { html: "text/html", js: "application/javascript", css: "text/css", json: "application/json", woff2: "font/woff2" };
  if (file) {
    try {
      const body = embeddedFile ? await readFile(new URL(file, embeddedBundle)) : files.get(file);
      if (body !== undefined) {
        return response.writeHead(200, { "Content-Type": types[file.split(".").at(-1)] || "application/octet-stream" }).end(body);
      }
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
    }, exit() { window.exitCalls = (window.exitCalls ?? 0) + 1; },
    connection(status) { window.reportedConnection = status; } };
  });
  await page.goto(origin + "/showtime");
  const color = locator => locator.evaluate(element => getComputedStyle(element).color.match(/\d+/g).map(Number));
  const starting = page.getByRole("status", { name: "Studio connection starting", exact: true });
  await starting.waitFor();
  const startingColor = await color(starting);
  assert.ok(startingColor[1] > startingColor[0], "The signal starts green");
  broadcasting = true;
  publish();
  const button = name => page.getByRole("button", { name, exact: true });
  await page.getByText(/Following only/).waitFor();
  assert.equal(await button("Practice packs").count(), 0);
  const band = button("Live band"), reference = button("Reference");
  const exit = button("Exit Showtime");
  const connected = page.getByRole("status", { name: "Studio connected", exact: true });
  assert.equal(await reference.count(), 0);
  assert.equal(await band.count(), 0);
  assert.equal(await exit.textContent(), "");
  assert.deepEqual(await color(connected), startingColor);
  const signalRect = await connected.boundingBox();
  const exitRect = await exit.boundingBox();
  assert.ok(signalRect.x < exitRect.x && exitRect.x > 1000, "Signal sits beside the top-right exit");

  state.controller = true;
  state.available = false;
  publish();
  const picker = page.getByRole("region", { name: "Saved songs" });
  const search = picker.getByRole("searchbox");
  const sort = picker.getByRole("combobox", { name: "Sort by" });
  const songOption = picker.getByRole("radio", { name: "Fixture reference · Fixture band" });
  await picker.getByRole("radio", { name: "Zulu · Alpha" }).waitFor();
  assert.equal(await picker.getByRole("radio").first().getAttribute("aria-label"), longSong.title + " · " + longSong.artist);
  await sort.selectOption("artist");
  assert.equal(await picker.getByRole("radio").first().getAttribute("aria-label"), "Zulu · Alpha");
  for (const [width, height] of [[1240, 780], [844, 390], [390, 760]]) {
    await page.setViewportSize({ width, height });
    await page.waitForFunction(expected =>
      document.documentElement.style.getPropertyValue("--showtime-pane-height") === expected + "px", height);
    const list = picker.locator(".showtime-picker-list");
    await list.evaluate(element => { element.scrollTop = element.scrollHeight; });
    const layout = await reference.evaluate(button => {
      const pane = button.closest(".shared-showtime-menu");
      const rect = button.getBoundingClientRect();
      return { height: pane.clientHeight,
        measured: document.documentElement.style.getPropertyValue("--showtime-pane-height"),
        footerFits: rect.bottom <= pane.getBoundingClientRect().bottom,
        hitTestable: button.contains(document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2)) };
    });
    assert.equal(layout.measured, height + "px");
    assert.equal(layout.height, height);
    assert.ok(layout.footerFits && layout.hitTestable, "The pane does not clip its playback controls");
    assert.ok(await list.evaluate(element => element.scrollTop > 0));
  }
  await search.fill("reference fixture band");
  assert.equal(await picker.getByRole("radio").count(), 1);
  await page.getByText(/Studio must be idle/).waitFor();
  await songOption.focus();
  await page.keyboard.press("Space");
  assert.equal(await songOption.isChecked(), true);
  assert.equal(await reference.isDisabled(), true);
  assert.equal(await picker.getByRole("checkbox").count(), 0);
  state.available = true;
  publish();
  await page.getByText(/Studio must be idle/).waitFor({ state: "hidden" });
  assert.equal(await band.isEnabled(), true);

  // A stale state stream disables transport and updates the icon without a connection banner.
  broadcasting = false;
  const failed = page.getByRole("status", { name: "Studio connection failed", exact: true });
  await failed.waitFor();
  const failedColor = await color(failed);
  assert.ok(failedColor[0] > failedColor[1], "A failed stream turns the signal red");
  assert.equal(await reference.isDisabled(), true);
  assert.equal(await band.isDisabled(), true);
  assert.equal(await page.getByText(/Connecting to the Pi/).count(), 0);
  broadcasting = true;
  publish();
  await connected.waitFor();
  assert.deepEqual(await color(connected), startingColor);
  await reference.click();
  await button("Pause").click();
  clockAvailable = true;
  state.cursor.seconds = .35;
  publish();
  await page.locator('.showtime-reading .playback-chord[aria-current="true"]').filter({hasText:"Am"}).waitFor();
  await button("Intro, bars 1 to 8").click();
  const preview = page.getByRole("dialog", { name: "Section preview" });
  assert.match(await preview.innerText(), /Bars 1–8/);
  assert.equal(await preview.getByRole("button", {name:"Jump here"}).count(), 0);
  await preview.getByRole("button", {name:"Close",exact:true}).click();
  await button("More").click();
  await button("Browse lyrics").click();
  const sharedLyric = page.locator('.playback-line[aria-current="true"]');
  await sharedLyric.waitFor({timeout: 3000});
  assert.match(await sharedLyric.textContent(), /Halfway through the beat/);
  assert.equal(await page.locator('.showtime-chords strong').first().textContent(), "Am");
  state.cursor.seconds = .15;
  publish();
  await sharedLyric.waitFor({state: "hidden"});
  // The last reported cursor precedes the onset at .25 s. Only the live clock crosses it.
  state.cursor.paused = false;
  sampleAgeMs = 125;
  publish();
  await sharedLyric.waitFor();
  assert.equal(await page.locator('.showtime-chords strong').first().textContent(), "Am");
  state.cursor.paused = true;
  sampleAgeMs = 0;
  publish();
  await button("More").click();
  await button("Resume following").click();
  clockAvailable = false;
  assert.equal(await exit.count(), 1);
  await button("Play").click();
  await button("More").click();
  await page.getByRole("dialog", { name: "More" }).waitFor();
  assert.equal(await button("Practice packs").count(), 0);
  await page.keyboard.press("Escape");
  await button("Stop").click();
  await picker.waitFor();
  assert.equal(await search.inputValue(), "reference fixture band");
  assert.equal(await sort.inputValue(), "artist");
  assert.equal(await songOption.isChecked(), true);

  await band.click();
  await button("Stop").click();
  await picker.waitFor();
  assert.deepEqual(requests.map(command => command.action), ["play", "pause", "resume", "stop", "play", "stop"]);
  assert.deepEqual(requests.map(command => command.revision), [1, 2, 3, 4, 5, 6]);
  assert.equal(requests[0].song_id, song.id);
  assert.equal(requests[0].mode, "reference");
  assert.equal(requests[0].accept_unverified, true);
  assert.equal(requests[4].song_id, song.id);
  assert.equal(requests[4].mode, "band");
  assert.equal(requests[4].accept_unverified, false);
  assert.ok(clockRequests > 0);
  rejectEvents = true;
  await page.reload();
  await failed.waitFor();
  assert.deepEqual(await color(failed), failedColor);
  rejectEvents = false;
  await connected.waitFor();
  assert.deepEqual(await color(connected), startingColor);


  rejectCatalog = true;
  await page.setViewportSize({ width: 360, height: 640 });
  await page.goto(origin + "/showtime?layout=phone");
  const phonePicker = page.getByRole("region", { name: "Song picker" });
  await phonePicker.getByText("Could not load songs. Retrying…").waitFor();
  assert.equal(await band.isDisabled(), true);
  rejectCatalog = false;
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  const phoneSearch = phonePicker.getByRole("searchbox");
  const phoneRows = phonePicker.getByRole("radio");
  await phoneRows.first().waitFor();
  for (const text of ["Saved songs", "Sort by", "Select a song"]) {
    assert.equal(await phonePicker.getByText(text, { exact: true }).count(), 0);
  }
  assert.equal(await page.getByLabel("Appearance").count(), 0);
  assert.equal(await phoneRows.first().getAttribute("aria-label"), longSong.title + " · " + longSong.artist);
  assert.equal(await phoneRows.last().getAttribute("aria-label"), "Zulu · Alpha");
  assert.equal(await reference.isDisabled(), true);

  function phoneRow(name) {
    return phonePicker.getByRole("radio", { name, exact: true });
  }
  const row = radio => radio.locator("..");
  const icon = radio => row(radio).locator("svg");
  for (const [name, availability, description, expectedColor] of [
    [longSong.title + " · " + longSong.artist, "reference_and_stems", "Reference audio and stems", [137, 204, 147]],
    ["Fixture reference · Fixture band", "reference", "Reference audio", [247, 199, 127]],
    ["Zulu · Alpha", "none", "No reference audio", [255, 176, 187]],
    ["Other song 0 · Other band", null, "Audio availability unknown", [175, 189, 211]],
  ]) {
    const radio = phoneRow(name);
    assert.equal(await icon(radio).getAttribute("data-audio"), availability);
    assert.deepEqual(await color(icon(radio)), expectedColor);
    assert.equal(await radio.evaluate(element => document.getElementById(element.getAttribute("aria-describedby")).textContent), description);
  }

  const phoneLayout = await phonePicker.evaluate(picker => {
    const list = picker.querySelector(".showtime-picker-list");
    const [band, reference] = picker.querySelectorAll(".showtime-picker-buttons button");
    const search = picker.querySelector("input[type=search]");
    const first = picker.querySelector(".showtime-picker-song");
    const [title, artist] = first.querySelectorAll("strong, small");
    const bandRect = band.getBoundingClientRect();
    const referenceRect = reference.getBoundingClientRect();
    return {
      scrolls: list.scrollHeight > list.clientHeight && getComputedStyle(list).overflowY === "auto",
      frameless: getComputedStyle(picker).borderTopWidth === "0px" && getComputedStyle(list).borderTopWidth === "0px",
      searchLeft: getComputedStyle(search).textAlign === "left",
      rowLeft: getComputedStyle(title).textAlign === "left",
      stacked: artist.getBoundingClientRect().top >= title.getBoundingClientRect().bottom &&
        first.querySelector("svg").getBoundingClientRect().right < title.getBoundingClientRect().left,
      paired: bandRect.y === referenceRect.y && bandRect.right < referenceRect.left,
      anchored: innerHeight - referenceRect.bottom <= 16 && referenceRect.height >= 44 && bandRect.height >= 44,
    };
  });
  assert.ok(Object.values(phoneLayout).every(Boolean), JSON.stringify({
    ...phoneLayout,
    geometry: await phonePicker.locator(".showtime-picker-song").first().evaluate(row =>
      Object.fromEntries(["svg", "strong", "small"].map(selector => [selector, row.querySelector(selector).getBoundingClientRect()]))),
  }));

  async function checkPhoneHeader(expectedTitle) {
    const title = page.getByRole("heading", { name: expectedTitle, exact: true });
    await title.waitFor();
    const [titleBox, signalBox, exitBox] = await Promise.all([title.boundingBox(), connected.boundingBox(), exit.boundingBox()]);
    assert.ok(titleBox.x < signalBox.x && titleBox.x + titleBox.width <= signalBox.x &&
      signalBox.x < exitBox.x && Math.abs(signalBox.y - exitBox.y) < 1);
    assert.ok(exitBox.x + exitBox.width <= 360 - 12 && exitBox.width >= 44 && exitBox.height >= 44);
  }
  await checkPhoneHeader("Showtime");
  await exit.click();
  assert.equal(await page.evaluate(() => window.exitCalls), 1);

  const pane = phonePicker.locator("..");
  const phoneList = phonePicker.locator(".showtime-picker-list");
  await phoneList.evaluate(element => { element.scrollTop = element.scrollHeight; });
  assert.ok(await phoneList.evaluate(element => element.scrollTop > 0));
  assert.equal(await pane.evaluate(element => element.scrollTop), 0);
  assert.equal(await reference.isVisible(), true);

  await page.evaluate(() => { document.documentElement.style.fontSize = "28px"; });
  await phoneSearch.fill("long closing artist");
  assert.equal(await phoneRows.count(), 1);
  const longRow = phoneRow(longSong.title + " · " + longSong.artist);
  await row(longRow).click();
  assert.equal(await longRow.isChecked(), true);
  assert.equal(await phonePicker.locator(".showtime-picker-footer").getByText(longSong.title).count(), 0);
  assert.equal(await pane.evaluate(element => element.scrollWidth), 360);

  pauseStart = new Promise(resolve => { finishStart = resolve; });
  await band.click();
  await phonePicker.getByText("Preparing playback…").waitFor();
  assert.equal(await reference.isDisabled(), true);
  finishStart();
  pauseStart = null;
  await checkPhoneHeader(longSong.title);
  await exit.click();
  assert.equal(await page.evaluate(() => window.exitCalls), 2);
  assert.equal(state.run_id, "playing");
  await button("Stop").click();
  await phonePicker.waitFor();
  assert.equal(await longRow.isChecked(), true);

  refuseStart = true;
  await reference.click();
  await page.getByText("Fixture playback failed").waitFor();
  refuseStart = false;
  await reference.click();
  await checkPhoneHeader(longSong.title);
  await button("Stop").click();
  await phonePicker.waitFor();
  const phoneCommands = requests.slice(6).filter(command => command.action === "play");
  assert.deepEqual(phoneCommands.map(command => [command.song_id, command.mode, command.accept_unverified]), [
    [longSong.id, "band", false], [longSong.id, "reference", true], [longSong.id, "reference", true],
  ]);

  await page.goto(origin + "/showtime?view=practice&layout=phone");
  await page.getByRole("heading", { name: "Practice downloads" }).waitFor();
  await button("Download").first().waitFor();
  assert.equal(await page.locator(".showtime-phone").count(), 0);
  assert.equal(await band.count(), 0);
  {
    await page.goto(origin + embeddedPath + "index.html?layout=phone");
    const embeddedPicker = page.getByRole("region", { name: "Song picker" });
    const embeddedRows = embeddedPicker.getByRole("radio");
    const fixture = embeddedPicker.getByRole("radio", { name: "Fixture reference · Fixture band" });
    await fixture.waitFor();
    await page.waitForFunction(() => window.reportedConnection === "connected");
    assert.equal(await page.getByRole("heading", { name: "Showtime" }).count(), 0);
    assert.equal(await exit.count(), 0);
    assert.equal(await band.evaluate(element => getComputedStyle(element).justifyContent), "center");
    const box = await fixture.locator("..").boundingBox();
    await page.mouse.move(box.x + 60, box.y + box.height / 2);
    await page.mouse.down();
    await new Promise(resolve => setTimeout(resolve, 570));
    await page.mouse.up();
    assert.equal(await embeddedRows.first().getAttribute("aria-label"), "Fixture reference · Fixture band");
    assert.equal(await fixture.isChecked(), false);
    assert.equal(await reference.isDisabled(), true);
    await page.reload();
    await fixture.waitFor();
    assert.equal(await embeddedRows.first().getAttribute("aria-label"), "Fixture reference · Fixture band");
    await fixture.focus();
    await page.keyboard.press("Shift+F10");
    assert.equal(await embeddedRows.first().getAttribute("aria-label"), longSong.title + " · " + longSong.artist);
  }
  const browserShowtime = await browser.newPage();
  await browserShowtime.goto(origin + "/showtime");
  await browserShowtime.getByRole("button", { name: "Exit Showtime" }).click();
  await browserShowtime.waitForURL(origin + "/");
  assert.deepEqual(errors, []);
  console.log("Showtime search, sorting, persistent selection, responsive footer, connection icon, role gating, direct Live band and Reference start, downloads, and the compact phone picker and playback header passed.");
} finally {
  clearInterval(heartbeats);
  await browser?.close();
  server.close();
  server.closeAllConnections();
}
