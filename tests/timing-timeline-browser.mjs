import assert from "node:assert/strict";
import { mkdirSync, writeFileSync } from "node:fs";
import { createServer } from "../frontend/node_modules/vite/dist/node/index.js";
const { chromium } = await import(
  process.env.PLAYWRIGHT_MODULE || "playwright"
);
const output = new URL("../artifacts/xrsm-17/", import.meta.url);
mkdirSync(output, { recursive: true });
const vite = await createServer({
  configFile: false,
  root: new URL("../frontend/", import.meta.url).pathname.replace(
    /^\/(\w:)/,
    "$1",
  ),
  server: {
    host: "127.0.0.1",
    port: 5200,
    strictPort: true,
    proxy: { "/api": "http://127.0.0.1:5201" },
  },
});
await vite.listen();
const browser = await chromium.launch({
  headless: true,
  ...(process.env.CHROME_PATH
    ? { executablePath: process.env.CHROME_PATH }
    : {}),
});
const errors = [];
try {
  const context = await browser.newContext({
      viewport: { width: 1200, height: 1000 },
    }),
    page = await context.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("dialog", (dialog) => dialog.accept());
  const api = async (payload) => {
    const response = await context.request.post(
      "http://127.0.0.1:5200/api/songs",
      { data: payload },
    );
    assert.ok(response.ok(), await response.text());
    return response.json();
  };
  const before = await api({ action: "read" });
  await page.goto("http://127.0.0.1:5200/timeline-check.html");
  const work = page.getByRole("region", { name: "Waveform listening review" });
  await work.locator(".tw-wave").waitFor();
  assert.equal(
    await page.getByRole("button", { name: "Accept", exact: true }).count(),
    0,
  );
  assert.equal(
    await page.getByRole("button", { name: "Defer", exact: true }).count(),
    0,
  );
  assert.equal(
    await page.getByRole("button", { name: "Listen", exact: true }).count(),
    0,
  );
  const select = work.getByLabel("Selected marker");
  await select.selectOption("chord-1");
  await work.getByLabel("Chord symbol").fill("D7");
  await work.getByRole("button", { name: "Undo edit", exact: true }).click();
  assert.equal(await work.getByLabel("Chord symbol").inputValue(), "Dm");
  await work.getByRole("button", { name: "Redo edit", exact: true }).click();
  const svg = work.locator(".tw-wave"),
    box = await svg.boundingBox();
  // The fixture excerpt starts at 1 second and ends at 8.5 seconds.
  const t = (x) => box.x + ((x - 1) / 7.5) * box.width;
  await page.mouse.move(t(5), box.y + 160);
  await page.mouse.down();
  await page.mouse.move(t(5.5), box.y + 160, { steps: 10 });
  await page.mouse.up();
  assert.match(await select.locator("option:checked").textContent(), /beat 4/);
  await work.getByRole("button", { name: "Undo edit", exact: true }).click();
  await work.getByLabel("Snap to").selectOption("half");
  await select.selectOption("lyric-1");
  await work.getByRole("button", { name: "Later", exact: true }).click();
  assert.match(
    await select.locator("option:checked").textContent(),
    /beat 3.5/,
  );
  await select.selectOption("lyric-2");
  await work.getByRole("button", { name: "Place at playhead" }).click(); // Too early is rejected on apply, then repaired below.
  await work.getByRole("button", { name: "Unplace lyric" }).click();
  await svg.click({ position: { x: ((5.5 - 1) / 7.5) * box.width, y: 85 } });
  await work.getByRole("button", { name: "Add chord at playhead" }).click();
  await work.getByLabel("Chord symbol").fill("E7");
  await work.getByRole("button", { name: "Remove chord", exact: true }).click();
  await work.getByRole("button", { name: "Undo edit", exact: true }).click();
  await work.getByRole("button", { name: "Redo edit", exact: true }).click();
  await work.getByRole("button", { name: "Loop this bar" }).click();
  await work.getByRole("button", { name: "Play", exact: true }).click();
  await page.waitForTimeout(2600);
  const playback = await work.locator("audio").evaluate((a) => ({
    paused: a.paused,
    time: a.currentTime,
    duration: a.duration,
  }));
  assert.equal(playback.paused, false);
  assert.ok(playback.time >= 3 && playback.time < 5, JSON.stringify(playback));
  await work.getByRole("button", { name: "Pause", exact: true }).click();
  // Reopening retains edits but requires explicit acceptance again.
  await page.reload();
  await work.locator(".tw-wave").waitFor();
  await select.selectOption("chord-1");
  assert.equal(await work.getByLabel("Chord symbol").inputValue(), "D7");
  await page.screenshot({
    path: new URL("desktop.png", output).pathname.replace(/^\/(\w:)/, "$1"),
    fullPage: true,
  });
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      `overflow at ${width}`,
    );
  }
  await page.screenshot({
    path: new URL("phone.png", output).pathname.replace(/^\/(\w:)/, "$1"),
    fullPage: true,
  });
  await page.setViewportSize({ width: 1200, height: 1000 });
  await work.getByLabel(/Accept chord lane/).check();
  await work.getByLabel(/Accept lyric timing/).check();
  await work.getByRole("button", { name: "Apply accepted lanes" }).click();
  await page.waitForFunction(
    () =>
      !document.querySelector(".tw-wave") ||
      !document.querySelector(".tw-accept button")?.disabled,
  );
  let after = await api({ action: "read" });
  const verse = after.songs[0].arrangement.sections[1];
  assert.equal(verse.chords[1].chord, "D7");
  assert.equal(verse.lyrics[1].start_seconds, 5.25);
  assert.equal(verse.lyrics[2].start_seconds, null);
  assert.deepEqual(
    after.songs[0].arrangement.sections[0],
    before.songs[0].arrangement.sections[0],
  );
  await page.getByRole("button", { name: "Undo saved review" }).click();
  await page.waitForTimeout(500);
  after = await api({ action: "read" });
  assert.deepEqual(after.songs, before.songs);
  await page.getByLabel("Timeline section").selectOption("intro");
  await work
    .getByText("Listening workbench · Intro", { exact: true })
    .waitFor();
  await work.locator(".tw-wave").waitFor();
  assert.equal(
    await work.getByLabel("Selected marker").locator("option").count(),
    1,
  );
  assert.deepEqual(errors, []);
  const report = {
    passed: true,
    checks: [
      "actual TimingRepair API and Document persistence",
      "uncertain chord correction",
      "pointer drag and beat snapping",
      "half-beat lyric nudge",
      "lyric unplace",
      "chord add/remove",
      "draft undo/redo",
      "audible fixture playback and loop",
      "reopen draft",
      "desktop and phone layout",
      "explicit lane apply",
      "saved-song undo",
      "automatic visual editor without old proposal controls",
      "clean section opens without a research job",
    ],
    playback,
  };
  writeFileSync(
    new URL("browser-report.json", output),
    JSON.stringify(report, null, 2),
  );
  console.log(JSON.stringify(report));
} finally {
  await browser.close();
  await vite.close();
}
