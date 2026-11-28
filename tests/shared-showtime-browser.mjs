import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { once } from "node:events";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const bundle = process.env.SHOWTIME_UI_BUNDLE  ? pathToFileURL(resolve(process.env.SHOWTIME_UI_BUNDLE) + "/")  : new URL("../studio/static/ui/", import.meta.url);
const embeddedPath = "/xr-personal-mix-native/showtime/";
const embeddedBundle = process.env.EMBEDDED_SHOWTIME_BUNDLE &&
  pathToFileURL(resolve(process.env.EMBEDDED_SHOWTIME_BUNDLE) + "/");
const api = "/api/showtime/v1/";
const requests = [];
const clients = new Set();
const song = {
  id: "fixture", title: "Fixture reference", artist: "Fixture band", bpm: 120, meter: "4/4",
  arrangement: { sections: [{ id: "intro", name: "Intro", bars: 8, lyrics: [] }], cues: [] },
};
const longSong = { ...song, id: "long", title: "A very long closing song title for the phone stage next to Exit",
  artist: "Closing artist", audio_availability: "reference_and_stems" };
const chord = (name, bar, beat) => ({ chord: name, bar, beat, timing_basis: "transcription" });
const waitingSections = Array.from({ length: 10 }, (_, i) => ({
  id: "break-" + i, name: "Instrumental break " + (i + 1), bars: 1, lyrics: [],
  chords: i === 0 ? [chord("Em7", 1, 1), chord("Cadd9", 1, 3)] : [],
}));
const readingSong = { ...song, id: "reading", title: "Reading window fixture", arrangement: { cues: [],
  sections: [{ id: "verse", name: "Verse", bars: 2,
    lyrics: [{ text: "Sing the whole current line across a wrapped stage.", repair_position: { start: 0, end: .5 } }],
    chords: [chord("Am", 1, 1), chord("F", 1, 2)] },
    ...waitingSections, { id: "chorus", name: "Chorus", bars: 2, meter: "3/4",
      lyrics: [{ text: "The full next line is here before the chorus.", repair_position: { start: null, end: null } },
        { text: "The first line with confirmed chorus timing.", repair_position: { start: 0, end: .5 } },
        { text: "One more line after the first phrase.", repair_position: { start: .5, end: 1 } }],
      chords: [chord("G", 1, 1), chord("D/F♯", 1, 3)] }],
} };
const songs = [{ ...song, audio_availability: "reference" },
  { id: "zulu", title: "Zulu", artist: "Alpha", meter: "4/4", bpm: 95, audio_availability: "none" }, longSong, readingSong,
  ...Array.from({ length: 16 }, (_, i) => ({ id: "other-" + i, title: "Other song " + i, artist: "Other band" }))];
const anchor = { seconds: 0, bar: 1, beat: 1, section_id: "intro" };
const chart = {
  revision: "chart", map_revision: "map", song,
  reference: { anchors: Array.from({ length: 8 }, (_, i) => ({
    ...anchor, seconds: i * .5, bar: Math.floor(i / 4) + 1, beat: i % 4 + 1,
  })) },
};
const state = { ready: null, instance: "pi", revision: 1, run_id: null, controller: false, available: true };
let broadcasting = false;
let rejectEvents = false;
let rejectCatalog = false;
let refuseStart = false;
let pauseStart;
let finishStart;
let playingSong = song;
let clockRequests = 0;
let clockEnabled = false;
let stageTiming;
let sequence = 0;
let legacy = false;
const json = (response, value, status = 200) =>
  response.writeHead(status, { "Content-Type": "application/json" }).end(JSON.stringify(value));
const send = response => {
  const snapshot = { ...state, ...(state.run_id && stageTiming ? stageTiming() : {}) };
  if (legacy) delete snapshot.ready;
  response.write("data: " + JSON.stringify(snapshot) + "\n\n");
};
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
    if (clockEnabled) return json(response, { instance: "pi", received_ms: performance.now(), sent_ms: performance.now() });
    return json(response, { error: "Clock fixture unavailable" }, 503);
  }
  if (path === api + "catalog") {
    return rejectCatalog ? json(response, { error: "Catalog fixture unavailable" }, 503) : json(response, { songs });
  }
  if (path.startsWith(api + "catalog/") && path.endsWith("/chart")) {
    if (legacy) return json(response, { error: "Not found" }, 404);
    return json(response, { revision: chart.revision, map_revision: null,
      song: songs.find(item => item.id === path.split("/").at(-2)) });
  }
  if (legacy && path === api + "pack/reading") return json(response, { song: readingSong });
  if (path === api + "chart/playing" || path === api + "chart/ready") {
    const target = path.endsWith("/ready") ? state.ready : state;
    if (!target) return json(response, { error: "Standby changed" }, 409);
    const result = target.mode === "reference" ? chart : { revision: chart.revision, map_revision: null };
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
    if ((legacy && ["prepare", "clear_ready"].includes(command.action)) ||
        (!legacy && ["play", "clear_ready"].includes(command.action) && command.ready_id !== state.ready?.id)) {
      return json(response, { error: "Standby changed" }, 409);
    }
    if (command.action === "prepare") {
      await pauseStart;
      playingSong = songs.find(item => item.id === command.song_id);
    }
    if (legacy && command.action === "play") playingSong = songs.find(item => item.id === command.song_id);
    if (command.action === "play") {
      if (refuseStart) return json(response, { error: "Fixture playback failed" }, 409);
    }
    state.revision++;
    if (command.action === "prepare") {
      state.ready = { id: "ready", song_id: command.song_id, mode: command.mode, chart_revision: chart.revision,
        map_revision: command.mode === "reference" ? chart.map_revision : null };
    } else if (command.action === "clear_ready") {
      state.ready = null;
    } else if (command.action === "play") {
      const mode = legacy ? command.mode : state.ready.mode;
      Object.assign(state, { ready: null, run_id: "playing", mode, available: false, controllable: true,
        chart_revision: chart.revision, map_revision: mode === "reference" ? chart.map_revision : null,
        cursor: mode === "reference" ? { song_id: playingSong.id, seconds: 0, anchor, paused: false, pending: false } : undefined,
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
  const file = embeddedFile ? path.slice(embeddedPath.length) : path === "/showtime" ? "index.html" : path === "/practice-worker.js" ? "practice-worker.js"
    : /^\/static\/ui\/[\w./-]+$/.test(path) ? path.slice("/static/ui/".length) : null;
  const types = { html: "text/html", js: "application/javascript", css: "text/css", json: "application/json" };
  if (file) {
    try {
      const body = await readFile(new URL(file, embeddedFile ? embeddedBundle : bundle));
      return response.writeHead(200, { "Content-Type": types[file.split(".").at(-1)] || "application/octet-stream" }).end(body);
    } catch {}
  }
  response.writeHead(404).end();
});
const heartbeats = setInterval(publish, 45);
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
    window.stageBeatPackets = [];
    // Match the message sent by Android when the embedded screen calls ready().
    window.XRPersonalMix = { ready() {
      const message = JSON.stringify({ type: "xr-personal-mix-binding",
        binding: { token: "fixture", studio_id: "fixture" } });
      window.postMessage(message, location.origin);
    }, exit() { window.exitCalls = (window.exitCalls ?? 0) + 1; },
    connection(status) { window.reportedConnection = status; },
    beatClockMs() { return window.enableNativeBeat ? performance.now() + 800000 : 0; },
    updateBeatCue(json) { window.stageBeatPackets.push({ at: performance.now() + 800000, cue: JSON.parse(json) }); } };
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
  const band = button("Live band"), reference = button("Backing Track"), lyrics = button("Lyrics");
  const exit = button("Exit Showtime");
  const connected = page.getByRole("status", { name: "Studio connected", exact: true });
  assert.equal(await reference.isDisabled(), true);
  assert.equal(await band.isDisabled(), true);
  await page.getByRole("radio", { name: "Fixture reference · Fixture band" }).locator("..").click();
  await lyrics.click();
  const manual = page.getByRole("region", { name: "Song lyrics" });
  await manual.getByRole("heading", { name: "Intro" }).waitFor();
  assert.equal(await manual.getByText("Instrumental", { exact: true }).count(), 1);
  assert.equal(await button("Play").count(), 0);
  assert.deepEqual(requests, []);
  await button("Back to songs").click();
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
  await page.getByText("Press play to start", { exact: true }).waitFor();
  assert.equal(state.run_id, null);
  assert.deepEqual(requests.map(command => command.action), ["prepare"]);
  state.controller = false;
  publish();
  await page.getByText("Waiting for controller", { exact: true }).waitFor();
  assert.equal(await button("Play").count(), 0);
  assert.equal(await button("Clear").count(), 0);
  state.controller = true;
  publish();
  await button("Play").click();
  await button("Pause").click();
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
  await page.getByText("Press play to start", { exact: true }).waitFor();
  await button("Clear").click();
  await picker.waitFor();
  assert.equal(state.run_id, null);
  await band.click();
  await button("Play").click();
  await button("Stop").click();
  await picker.waitFor();
  assert.deepEqual(requests.map(command => command.action), [
    "prepare", "play", "pause", "resume", "stop", "prepare", "clear_ready", "prepare", "play", "stop",
  ]);
  assert.deepEqual(requests.map(command => command.revision), [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
  assert.equal(requests[0].song_id, song.id);
  assert.equal(requests[0].mode, "reference");
  assert.equal(requests[1].ready_id, "ready");
  assert.equal(requests[1].accept_unverified, true);
  assert.equal(requests[7].song_id, song.id);
  assert.equal(requests[7].mode, "band");
  assert.equal(requests[8].accept_unverified, false);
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
    const [band, reference, lyrics] = picker.querySelectorAll(".showtime-picker-buttons button");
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
      paired: bandRect.y === referenceRect.y && bandRect.right < referenceRect.left &&
        referenceRect.right < lyrics.getBoundingClientRect().left,
      anchored: innerHeight - referenceRect.bottom <= 16 && referenceRect.height >= 44 && bandRect.height >= 44,
    };
  });
  assert.ok(Object.values(phoneLayout).every(Boolean), JSON.stringify({
    ...phoneLayout,
    geometry: await phonePicker.locator(".showtime-picker-song").first().evaluate(row =>
      Object.fromEntries(["svg", "strong", "small"].map(selector => [selector, row.querySelector(selector).getBoundingClientRect()]))),
  }));

  async function checkPhoneHeader(expectedTitle) {
    if (expectedTitle !== "Showtime") await page.getByRole("dialog", { name: "Showtime" }).waitFor();
    const title = page.getByRole("heading", { name: expectedTitle, exact: true });
    await title.waitFor();
    const [titleBox, signalBox, exitBox] = await Promise.all([title.boundingBox(), connected.boundingBox(), exit.boundingBox()]);
    assert.ok(titleBox.x < signalBox.x && titleBox.x + titleBox.width <= signalBox.x &&
      signalBox.x < exitBox.x && Math.abs(signalBox.y - exitBox.y) < 1);
    assert.ok(exitBox.x + exitBox.width <= 360 - 12 && exitBox.width >= 44 && exitBox.height >= 44,
      JSON.stringify({ titleBox, signalBox, exitBox }));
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
  await button("Play").click();
  await checkPhoneHeader(longSong.title);
  await exit.click();
  assert.equal(await page.evaluate(() => window.exitCalls), 2);
  assert.equal(state.run_id, "playing");
  await button("Stop").click();
  await phonePicker.waitFor();
  assert.equal(await longRow.isChecked(), true);

  await reference.click();
  refuseStart = true;
  await button("Play").click();
  await page.getByText("Fixture playback failed").waitFor();
  refuseStart = false;
  await button("Play").click();
  await checkPhoneHeader(longSong.title);
  await button("Stop").click();
  await phonePicker.waitFor();
  const phoneCommands = requests.slice(10);
  assert.deepEqual(phoneCommands.filter(command => command.action === "prepare").map(command => [command.song_id, command.mode]), [
    [longSong.id, "band"], [longSong.id, "reference"],
  ]);
  assert.deepEqual(phoneCommands.filter(command => command.action === "play").map(command => [command.ready_id, command.accept_unverified]), [
    ["ready", false], ["ready", true], ["ready", true],
  ]);

  await page.goto(origin + "/showtime?view=practice&layout=phone");
  await page.getByRole("heading", { name: "Practice downloads" }).waitFor();
  await button("Download").first().waitFor();
  assert.equal(await page.locator(".showtime-phone").count(), 0);
  assert.equal(await band.count(), 0);

  const chooseReading = async () => {
    const picker = page.getByRole("region", { name: "Song picker" });
    await picker.getByRole("searchbox").fill("Reading window fixture");
    await picker.getByRole("radio", { name: /Reading window fixture/ }).locator("..").click();
  };
  const setBandClock = (position, planned = []) => {
    stageTiming = () => {
      const now = performance.now();
      return { sampled_ms: now, clock: { type: "song-clock", run_id: state.run_id,
        sequence: ++sequence, sampled_ms: now, sample_rate: 48000, position, planned } };
    };
    publish();
  };
  const verse = { phase: "song", song_bar: 1, section_bar: 1, section_id: "verse", section_name: "Verse",
    section_bars: 2, beat: 1, beats: 4, bpm: 120, total_bars: 14, upcoming: "Instrumental break 1",
    meter: "4/4", offset: 0, audible_frame: 0, bar_frame: 0, beat_frames: 24000 };
  const chorus = { ...verse, song_bar: 13, section_id: "chorus", section_name: "Chorus", beats: 3,
    meter: "3/4", audible_frame: 24 * 48000, bar_frame: 24 * 48000 };
  const instrumental = { ...verse, song_bar: 3, section_id: "break-0", section_name: "Instrumental break 1",
    section_bars: 1, audible_frame: 4 * 48000, bar_frame: 4 * 48000 };
  const assertInside = async (region, row) => {
    await row.waitFor();
    const [outer, inner] = await Promise.all([region.boundingBox(), row.boundingBox()]);
    assert.ok(inner.y >= outer.y - 1 && inner.y + inner.height <= outer.y + outer.height + 1,
      "The entire wrapped lyric is within the reading window");
  };
  clockEnabled = true;
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 390, height: 660 });
  await page.goto(origin + "/showtime?layout=phone");
  await chooseReading();
  await lyrics.click();
  await manual.getByRole("heading", { name: "Chorus" }).waitFor();
  assert.equal(await manual.getByText("Instrumental", { exact: true }).count(), 10);
  await manual.getByText("Bar 3 · Beat 3", { exact: true }).waitFor();
  assert.equal(await manual.locator('.showtime-chord-chip[aria-current="true"]').count(), 0);
  await manual.evaluate(node => { node.scrollTop = node.scrollHeight; });
  assert.ok(await manual.evaluate(node => node.scrollTop > 0), "The whole arrangement is manually scrollable");
  await button("Back to songs").click();
  await band.click();
  await page.getByRole("region", { name: "Showtime standby" }).getByRole("heading", { name: "Verse" }).waitFor();
  setBandClock({ ...verse, phase: "count-in", count_in_bar: 1, count_in_bars: 1 });
  await button("Play").click();
  const four = page.getByRole("group", { name: "Beat cue · 4/4", exact: true });
  await four.locator('[aria-current="true"]').waitFor();
  assert.equal(await four.locator('[aria-current="true"]').textContent(), "1");
  const amber = await four.locator('[data-downbeat="true"]').evaluate(node =>
    getComputedStyle(node).backgroundColor.match(/\d+/g).map(Number));
  assert.ok(amber[0] > amber[2], "The first beat uses the warm downbeat color");
  setBandClock({ ...verse, audible_frame: 12000 });
  const liveLyrics = page.getByRole("region", { name: "Live lyrics" });
  const active = liveLyrics.locator('.showtime-lyric-row[aria-current="true"]');
  const upcoming = liveLyrics.locator('.showtime-lyric-row[data-upcoming="true"]');
  const sounding = liveLyrics.locator('.showtime-chord-chip[aria-current="true"]');
  await assertInside(liveLyrics, active);
  await assertInside(liveLyrics, upcoming);
  await assertInside(liveLyrics, sounding.getByText("Am", { exact: true }));
  assert.match(await upcoming.textContent(), /full next line/);
  setBandClock({ ...verse, beat: 2, audible_frame: 30000 });
  await assertInside(liveLyrics, sounding.getByText("F", { exact: true }));
  setBandClock({ ...verse, beat: 3, audible_frame: 48000 });
  await active.waitFor({ state: "hidden" });
  await assertInside(liveLyrics, upcoming);
  setBandClock(instrumental);
  await assertInside(liveLyrics, sounding.getByText("Em7", { exact: true }));
  await assertInside(liveLyrics, liveLyrics.getByText("Bar 3 · Beat 3", { exact: true }));
  await assertInside(liveLyrics, upcoming);
  assert.match(await upcoming.textContent(), /full next line/);
  setBandClock({ ...instrumental, beat: 3, audible_frame: instrumental.audible_frame + 48000 });
  await assertInside(liveLyrics, sounding.getByText("Cadd9", { exact: true }));
  await assertInside(liveLyrics, upcoming);
  setBandClock(chorus);
  const three = page.getByRole("group", { name: "Beat cue · 3/4", exact: true });
  await three.locator('[aria-current="true"]').waitFor();
  await assertInside(liveLyrics, active);
  await assertInside(liveLyrics, upcoming);
  assert.match(await active.textContent(), /first line with confirmed chorus timing/);
  assert.match(await upcoming.textContent(), /One more line/);
  setBandClock({ ...chorus, beat: 2, audible_frame: chorus.audible_frame + 39000 });
  const activeRow = active.locator("..");
  await active.getByText("One more line after the first phrase.", { exact: true }).last().waitFor();
  await assertInside(liveLyrics, activeRow.locator('[aria-current="true"].showtime-chord-chip').getByText("G", { exact: true }));
  setBandClock({ ...chorus, beat: 3, audible_frame: chorus.audible_frame + 51000 });
  await assertInside(liveLyrics, activeRow.locator('[aria-current="true"].showtime-chord-chip').getByText("D/F♯", { exact: true }));
  await button("Stop").click();
  stageTiming = undefined;

  const syncedPicker = page.getByRole("region", { name: "Song picker" });
  await syncedPicker.getByRole("searchbox").fill("fixture reference");
  await syncedPicker.getByRole("radio", { name: /Fixture reference/ }).locator("..").click();
  await reference.click();
  let referenceStart, pausedAt;
  stageTiming = () => {
    const now = performance.now();
    const elapsed = (now - (referenceStart ??= now)) / 1000 - .6;
    const seconds = state.cursor.paused ? pausedAt ??= elapsed : elapsed;
    const last = [...chart.reference.anchors].reverse().find(item => item.seconds <= seconds);
    return { sampled_ms: now, cursor: { ...state.cursor, seconds, anchor: last ?? null, epoch: 0 } };
  };
  await button("Play").click();
  await four.waitFor();
  assert.equal(await four.locator('[aria-current="true"]').count(), 0, "Mapped lead-in has no early highlighted beat");
  await four.locator('[aria-current="true"]').waitFor();
  assert.equal(await four.locator('[aria-current="true"]').textContent(), "1");
  await button("Pause").click();
  const held = page.getByRole("group", { name: /Beat cue · 4\/4 · Timing unavailable/ });
  await held.waitFor();
  assert.equal(await held.locator('[aria-current="true"]').textContent(), "1");
  await button("Stop").click();
  stageTiming = undefined;

  if (embeddedBundle) {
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

    await page.evaluate(() => { window.enableNativeBeat = true; });
    await chooseReading();
    await lyrics.click();
    await manual.getByRole("heading", { name: "Chorus" }).waitFor();
    assert.equal(await page.evaluate(() => window.stageBeatPackets.at(-1).cue), null);
    await button("Back to songs").click();
    await band.click();
    await page.getByText("Press play to start").waitFor();
    assert.equal(await page.evaluate(() => window.stageBeatPackets.at(-1).cue), null);
    let nativeStart;
    stageTiming = () => {
      const now = performance.now(), elapsed = now - (nativeStart ??= now);
      const next = { ...chorus, audible_frame: 96000, bar_frame: 96000 };
      const position = elapsed < 500 ? { ...verse, phase: "count-in", beat: 4, count_in_bar: 1,
        count_in_bars: 1, audible_frame: 72000 + Math.floor(elapsed * 48) } : next;
      return { sampled_ms: now, clock: { type: "song-clock", run_id: state.run_id, sequence: ++sequence,
        sampled_ms: now, sample_rate: 48000, position, planned: elapsed < 500 ? [next] : [] } };
    };
    await button("Play").click();
    await page.waitForFunction(() => window.stageBeatPackets.some(({ cue }) => cue?.synchronized &&
      cue.anchors.some(anchor => anchor.id === "band:96000")));
    const native = await page.evaluate(() => window.stageBeatPackets.find(({ cue }) => cue?.synchronized &&
      cue.anchors.some(anchor => anchor.id === "band:96000")));
    assert.equal(native.cue.beat, 4);
    assert.equal(native.cue.meter, "4/4");
    const nativeAnchor = native.cue.anchors.find(anchor => anchor.id === "band:96000");
    assert.deepEqual([nativeAnchor.beat, nativeAnchor.beats, nativeAnchor.meter], [1, 3, "3/4"]);
    assert.ok(nativeAnchor.at_ms > native.at && nativeAnchor.at_ms - native.at < 650);
    assert.ok(native.cue.valid_until_ms > native.at && native.cue.valid_until_ms - native.at < 260);
    state.revision++;
    publish();
    await page.waitForFunction(() => window.stageBeatPackets.at(-1)?.cue?.meter === "3/4");
    assert.equal(await page.evaluate(() => window.stageBeatPackets.at(-1).cue.epoch), native.cue.epoch);
    stageTiming = () => ({ sampled_ms: performance.now() - 400, clock: null });
    await page.waitForFunction(() => window.stageBeatPackets.at(-1)?.cue?.synchronized === false);
    assert.deepEqual(await page.evaluate(() => {
      const { beat, anchors } = window.stageBeatPackets.at(-1).cue;
      return { beat, anchors };
    }), { beat: 1, anchors: [] });
    await page.evaluate(() => { window.enableNativeBeat = false; });
    await page.getByRole("group", { name: /Beat cue · 3\/4/ }).waitFor();
    await button("Stop").click();
    await embeddedPicker.waitFor();
    assert.equal(await page.evaluate(() => window.stageBeatPackets.at(-1).cue), null);
    stageTiming = undefined;
  }
  legacy = true;
  await page.goto(origin + "/showtime?layout=phone");
  await chooseReading();
  const legacyCount = requests.length;
  await lyrics.click();
  await manual.getByText("Bar 3 · Beat 3", { exact: true }).waitFor();
  await button("Back to songs").click();
  await band.click();
  await page.getByText("Press play to start", { exact: true }).waitFor();
  assert.equal(requests.length, legacyCount, "Older Studio opens Lyrics and standby without starting playback");
  await button("Clear").click();
  assert.equal(requests.length, legacyCount, "Clearing standby on older Studio is local");
  await band.click();
  await page.getByText("Press play to start", { exact: true }).waitFor();
  setBandClock(instrumental);
  await button("Play").click();
  await assertInside(liveLyrics, sounding.getByText("Em7", { exact: true }));
  assert.deepEqual(requests.slice(legacyCount).map(({ action, mode, song_id }) => [action, mode, song_id]),
    [["play", "band", "reading"]]);
  await button("Stop").click();
  legacy = false;
  const browserShowtime = await browser.newPage();
  await browserShowtime.goto(origin + "/showtime");
  await browserShowtime.getByRole("button", { name: "Exit Showtime" }).click();
  await browserShowtime.waitForURL(origin + "/");
  assert.deepEqual(errors, []);
  console.log("Showtime search, sorting, persistent selection, responsive footer, connection icon, role gating, shared standby, explicit Play, Clear, read-only lyrics, downloads, and the compact phone picker and playback header passed.");
} finally {
  clearInterval(heartbeats);
  await browser?.close();
  server.close();
  server.closeAllConnections();
}
