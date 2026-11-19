
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const production = new URL("../studio/static/ui/", import.meta.url);
const manifest = JSON.parse(await readFile(new URL("showtime-build.json", production), "utf8"));
const mime = { css: "text/css", js: "text/javascript", html: "text/html", json: "application/json", woff2: "font/woff2" };
const staticFiles = new Map([
  ["/showtime", "index.html"],
  ["/practice-worker.js", "practice-worker.js"],
  ["/static/ui/showtime-build.json", "showtime-build.json"],
]);
for (const entry of Object.values(manifest)) {
  for (const file of [entry.file, ...(entry.css ?? []), ...(entry.assets ?? [])]) {
    staticFiles.set("/static/ui/" + file, file);
  }
}

const song = (id, title, artist) => ({
  id, title, artist, bpm: 120, meter: "4/4", pulse: "written",
  arrangement: { sections: [{ id: "verse", name: "Verse", bars: 4, lyrics: [], chords: [] }], cues: [] },
});
const catalog = [
  song("last", "Zebra Sky", "Amber Band"),
  song("first", "Acoustic Signal", "Zinc Group"),
  song("middle", "Morning Lines", "Orchid Club"),
];
const sample = Buffer.alloc(1_200_000);
const hash = createHash("sha256").update(sample).digest("hex");
let catalogReachable = true;
let assetRequests = 0;
const server = createServer(async (request, response) => {
  const path = new URL(request.url, "http://localhost").pathname;
  const json = (body, status = 200) => {
    response.writeHead(status, { "Content-Type": "application/json" }).end(JSON.stringify(body));
  };
  if (staticFiles.has(path)) {
    const file = staticFiles.get(path);
    const data = await readFile(new URL(file, production));
    response.writeHead(200, { "Content-Type": mime[file.split(".").at(-1)] }).end(data);
  } else if (path === "/api/showtime/v1/catalog") {
    if (catalogReachable) json({ songs: catalog });
    else json({ error: "Studio unavailable" }, 503);
  } else if (path.startsWith("/api/showtime/v1/pack/")) {
    const item = catalog.find(({ id }) => id === path.split("/").at(-1));
    assert.ok(item);
    json({ version: 1, revision: "fixture", song: item, voice: {}, warnings: [], reference: null,
      assets: { [hash]: { sha256: hash, bytes: sample.length, type: "application/octet-stream" } } });
  } else if (path.startsWith("/api/showtime/v1/asset/") && path.endsWith("/" + hash)) {
    assetRequests++;
    response.writeHead(200, { "Content-Type": "application/octet-stream" }).end(sample);
  } else {
    json({ error: "Fixture route unavailable" }, 503);
  }
});
await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
let browser;
try {
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH });
  const context = await browser.newContext({ viewport: { width: 1024, height: 768 } });
  await context.addInitScript(() => localStorage.setItem("xr-showtime-pairing",
    JSON.stringify({ token: "fixture", studio_id: "fixture" })));
  const page = await context.newPage();
  page.setDefaultTimeout(8000);
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  const button = name => page.getByRole("button", { name, exact: true });
  const search = page.getByRole("searchbox", { name: "Find a practice song or artist" });
  const sort = page.getByRole("combobox", { name: "Sort by" });
  const rows = page.getByRole("radio");
  const names = () => rows.evaluateAll(items => items.map(item => item.getAttribute("aria-label")));
  const row = title => page.locator(".practice-song").filter({ has: page.getByText(title, { exact: true }) });
  const selectSong = title => row(title).click();
  const openPicker = () => button("Practice packs").click();
  const openApp = () => page.goto("http://127.0.0.1:" + server.address().port + "/showtime");

  await openApp();
  await openPicker();
  await rows.first().waitFor();
  assert.deepEqual(await names(), ["Acoustic Signal · Zinc Group", "Morning Lines · Orchid Club", "Zebra Sky · Amber Band"]);
  assert.ok(await button("Practise").isDisabled());
  await button("Downloaded").click();
  assert.ok(await page.getByText("No songs downloaded on this device.").isVisible());
  await button("All songs").click();
  await sort.selectOption("artist");
  assert.equal((await names()).at(0), "Zebra Sky · Amber Band");
  await rows.first().focus();
  await page.keyboard.press("ArrowDown");
  assert.ok(await page.getByRole("radio", { name: "Morning Lines · Orchid Club" }).isChecked());

  await search.fill("bAnD zebra");
  assert.deepEqual(await names(), ["Zebra Sky · Amber Band"]);
  await search.fill("a missing song");
  assert.ok(await page.getByText("No songs match your search.").isVisible());
  await search.fill("");

  for (const title of ["Acoustic Signal", "Zebra Sky"]) {
    await selectSong(title);
    await button("Download").click();
    await row(title).getByText("Live band cues").waitFor();
    assert.ok(await row(title).getByText("1.2 MB").isVisible());
    assert.ok(await button("Practise").isEnabled());
  }
  assert.equal(assetRequests, 2);
  await button("Downloaded").click();
  await sort.selectOption("recent");
  assert.deepEqual(await names(), ["Zebra Sky · Amber Band", "Acoustic Signal · Zinc Group"]);
  await search.fill("zebra");
  await button("Practise").click();
  const stage = page.getByRole("dialog", { name: "Showtime", exact: true });
  await stage.waitFor();
  await page.keyboard.press("Escape");
  await search.waitFor();
  assert.equal(await search.inputValue(), "zebra");
  assert.equal(await sort.inputValue(), "recent");
  assert.equal(await button("Downloaded").getAttribute("aria-pressed"), "true");
  await page.waitForFunction(() => document.activeElement?.textContent.includes("Practise"));
  assert.ok(await rows.first().isChecked());
  await search.fill("");

  for (const [width, height] of [[320, 640], [390, 844], [844, 390], [1024, 768], [1440, 900]]) {
    await page.setViewportSize({ width, height });
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `Width ${width}`);
    const actions = [button("Practise"), button("Remove download"), button("Downloaded")];
    for (const action of actions) assert.ok((await action.boundingBox()).height >= 44);
    if (width === 320) {
      assert.equal((await button("Practise").boundingBox()).y, (await button("Remove download").boundingBox()).y);
      const [filter, sortBox] = await Promise.all([button("Downloaded").boundingBox(), sort.boundingBox()]);
      assert.ok(sortBox.x >= filter.x + filter.width && Math.abs(sortBox.y - filter.y) < 6);
    }
  }
  await page.getByRole("combobox", { name: "Appearance" }).selectOption("daylight");
  assert.equal(await page.locator("html").getAttribute("data-appearance"), "daylight");
  await page.waitForFunction(() => Boolean(navigator.serviceWorker.controller));

  // The paired shell and cached songs must load even with no catalogue or assets server.
  await context.setOffline(true);
  await page.reload({ waitUntil: "domcontentloaded" });
  await openPicker();
  await row("Acoustic Signal").waitFor();
  assert.deepEqual(await names(), ["Acoustic Signal · Zinc Group", "Zebra Sky · Amber Band"]);
  await selectSong("Acoustic Signal");
  await button("Practise").click();
  await stage.waitFor();
  await button("Play").click();
  await button("Pause").waitFor();
  await page.keyboard.press("Escape");
  await button("Remove download").click();
  await row("Acoustic Signal").waitFor({ state: "detached" });

  await context.setOffline(false);
  catalogReachable = false;
  await page.reload({ waitUntil: "domcontentloaded" });
  await openPicker();
  await row("Zebra Sky").waitFor();
  assert.deepEqual(await names(), ["Zebra Sky · Amber Band"]);
  assert.equal(assetRequests, 2);
  assert.deepEqual(errors, []);
  console.log("Practice picker search, sorting, keyboard selection, downloads, offline playback, removal and responsive layouts passed.");
} finally {
  await browser?.close();
  server.closeAllConnections();
  await new Promise(resolve => server.close(resolve));
}
