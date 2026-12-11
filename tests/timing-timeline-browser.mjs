import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createServer } from "../frontend/node_modules/vite/dist/node/index.js";
const { chromium } = await import(
  process.env.PLAYWRIGHT_MODULE || "playwright"
);
const output = new URL("../artifacts/xrsm-17/", import.meta.url);
mkdirSync(output, { recursive: true });
const cacheDir = mkdtempSync(join(tmpdir(), "xrsm-timeline-vite-"));
const vite = await createServer({
  configFile: false,
  cacheDir,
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
async function centerOf(card) {
  await card.scrollIntoViewIfNeeded();
  const { x, y, width, height } = await card.boundingBox();
  return { x: x + width / 2, y: y + height / 2 };
}
function wavePoint(wave, fraction, y) {
  return wave.evaluate((svg, { fraction, y }) => {
    const point = new DOMPoint(fraction * svg.viewBox.baseVal.width, y).matrixTransform(svg.getScreenCTM());
    return { x: point.x, y: point.y };
  }, { fraction, y });
}
function zoomLevel(page) {
  return page.getByLabel("Zoom level", { exact: true }).textContent().then(text => Number(text.replace("×", "")));
}
async function setZoom(page, next) {
  let level = await zoomLevel(page);
  while (level !== next) {
    await page.getByRole("button", { name: level < next ? "Zoom in" : "Zoom out", exact: true }).click();
    level = await zoomLevel(page);
  }
}
async function seekWave(page, wave, start, time) {
  await wave.scrollIntoViewIfNeeded();
  const duration = await wave.evaluate(svg => svg.parentElement.querySelector("audio").duration);
  assert.ok(Number.isFinite(duration));
  const point = await wavePoint(wave, (time - start) / duration, 85);
  await page.mouse.click(point.x, point.y);
}
async function checkEditingControls(page, fixtureUrl) {
  await page.goto(fixtureUrl);
  const waveform = page.locator(".tw-wave");
  const zoomIn = page.getByRole("button", { name: "Zoom in", exact: true });
  const zoomOut = page.getByRole("button", { name: "Zoom out", exact: true });
  const controls = page.getByRole("region", { name: "Playback and navigation" });
  const clock = controls.locator(".tw-clock");
  const play = controls.getByRole("button", { name: "Play", exact: true });
  const pause = controls.getByRole("button", { name: "Pause", exact: true });
  const marker = page.getByLabel("Selected marker");
  const lyrics = page.getByRole("textbox", { name: "Lyric text" });
  const undo = page.getByRole("button", { name: "Undo edit" });
  const redo = page.getByRole("button", { name: "Redo edit" });
  const symbols = () => waveform.locator(".tw-chord-label text").allTextContents();
  await waveform.waitFor();
  assert.ok(await zoomOut.isDisabled());
  assert.equal(await page.getByText("Go to bar and beat", { exact: true }).count(), 0);
  await page.waitForFunction(() => Number.isFinite(document.querySelector(".timing-workbench audio")?.duration));
  await seekWave(page, waveform, 1, 4.25);
  const originalTime = await clock.textContent();
  await waveform.locator('.tw-chord[data-marker="chord-1"] .tw-chord-fill').click();
  assert.equal(await marker.inputValue(), "chord-1");
  assert.equal(await clock.textContent(), originalTime);
  const lyricLabel = await waveform.locator('.tw-lyric[data-marker="lyric-0"] text').boundingBox();
  await page.mouse.click(lyricLabel.x + lyricLabel.width * .8, lyricLabel.y + lyricLabel.height / 2);
  assert.equal(await marker.inputValue(), "lyric-0", "Clicking the lyric text selects its marker");
  assert.equal(await lyrics.inputValue(), "Repeat");
  assert.equal(await clock.textContent(), originalTime);
  for (const y of [215, 320]) {
    const emptyLane = await wavePoint(waveform, .98, y);
    await page.mouse.click(emptyLane.x, emptyLane.y);
    assert.equal(await marker.inputValue(), "lyric-0", "Clicking a gap in an editing lane keeps the selection");
    assert.equal(await clock.textContent(), originalTime);
  }
  await seekWave(page, waveform, 1, 4.5);
  assert.match(await clock.textContent(), /4\.50s in recording/);
  assert.equal(await marker.inputValue(), "");
  await setZoom(page, 128);
  assert.ok(await zoomIn.isDisabled());
  await setZoom(page, 8);
  await zoomIn.focus();
  await page.keyboard.press("Space");
  await pause.waitFor();
  const audio = page.locator(".timing-workbench audio");
  for (const [seconds, min, max] of [[.06, 0, .4], [3, .49, .51], [7.27, .7, 1]]) {
    await audio.evaluate((player, time) => { player.currentTime = time; }, seconds);
    await page.waitForFunction(({ min, max }) => {
      const line = document.querySelector(".tw-playhead");
      const fraction = line.x1.baseVal.value / line.ownerSVGElement.viewBox.baseVal.width;
      return fraction >= min && fraction <= max;
    }, { min, max });
  }
  await play.waitFor();
  await setZoom(page, 1);
  await seekWave(page, waveform, 1, 4.25);
  await play.click();
  await pause.waitFor();
  await page.keyboard.press("Insert");
  const chooser = page.getByRole("dialog", { name: "Insert at playhead" });
  await chooser.getByRole("button", { name: "Lyric", exact: true }).click();
  assert.ok(await audio.evaluate(player => player.paused));
  assert.ok(await lyrics.evaluate(field => field === document.activeElement && !field.readOnly));
  await lyrics.fill("New");
  await lyrics.press("End");
  await lyrics.press("Space");
  await lyrics.press("L");
  assert.equal(await lyrics.inputValue(), "New L");
  await page.getByRole("button", { name: "Accept lyric edit" }).click();
  const newId = await marker.inputValue();
  assert.match(newId, /^new-/);
  assert.ok(await page.getByRole("button", { name: "Add lyric at playhead" }).isDisabled());
  await page.keyboard.press("Delete");
  await page.getByRole("button", { name: /^2\. New L/ }).waitFor();
  await undo.click();
  assert.equal(await waveform.locator(`[data-marker="${newId}"]`).count(), 1);

  await marker.selectOption("lyric-0");
  const pencil = page.getByRole("button", { name: "Edit selected lyric" });
  await pencil.click();
  await lyrics.fill("Discard this");
  await page.getByRole("button", { name: "Cancel lyric edit" }).click();
  assert.equal(await lyrics.inputValue(), "Repeat");
  for (let action = 1; action <= 11; action++) {
    await pencil.click();
    await lyrics.fill(`Edited line ${action}`);
    await lyrics.press("Enter");
  }
  for (let action = 0; action < 10; action++) await undo.click();
  assert.equal(await lyrics.inputValue(), "Edited line 1");
  assert.ok(await undo.isDisabled());
  await redo.click();
  assert.equal(await lyrics.inputValue(), "Edited line 2");
  await pencil.click();
  await lyrics.fill("Manual lyric");
  await lyrics.press("Enter");
  assert.ok(await redo.isDisabled());

  const firstChord = waveform.locator('[data-marker="chord-0"]');
  const originalEnd = (await chordBounds(firstChord)).end;
  const nextStart = (await chordBounds(waveform.locator('[data-marker="chord-2"]'))).start;
  await waveform.locator('[data-marker="chord-1"] .tw-chord-label').click();
  await page.getByRole("button", { name: "Unplace chord", exact: true }).click();
  await waveform.locator('[data-marker="chord-1"]').waitFor({ state: "detached" });
  const extendedEnd = (await chordBounds(firstChord)).end;
  assert.ok(Math.abs(extendedEnd - nextStart) < 1e-6, `Extended end ${extendedEnd}, next onset ${nextStart}, original end ${originalEnd}`);
  await undo.click();
  assert.equal((await chordBounds(firstChord)).end, originalEnd);

  await waveform.locator('[data-marker="chord-0"] .tw-chord-label').click();
  await waveform.locator('[data-marker="chord-1"] .tw-chord-label').click({ modifiers: ["Shift"] });
  await page.keyboard.press("Delete");
  assert.deepEqual(await symbols(), ["A"]);
  await undo.click();
  assert.deepEqual(await symbols(), ["A", "Dm", "A"]);
  const priorSelection = await marker.inputValue();
  await page.getByRole("button", { name: "Review suggestions" }).click();
  const cancel = page.getByRole("button", { name: "Cancel preview" });
  await cancel.waitFor();
  assert.deepEqual(await symbols(), ["Dm"]);
  assert.ok(await page.getByRole("button", { name: "Accept and save both lanes" }).isDisabled());
  const previewTime = await clock.textContent();
  await waveform.locator(".tw-chord-fill").click();
  assert.equal(await clock.textContent(), previewTime);
  await seekWave(page, waveform, 1, 6.25);
  assert.match(await clock.textContent(), /6\.25s in recording/);
  await cancel.click();
  assert.deepEqual(await symbols(), ["A", "Dm", "A"]);
  assert.equal(await marker.inputValue(), priorSelection);
  await page.getByRole("button", { name: "Review suggestions" }).click();
  await page.getByRole("button", { name: "Apply preview" }).click();
  assert.deepEqual(await symbols(), ["Dm"]);
  await undo.click();
  assert.deepEqual(await symbols(), ["A", "Dm", "A"]);
  assert.ok(await marker.locator("option").filter({ hasText: /Manual lyric/ }).count());
}
async function dragCard(page, card, wave, fraction, y, beforeDrop) {
  await wave.scrollIntoViewIfNeeded();
  const from = await centerOf(card);
  const to = await wavePoint(wave, fraction, y);
  assert.ok(await wave.evaluate((svg, point) => svg.contains(document.elementFromPoint(point.x, point.y)), to),
    `The waveform drop point is covered at (${to.x}, ${to.y})`);
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(to.x, to.y, { steps: 10 });
  await beforeDrop?.();
  await page.mouse.up();
}
function chordBounds(marker) {
  return marker.locator(".tw-chord-fill").evaluate(rect => {
    const width = rect.ownerSVGElement.viewBox.baseVal.width;
    const start = rect.x.baseVal.value / width;
    return { start, end: start + rect.width.baseVal.value / width };
  });
}
try {
  const context = await browser.newContext({
      viewport: { width: 1200, height: 1000 },
    }),
    page = await context.newPage();
  const fixtureUrl = "http://127.0.0.1:5200/timeline-check.html";
  await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: new URL(fixtureUrl).origin });
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("dialog", (dialog) => dialog.accept());
  const opens = [];
  page.on("request", request => {
    if (!request.url().endsWith("/api/songs") || request.method() !== "POST") return;
    const payload = request.postDataJSON();
    if (["timing-repair-timeline-open", "timing-repair-timeline"].includes(payload.action))
      opens.push([payload.action, payload.section_id, payload.include_timeline]);
  });
  const api = async (payload) => {
    const response = await context.request.post(
      "http://127.0.0.1:5200/api/songs",
      { data: payload },
    );
    assert.ok(response.ok(), await response.text());
    return response.json();
  };
  const before = await api({ action: "read" });
  const editingPage = await browser.newPage({ viewport: { width: 1200, height: 1000 } });
  editingPage.on("pageerror", error => errors.push(error.message));
  await checkEditingControls(editingPage, fixtureUrl);
  await editingPage.close();
  assert.equal((await api({ action: "read" })).revision, before.revision);
  await page.goto(fixtureUrl);
  const work = page.getByRole("region", { name: "Waveform listening review" });
  const save = page.getByRole("group", { name: "Save timeline" });
  await work.locator(".tw-wave").waitFor();
  assert.deepEqual(opens, [["timing-repair-timeline-open", "verse", true]]);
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
  const chordSymbol = work.getByLabel("Chord symbol");
  const svg = work.locator(".tw-wave");
  const clock = work.locator(".tw-clock");

  const snap = work.getByLabel("Snap to");
  const tray = work.getByRole("region", { name: "Unplaced markers", exact: true });
  const chordCards = tray.getByRole("group", { name: "Chords", exact: true });
  const lyricCard = tray.getByRole("button", { name: /^3\. This full lyric line/ });
  const lyricTip = tray.locator(".tw-card-tooltip");
  const redoEdit = work.getByRole("button", { name: "Redo edit", exact: true });
  const play = work.getByRole("button", { name: "Play", exact: true });
  const pause = work.getByRole("button", { name: "Pause", exact: true });
  const editChord = work.getByRole("button", { name: "Edit selected chord", exact: true });
  const chooseInsert = page.getByRole("dialog", { name: "Insert at playhead" });
  async function goTo(bar, beat) {
    const currentSection = await page.getByLabel("Timeline section").inputValue();
    const start = currentSection === "verse" ? 1 : 0;
    const time = (currentSection === "verse" ? 4 : 0) + (bar - 1) * 2 + (beat - 1) / 2;
    const previousSelection = await select.inputValue();
    const previousZoom = await zoomLevel(page);
    await setZoom(page, 1);
    const stepToBeat = Number.isInteger(beat) && time > start;
    await seekWave(page, svg, start, stepToBeat ? time - .15 : time);
    if (stepToBeat) await svg.press("ArrowRight");
    if (previousSelection) await select.selectOption(previousSelection);
    await setZoom(page, previousZoom);
    await svg.focus();
  }
  const place = work.getByRole("button", { name: "Place start at playhead", exact: true });
  const end = work.getByRole("button", { name: "Place chord end at playhead", exact: true });
  const undoEdit = work.getByRole("button", { name: "Undo edit", exact: true });
  await select.selectOption("chord-1");
  assert.equal(await work.getByRole("button", { name: /^(Listen here|Play chord|Earlier|Later)$/ }).count(), 0);
  assert.ok(await place.isDisabled());
  assert.ok(await end.isDisabled());
  assert.ok(await undoEdit.isDisabled());
  assert.match(await select.locator("option:checked").textContent(), /Dm · Bar 1 · beat 3/);
  await select.selectOption("lyric-2");
  assert.ok(await end.isDisabled());
  await place.click();
  assert.match(await work.getByRole("alert").innerText(), /mapped beat/);
  assert.ok(await undoEdit.isDisabled());
  assert.equal(await snap.inputValue(), "free");
  await lyricCard.hover();
  assert.match(await lyricTip.innerText(), /still needs a place in the song\.$/);
  assert.ok(await lyricCard.locator("span").evaluate(label => label.scrollWidth > label.clientWidth));
  await page.mouse.move(1, 1);
  await lyricTip.waitFor({ state: "hidden" });

  await svg.focus();
  await page.keyboard.press("Tab");
  assert.ok(await lyricCard.evaluate(button => document.activeElement === button));
  assert.match(await lyricTip.innerText(), /still needs a place in the song\.$/);
  await page.keyboard.press("Enter");
  assert.equal(await lyricCard.getAttribute("aria-pressed"), "true");
  await page.keyboard.press("Tab");
  assert.ok(await play.evaluate(button => document.activeElement === button));
  await page.keyboard.press("Shift+Tab");
  await page.keyboard.press("Shift+Tab");
  assert.ok(await svg.evaluate(wave => document.activeElement === wave));
  await page.keyboard.press("ArrowRight");
  assert.match(await clock.innerText(), /1\.50s in recording/);
  await setZoom(page, 8);
  await svg.focus();
  for (let step = 0; step < 4; step++) await page.keyboard.press("ArrowRight");
  assert.match(await clock.innerText(), /3\.50s in recording/);
  await page.keyboard.press("ArrowLeft");
  assert.match(await clock.innerText(), /3\.00s in recording/);
  assert.ok(await svg.evaluate(wave => {
    const playhead = wave.querySelector(".tw-playhead").x1.baseVal.value;
    return playhead >= 0 && playhead <= wave.viewBox.baseVal.width;
  }));
  await page.keyboard.down("Space");
  await pause.waitFor();
  await page.keyboard.down("Space");
  assert.ok(await pause.isVisible());
  await page.keyboard.up("Space");
  await page.keyboard.press("Space");
  await play.waitFor();
  await setZoom(page, 1);
  await goTo(0, 4);
  assert.match(await clock.innerText(), /Pickup · beat 4[\s\S]*3\.50s in recording/);
  await goTo(1, 3.5);
  assert.match(await clock.innerText(), /Bar 1 · beat 3\.5[\s\S]*5\.25s in recording/);
  assert.ok(await svg.evaluate(wave => document.activeElement === wave));
  await goTo(1, 3);
  await page.keyboard.press("Insert");
  await chooseInsert.getByRole("button", { name: "Chord", exact: true }).click();
  assert.equal(await chordSymbol.inputValue(), "Dm");
  assert.ok(await chordSymbol.evaluate(input => document.activeElement === input));
  assert.ok(await undoEdit.isDisabled());
  await chordSymbol.press("Escape");
  await svg.click({ position: { x: 100, y: 85 } });
  assert.ok(await svg.evaluate(wave => document.activeElement === wave));

  const chordLabel = id => svg.locator(`.tw-chord[data-marker="${id}"] .tw-chord-label text`);
  const inline = work.getByRole("textbox", { name: "Edit chord on waveform" });
  await chordLabel("chord-1").dblclick();
  await inline.fill("E7");
  await inline.press("Enter");
  assert.equal(await chordLabel("chord-1").textContent(), "E7");
  assert.ok(await svg.evaluate(wave => document.activeElement === wave));
  await chordLabel("chord-1").dblclick();
  await inline.fill("F");
  await inline.press("Escape");
  assert.equal(await chordLabel("chord-1").textContent(), "E7");
  await work.getByRole("button", { name: "Undo edit", exact: true }).click();
  assert.equal(await chordLabel("chord-1").textContent(), "Dm");

  await chordLabel("chord-1").click({ button: "right" });
  await pause.waitFor();
  assert.match(await select.locator("option:checked").textContent(), /^Dm/);
  await play.waitFor({ timeout: 4000 });
  assert.match(await clock.innerText(), /6\.00s in recording/);
  await svg.locator('.tw-lyric[data-marker="lyric-0"] .tw-hit').click({ button: "right" });
  await pause.waitFor();
  assert.equal(await select.inputValue(), "lyric-0");
  await play.waitFor({ timeout: 5000 });
  assert.match(await clock.innerText(), /5\.00s in recording/);

  const labels = () => svg.locator(".tw-chord-label text").allTextContents();
  const ghosts = () => svg.locator(".tw-ghost .tw-marker-label text").allTextContents();

  // The Intro has a one-beat gap at the end of its first bar.
  const section = page.getByLabel("Timeline section");
  opens.length = 0;
  await section.selectOption("intro");
  await page.getByRole("heading", { name: /Timeline · .*section 1, Intro/ }).waitFor();
  await svg.waitFor();
  assert.deepEqual(opens, [["timing-repair-timeline-open", "intro", true]]);
  await chordLabel("chord-0").click();
  await chordLabel("chord-2").click({ modifiers: ["Shift"] });
  await page.keyboard.press("Control+c");
  await work.getByText(/^Copied 2 chords/).waitFor();
  const destination = await context.newPage();
  destination.on("pageerror", (e) => errors.push(e.message));
  await destination.goto(`${fixtureUrl}?song=2`);
  await destination.getByRole("heading", { name: /Clipboard destination/, level: 1 }).waitFor();
  const target = destination.getByRole("region", { name: "Waveform listening review" });
  const targetWave = target.locator(".tw-wave");
  await destination.getByLabel("Timeline section").selectOption("intro");
  await targetWave.waitFor();
  await targetWave.focus();
  const targetLabels = () => targetWave.locator(".tw-chord-label text").allTextContents();
  const targetApply = target.getByRole("button", { name: "Apply paste", exact: true });
  const gapRectangles = targetWave.locator(".tw-ghost rect");
  await destination.keyboard.press("Control+v");
  await targetApply.waitFor();
  assert.deepEqual(await targetLabels(), ["E", "C"]);
  assert.deepEqual(await targetWave.locator(".tw-ghost text").allTextContents(), ["G", "C"]);
  const geometry = () => gapRectangles.evaluateAll(rects => rects.map(rect => [rect.x.baseVal.value, rect.width.baseVal.value]));
  const gapLayout = await geometry();
  const [[firstStart, firstWidth], [secondStart, secondWidth]] = gapLayout;
  assert.ok(Math.abs(secondStart - firstStart - 4 * firstWidth / 3) < 0.01, JSON.stringify(gapLayout));
  assert.ok(Math.abs(secondWidth - 4 * firstWidth / 3) < 0.01, JSON.stringify(gapLayout));
  await target.getByRole("button", { name: "Cancel paste", exact: true }).click();

  const scratch = await context.newPage();
  await scratch.goto(`${fixtureUrl}?text=1`);
  const scratchText = scratch.getByRole("textbox", { name: "Clipboard text fixture" });
  await scratchText.press("Control+v");
  const clipboardText = (await scratchText.inputValue()).replaceAll("\r\n", "\n");
  assert.match(clipboardText, /^XR18 chord progression v1\nTime signature\t4\/4\nBeats per bar\t4\n/);
  assert.match(clipboardText, /"G"\t0\t3\n"C"\t4\t8$/);
  async function writeClipboard(value) {
    await scratch.bringToFront();
    await scratchText.fill(value);
    await scratchText.press("Control+a");
    await scratchText.press("Control+c");
    await destination.bringToFront();
    await targetWave.focus();
    await destination.keyboard.press("Control+v");
  }
  await writeClipboard(clipboardText.replaceAll("\n", "\r\n"));
  await targetApply.waitFor();
  assert.deepEqual(await geometry(), gapLayout);
  await writeClipboard("A Dm A");
  await target.getByText("The clipboard does not contain a timed XR18 chord progression.").waitFor();
  assert.equal(await targetApply.count(), 0);
  assert.deepEqual(await targetLabels(), ["E", "C"]);
  await writeClipboard(clipboardText.replace("4/4", "3/4").replace("per bar\t4", "per bar\t3"));
  await target.getByText("Choose a section with the same time signature and beat unit.").waitFor();
  assert.ok(await targetApply.isDisabled());
  assert.deepEqual(await targetLabels(), ["E", "C"]);
  await writeClipboard(clipboardText);
  await targetApply.click();
  assert.deepEqual(await targetLabels(), ["G", "C"]);
  await targetWave.focus();
  await destination.keyboard.press("Control+z");
  assert.deepEqual(await targetLabels(), ["E", "C"]);
  await target.getByRole("button", { name: "Play", exact: true }).focus();
  await destination.keyboard.press("Control+y");
  assert.deepEqual(await targetLabels(), ["G", "C"]);
  await destination.keyboard.press("Control+z");
  await destination.keyboard.press("Control+Shift+z");
  assert.deepEqual(await targetLabels(), ["G", "C"]);
  assert.equal((await api({ action: "read" })).revision, before.revision);

  // Inline text editing keeps native clipboard and text history, even with draft
  // edits available to undo.
  await scratch.bringToFront();
  await scratchText.fill("F#");
  await scratchText.press("Control+a");
  await scratchText.press("Control+c");
  await destination.bringToFront();
  await targetWave.locator(".tw-chord-label text").first().dblclick();
  const field = target.getByRole("textbox", { name: "Edit chord on waveform" });
  await field.press("Control+a");
  await field.press("Control+v");
  assert.equal(await field.inputValue(), "F#");
  await field.press("Control+z");
  assert.equal(await field.inputValue(), "G");
  await field.press("Control+y");
  assert.equal(await field.inputValue(), "F#");
  await field.press("Escape");
  assert.deepEqual(await targetLabels(), ["G", "C"]);

  const copyButton = target.getByRole("button", { name: "Copy chord", exact: true });
  await copyButton.click();
  await target.getByText("Copied 1 chord to the clipboard.").waitFor();
  await scratch.bringToFront();
  await scratchText.fill("");
  await scratchText.press("Control+v");
  assert.match(await scratchText.inputValue(), /XR18 chord progression v1[\s\S]+"G"\t0\t3$/);

  await destination.bringToFront();
  await target.getByRole("button", { name: "Play", exact: true }).focus();
  await target.getByRole("heading", { name: "Playback and navigation" }).evaluate(heading => {
    const range = document.createRange();
    range.selectNodeContents(heading);
    const selected = window.getSelection();
    selected.removeAllRanges();
    selected.addRange(range);
  });
  assert.equal(await destination.evaluate(() => window.getSelection().toString()), "Playback and navigation");
  await destination.keyboard.press("Control+c");
  await scratch.bringToFront();
  await scratchText.fill("");
  await scratchText.press("Control+v");
  assert.equal(await scratchText.inputValue(), "Playback and navigation");

  await destination.bringToFront();
  await destination.evaluate(() => {
    window.getSelection().removeAllRanges();
    const deny = async () => { throw new DOMException("Clipboard permission denied", "NotAllowedError"); };
    Object.defineProperty(navigator, "clipboard", { value: { readText: deny, writeText: deny } });
  });
  await copyButton.click();
  await target.getByText(/^Use Ctrl\+C or ⌘C/).waitFor();
  await target.getByRole("button", { name: "Paste at playhead", exact: true }).click();
  await target.getByText(/^Use Ctrl\+V or ⌘V/).waitFor();
  await writeClipboard(clipboardText);
  await targetApply.waitFor();
  assert.deepEqual(await geometry(), gapLayout);

  await scratch.close();
  await destination.close();
  await page.bringToFront();
  await section.selectOption("verse");
  await page.getByRole("heading", { name: /Timeline · .*section 2, Verse 1/ }).waitFor();
  await svg.waitFor();

  await chordLabel("chord-0").click();
  await chordLabel("chord-1").click({ modifiers: ["Shift"] });
  assert.equal(await svg.locator(".tw-chord.is-in-range").count(), 2);
  await page.keyboard.press("Control+c");
  await work.getByText(/^Copied 2 chords/).waitFor();
  await goTo(2, 1);
  await page.keyboard.press("Control+v");
  assert.deepEqual(await ghosts(), ["A", "Dm"]);
  assert.deepEqual(await labels(), ["A", "Dm", "A"]);
  await work.getByRole("button", { name: "Apply paste", exact: true }).click();
  assert.deepEqual(await labels(), ["A", "Dm", "A", "Dm"]);
  await work.getByRole("button", { name: "Undo edit", exact: true }).click();
  assert.deepEqual(await labels(), ["A", "Dm", "A"]);

  await page.getByRole("button", { name: "Close dialog" }).click();
  await page.getByRole("button", { name: "Open timeline" }).click();
  await section.selectOption("intro");
  await page.getByRole("heading", { name: /Timeline · .*section 1, Intro/ }).waitFor();
  await svg.waitFor();
  await work.getByRole("button", { name: "Paste at playhead", exact: true }).click();
  await svg.locator(".tw-ghost").first().waitFor();
  assert.deepEqual(await ghosts(), ["A", "Dm"]);
  await work.getByRole("button", { name: "Apply paste", exact: true }).click();
  assert.deepEqual(await labels(), ["A", "Dm", "C"]);
  await work.getByRole("button", { name: "Undo edit", exact: true }).click();
  assert.deepEqual(await labels(), ["G", "C"]);
  const chordCard = chordCards.getByRole("button", { name: "F", exact: true });
  const original = svg.locator('.tw-chord[data-marker="chord-0"]');
  const originalBounds = await chordBounds(original);
  const splitAt = originalBounds.start + (originalBounds.end - originalBounds.start) * 0.42;
  await dragCard(page, chordCard, svg, splitAt, 320);
  await work.getByRole("alert").filter({ hasText: /Chords lane/ }).waitFor();
  assert.deepEqual(await labels(), ["G", "C"]);
  await snap.selectOption("beat");
  await dragCard(page, chordCard, svg, originalBounds.start + 0.01, 218);
  await work.getByRole("alert").filter({ hasText: /already starts here/ }).waitFor();
  assert.ok(await chordCard.isVisible());
  await snap.selectOption("free");
  await dragCard(page, chordCard, svg, splitAt, 218, async () => {
    await svg.locator(".tw-drop-preview.chords").waitFor();
    await page.keyboard.press("Escape");
    await svg.locator(".tw-drop-preview").waitFor({ state: "hidden" });
  });
  assert.deepEqual(await labels(), ["G", "C"]);
  assert.ok(await chordCard.isVisible());
  await dragCard(page, chordCard, svg, splitAt, 218, async () => {
    await svg.locator(".tw-drop-lane.chords").waitFor();
    await svg.locator(".tw-drop-preview.chords").waitFor();
    assert.deepEqual(await chordBounds(original), originalBounds);
  });
  await chordCard.waitFor({ state: "hidden" });
  const placedBounds = await chordBounds(svg.locator('.tw-chord[data-marker="chord-1"]'));
  assert.ok(Math.abs(placedBounds.start - splitAt) < 0.002);
  assert.ok(Math.abs(placedBounds.end - originalBounds.end) < 1e-8);
  assert.ok(Math.abs((await chordBounds(original)).end - placedBounds.start) < 1e-8);
  assert.equal(await select.inputValue(), "chord-1");
  await undoEdit.click();
  assert.deepEqual(await chordBounds(original), originalBounds);
  await chordCard.waitFor();
  await redoEdit.click();
  await chordCard.waitFor({ state: "hidden" });
  await undoEdit.click();
  await chordCard.click();
  assert.match(await select.locator("option:checked").textContent(), /F · Unplaced/);
  assert.ok(await end.isDisabled());
  await work.getByRole("button", { name: "Next unplaced chord", exact: true }).click();
  assert.match(await select.locator("option:checked").textContent(), /E5 · Unplaced/);
  await goTo(1, 2);
  await place.click();
  assert.match(await work.getByRole("alert").innerText(), /would overlap/);
  await select.selectOption("chord-0");
  await work.getByRole("button", { name: "Unplace chord", exact: true }).click();
  await work.getByRole("button", { name: "Next unplaced chord", exact: true }).click();
  assert.match(await select.locator("option:checked").textContent(), /F · Unplaced/);
  await place.click();
  assert.match(await select.locator("option:checked").textContent(), /F · Bar 1 · beat 2/);
  assert.ok(await place.isDisabled());
  assert.ok(await end.isDisabled());
  assert.equal(await chordCards.getByRole("button").count(), 2);
  await undoEdit.click();
  await undoEdit.click();
  assert.equal(await chordCards.getByRole("button").count(), 2);
  await section.selectOption("verse");
  await chordLabel("chord-1").waitFor();
  await select.selectOption("chord-1");
  await editChord.click();
  assert.ok(await chordSymbol.evaluate(input => document.activeElement === input));
  await chordSymbol.press("End");
  await chordSymbol.press("Space");
  assert.equal(await chordSymbol.inputValue(), "Dm ");
  assert.ok(await play.isVisible());
  await chordSymbol.fill("D7");
  await chordSymbol.press("Enter");
  assert.ok(await work.locator(".tw-wave").evaluate(wave => document.activeElement === wave && wave.matches(":focus-visible")));
  assert.equal(await chordSymbol.inputValue(), "D7");
  assert.equal((await api({action: "read"})).revision, before.revision);
  await work.getByRole("button", { name: "Undo edit", exact: true }).click();
  assert.equal(await work.getByLabel("Chord symbol").inputValue(), "Dm");
  await work.getByRole("button", { name: "Redo edit", exact: true }).click();
  await work.locator('.tw-chord[data-marker="chord-1"] .tw-chord-fill').click();
  assert.equal(await chordSymbol.inputValue(), "D7");
  assert.ok(await chordSymbol.evaluate(input => input.readOnly));
  await snap.selectOption("beat");
  const box = await svg.boundingBox();
  // The fixture excerpt starts at 1 second and ends at 8.5 seconds.
  const t = (x) => box.x + ((x - 1) / 7.5) * box.width;
  await page.mouse.move(t(5), box.y + box.height * 160 / 284);
  await page.mouse.down();
  await page.mouse.move(t(5.5), box.y + box.height * 160 / 284, { steps: 10 });
  await page.mouse.up();
  assert.match(await select.locator("option:checked").textContent(), /beat 4/);
  await work.getByRole("button", { name: "Undo edit", exact: true }).click();
  await snap.selectOption("half");
  await select.selectOption("lyric-1");
  assert.ok(await place.isDisabled());
  assert.ok(await chordSymbol.evaluate(input => input.readOnly));
  assert.ok(await work.getByRole("button", { name: "Unplace chord", exact: true }).isDisabled());
  await work.getByRole("button", { name: "Unplace lyric" }).click();
  await page.setViewportSize({ width: 320, height: 900 });
  assert.ok(await tray.locator(".lyrics .tw-card-strip").evaluate(row => row.scrollWidth > row.clientWidth));
  await page.setViewportSize({ width: 1200, height: 1000 });
  await goTo(1, 3.5);
  await setZoom(page, 2);
  await work.getByRole("button", { name: "Show playhead", exact: true }).click();
  const repeatCard = tray.getByRole("button", { name: "2. Repeat", exact: true });
  await dragCard(page, repeatCard, svg, 0.52, 218);
  await work.getByRole("alert").filter({ hasText: /Lyrics lane/ }).waitFor();
  await dragCard(page, repeatCard, svg, 0.52, 320, async () => {
    await svg.locator(".tw-drop-preview.lyrics").waitFor();
  });
  await repeatCard.waitFor({ state: "hidden" });
  await setZoom(page, 1);
  assert.match(
    await select.locator("option:checked").textContent(),
    /beat 3.5/,
  );
  await select.selectOption("lyric-2");
  await goTo(1, 4);
  await place.click();
  assert.match(await select.locator("option:checked").textContent(), /Bar 1 · beat 4/);
  await work.getByRole("button", { name: "Unplace lyric" }).click();

  await svg.click({ position: { x: ((5.5 - 1) / 7.5) * box.width, y: 85 } });
  await work.getByRole("button", { name: "Add chord at playhead" }).press("Enter");
  assert.deepEqual(await chordSymbol.evaluate(input => [document.activeElement === input, input.selectionStart, input.selectionEnd]),
    [true, 0, 0]);
  await page.keyboard.type("E7");
  await chordSymbol.press("Enter");
  assert.equal(await chordSymbol.inputValue(), "E7");
  await work.getByRole("button", { name: "Unplace chord", exact: true }).click();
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
  await work.getByText("Copy chords from another section", { exact: true }).click();
  await work.getByLabel("Source section", { exact: true }).selectOption("intro");
  assert.equal(await work.locator('.tw-ghost').count(), 2);
  assert.equal(await work.getByLabel("Chord symbol").inputValue(), "D7");
  await page.screenshot({path:new URL("ghost-preview.png",output).pathname.replace(/^\/(\w:)/,"$1"),fullPage:true});
  await work.getByRole('button',{name:'Apply ghost chords',exact:true}).click();
  assert.equal(await work.getByLabel("Chord symbol").inputValue(), "G");
  assert.equal(await work.locator('.tw-ghost').count(), 0);
  await work.getByRole('button',{name:'Undo edit',exact:true}).click();
  await select.selectOption('chord-1');
  assert.equal(await work.getByLabel("Chord symbol").inputValue(), "D7");
  await work.getByText("Copy chords from another section", { exact: true }).click();
  const timelineDialog = page.getByRole("dialog", { name: /^Timeline · / });
  const scrollBody = timelineDialog.locator(".modal-body");
  await scrollBody.evaluate(body => { body.scrollTop = 0; });
  await page.screenshot({
    path: new URL("desktop.png", output).pathname.replace(/^\/(\w:)/, "$1"),
    fullPage: true,
  });
  async function checkPanels(stacked) {
    const panels = ["Playback and navigation", "Marker editing", "Progressions"]
      .map(name => work.getByRole("region", { name, exact: true }));
    const wave = await svg.boundingBox();
    const boxes = await Promise.all(panels.map(panel => panel.boundingBox()));
    assert.ok(boxes.every(box => box.x >= wave.x - 1 && box.y > wave.y + wave.height));
    if (stacked) {
      assert.ok(boxes.every(box => Math.abs(box.width - wave.width) < 1));
      assert.ok(boxes[1].y > boxes[0].y && boxes[2].y > boxes[1].y);
    } else {
      assert.ok(boxes[0].x < boxes[1].x && boxes[1].x < boxes[2].x);
      assert.ok(boxes[0].y === boxes[1].y && boxes[1].y === boxes[2].y);
      assert.ok(Math.abs(boxes[2].x + boxes[2].width - wave.x - wave.width) < 1);
    }
    assert.ok(await work.evaluate(node => node.scrollWidth <= node.clientWidth));
  }
  async function checkHeader(stacked, minimumVisibleWave = 150) {
    const metrics = await timelineDialog.evaluate(dialog => {
      const header = dialog.querySelector("header");
      const body = dialog.querySelector(".modal-body");
      const scrollBefore = body.scrollTop;
      body.scrollTop = 0;
      const wave = body.querySelector(".tw-wave").getBoundingClientRect();
      const save = header.querySelector(".tw-save-buttons");
      const title = header.querySelector("h2").getBoundingClientRect();
      const close = header.querySelector(":scope > button").getBoundingClientRect();
      const first = save.querySelector("button");
      const saveBox = save.getBoundingClientRect();
      const origin = body.getBoundingClientRect();
      const y = first.getBoundingClientRect().y;
      body.scrollTop = body.scrollHeight;
      const { x, y: buttonY, width, height } = first.getBoundingClientRect();
      const stayReachable = y === buttonY && first.contains(document.elementFromPoint(x + width / 2, buttonY + height / 2));
      body.scrollTop = scrollBefore;
      return {
        left: wave.left - origin.left,
        right: origin.left + body.clientWidth - wave.right,
        saveAtRight: Math.abs(header.querySelector(".waveform-zoom").getBoundingClientRect().right - close.right) <= 1 ||
          (close.left - header.querySelector(".waveform-zoom").getBoundingClientRect().right >= 0 && close.left - header.querySelector(".waveform-zoom").getBoundingClientRect().right < 16),
        titleAbove: title.bottom <= saveBox.top,
        sameRow: title.top < saveBox.bottom && title.bottom > saveBox.top,
        stayReachable,
        waveVisible: innerHeight - wave.top,
        bodyHeight: body.clientHeight,
        bodyOverflow: body.scrollWidth > body.clientWidth,
        headerOverflow: header.scrollWidth > header.clientWidth,
      };
    });
    assert.ok(metrics.left <= 13 && metrics.right <= 13, JSON.stringify(metrics));
    assert.ok(metrics.saveAtRight && (stacked ? metrics.titleAbove : metrics.sameRow), JSON.stringify(metrics));
    assert.ok(metrics.stayReachable && !metrics.bodyOverflow && !metrics.headerOverflow, JSON.stringify(metrics));
    assert.ok(metrics.bodyHeight >= 200, JSON.stringify(metrics));
    assert.ok(metrics.waveVisible >= minimumVisibleWave, JSON.stringify(metrics));
  }
  async function checkPanelTabOrder() {
    await svg.focus();
    const visited = [];
    for (let i = 0; i < 45 && visited.length < 4; i++) {
      await page.keyboard.press("Tab");
      const focus = await page.evaluate(() => {
        const field = document.activeElement;
        const panel = field.closest(".tw-panel")?.querySelector("h3")?.textContent;
        const { x, y, width, height } = field.getBoundingClientRect();
        return { panel, reachable: field.contains(document.elementFromPoint(x + width / 2, y + height / 2)) };
      });
      if (focus.panel) {
        assert.ok(focus.reachable, `Focused control covered in ${focus.panel}`);
        if (focus.panel !== visited.at(-1)) visited.push(focus.panel);
      }
    }
    assert.deepEqual(visited, ["Unplaced markers", "Playback and navigation", "Marker editing", "Progressions"]);
  }
  async function checkMarkerActions() {
    const add = work.getByRole("button", { name: /^(Add chord|Edit .+) at playhead$/ });
    const remove = work.getByRole("button", { name: "Unplace chord", exact: true });
    for (const [field, first, last] of [[select, place, end], [chordSymbol, add, remove]]) {
      const [fieldBox, firstBox, lastBox] = await Promise.all([field, first, last].map(control => control.boundingBox()));
      assert.ok(fieldBox.x + fieldBox.width <= firstBox.x && firstBox.x + firstBox.width <= lastBox.x);
      assert.ok(Math.abs(fieldBox.y + fieldBox.height - lastBox.y - lastBox.height) < 1);
      assert.equal(await first.textContent(), "");
      assert.equal(await last.textContent(), "");
    }
  }
  await checkPanels(false);
  await checkMarkerActions();
  await checkHeader(false);
  await checkPanelTabOrder();
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    await checkPanels(true);
    await checkMarkerActions();
    await checkHeader(true);
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      `overflow at ${width}`,
    );
  }
  await checkPanelTabOrder();
  await page.setViewportSize({ width: 320, height: 568 });
  // XRSM-77's section controls leave about 123 CSS pixels visible initially at this height.
  await checkHeader(true, 120);
  await svg.scrollIntoViewIfNeeded();
  const visibleWave = await svg.evaluate(wave => {
    const rect = wave.getBoundingClientRect();
    const body = wave.closest(".modal-body").getBoundingClientRect();
    return Math.min(rect.bottom, body.bottom) - Math.max(rect.top, body.top);
  });
  assert.ok(visibleWave >= 300, `Only ${visibleWave} pixels of the waveform are reachable`);
  await scrollBody.evaluate(body => { body.scrollTop = 0; });
  await page.screenshot({
    path: new URL("phone.png", output).pathname.replace(/^\/(\w:)/, "$1"),
    fullPage: true,
  });
  const firstSave = save.getByRole("button", { name: "Accept and save chords", exact: true });
  const failSave = async route => {
    if (route.request().postDataJSON()?.action === "timing-repair-timeline-apply") {
      await route.fulfill({ status: 409, json: { error: "Fixture declined the save." } });
    } else await route.fallback();
  };
  await page.route("**/api/songs", failSave);
  await firstSave.click();
  await save.getByRole("alert").filter({ hasText: "Fixture declined the save." }).waitFor();
  assert.equal((await api({ action: "read" })).revision, before.revision);
  await page.unroute("**/api/songs", failSave);
  await firstSave.click();
  await save.getByText(/Chords accepted and saved.*Lyric lane awaiting acceptance/).waitFor();
  await page.setViewportSize({ width: 1200, height: 1000 });
  const chordsOnly = await api({ action: "read" });
  await page.getByRole("button", { name: "Close dialog" }).click();
  await page.getByRole("button", { name: "Open timeline" }).click();
  await save.getByText(/Chords accepted and saved.*Lyric lane awaiting acceptance/).waitFor();
  await select.selectOption("lyric-1");
  assert.match(await select.locator("option:checked").textContent(), /beat 3.5/);
  const saveRequests = [];
  const observeSave = request => {
    if (request.url().endsWith('/api/songs') && request.method() === 'POST')
      saveRequests.push(request.postDataJSON().action);
  };
  page.on('request', observeSave);
  const retainedWave = await work.locator('.tw-wave').elementHandle();
  const retainedAudio = await work.locator('audio').elementHandle();
  const selectionBeforeSave = await select.inputValue();
  await setZoom(page, 2);
  const audioBeforeSave = await retainedAudio.evaluate(node => ({time:node.currentTime, speed:node.playbackRate}));
  const saveStarted = performance.now();
  assert.equal(await save.getByRole("button", { name: "Accept and save both lanes", exact: true }).count(), 0);
  const saveLyrics = save.getByRole("button", { name: "Accept and save lyrics", exact: true });
  assert.ok(await saveLyrics.evaluate(button => button.classList.contains("primary")));
  await saveLyrics.click();
  await save.getByText("Both lanes accepted and saved.", { exact: true }).waitFor().catch(async error => {
    console.error(await save.innerText());
    await page.screenshot({ path: new URL("save-failure.png", output).pathname.replace(/^\/(\w:)/, "$1"), fullPage: true });
    throw error;
  });
  const saveElapsed = performance.now() - saveStarted;
  assert.ok(await retainedWave.evaluate(node => node.isConnected), 'Save must retain the waveform element');
  assert.ok(await retainedAudio.evaluate(node => node.isConnected), 'Save must retain the audio element');
  assert.equal(await select.inputValue(), selectionBeforeSave);
  assert.equal(await zoomLevel(page), 2);
  assert.deepEqual(await retainedAudio.evaluate(node => ({time:node.currentTime, speed:node.playbackRate})), audioBeforeSave);
  assert.deepEqual(saveRequests, ['timing-repair-timeline-apply']);
  page.off('request', observeSave);
  console.log(JSON.stringify({save_to_confirmation_ms: saveElapsed, waveform_remounted:false, save_requests:saveRequests}));
  let after = await api({ action: "read" });
  const verse = after.songs[0].arrangement.sections[1];
  assert.equal(verse.chords[1].chord, "D7");
  assert.equal(verse.lyrics[1].start_seconds, 5.25);
  assert.equal(verse.lyrics[2].start_seconds, null);
  assert.deepEqual(verse.lyrics.map(line => line.text), before.songs[0].arrangement.sections[1].lyrics.map(line => line.text));
  assert.deepEqual(
    after.songs[0].arrangement.sections[0],
    before.songs[0].arrangement.sections[0],
  );
  await page.getByRole("button", { name: "Close dialog" }).click();
  await page.getByText("Sections needing review: 2", { exact: true }).waitFor();
  await page.getByRole("button", { name: "Open timeline" }).click();
  await save.getByText("Both lanes accepted and saved.", { exact: true }).waitFor();
  await select.selectOption("chord-1");
  assert.equal(await work.getByLabel("Chord symbol").inputValue(), "D7");
  await page.reload();
  await save.getByText("Both lanes accepted and saved.", { exact: true }).waitFor();
  assert.equal((await api({ action: "read" })).revision, after.revision);
  const dialog = await page.getByRole("dialog").boundingBox();
  assert.equal(Math.round(dialog.width), 1200);
  assert.equal(Math.round(dialog.height), 1000);
  await page.getByRole("button", { name: "Close dialog" }).click();
  await page.getByRole("button", { name: "Undo saved review" }).click();
  await page.waitForTimeout(500);
  after = await api({ action: "read" });
  assert.deepEqual(after.songs, chordsOnly.songs);
  await page.getByRole("button", { name: "Undo saved review" }).click();
  await page.waitForTimeout(500);
  after = await api({ action: "read" });
  assert.deepEqual(after.songs, before.songs);
  await page.getByRole("button", { name: "Open timeline" }).click();
  await page.getByLabel("Timeline section").selectOption("intro");
  await page.getByRole("heading", { name: /Timeline · .*section 1, Intro/ }).waitFor();
  await work.locator(".tw-wave").waitFor();
  assert.equal(
    await work.getByLabel("Selected marker").locator("option").count(),
    5,
  );
  const discardWarning = save.getByText("Any save here discards 2 unplaced chords in this section.", { exact: true });
  await discardWarning.waitFor();
  assert.equal(await save.getByRole("button", { name: "Accept and save lyrics", exact: true }).getAttribute("aria-describedby"), await discardWarning.getAttribute("id"));
  await select.selectOption("chord-2");
  await editChord.click();
  await chordSymbol.fill("C7");
  await chordSymbol.press("Enter");
  await save.getByRole("button", { name: "Accept and save lyrics", exact: true }).click();
  await save.getByText(/Chord lane awaiting acceptance. Lyrics accepted and saved/).waitFor();
  await tray.waitFor({ state: "hidden" });
  assert.equal(await select.inputValue(), "chord-1");
  assert.equal(await chordSymbol.inputValue(), "C7");
  const lyricsOnly = await api({ action: "read" });
  assert.deepEqual(lyricsOnly.songs[0].arrangement.sections[0].chords.map(c => c.chord), ["G", "C"]);
  await page.reload();
  await page.getByLabel("Timeline section").selectOption("intro");
  await save.getByText(/Chord lane awaiting acceptance. Lyrics accepted and saved/).waitFor();
  assert.deepEqual(await labels(), ["G", "C7"]);
  await work.getByText("Copy chords from another section", { exact: true }).click();
  await work.getByLabel("Source section", { exact: true }).selectOption("verse");
  await work.getByRole('button',{name:'Apply ghost chords',exact:true}).click();
  assert.equal(await save.getByRole("button", { name: "Accept and save both lanes", exact: true }).count(), 0);
  const saveChords = save.getByRole("button", { name: "Accept and save chords", exact: true });
  assert.ok(await saveChords.evaluate(button => button.classList.contains("primary")));
  await saveChords.click();
  await save.getByText("Both lanes accepted and saved.", { exact: true }).waitFor();
  const copied = await api({action:'read'});
  const introChords = copied.songs[0].arrangement.sections[0].chords;
  assert.deepEqual(introChords.map(c=>[c.chord,c.bar,c.beat,c.duration_beats]),[['A',1,1,2],['Dm',1,3,2],['A',2,1,4]]);
  assert.deepEqual(copied.songs[0].arrangement.sections[1],before.songs[0].arrangement.sections[1]);
  await page.reload();
  await page.getByLabel("Timeline section").selectOption("intro");
  await save.getByText("Both lanes accepted and saved.", { exact: true }).waitFor();
  assert.deepEqual(await labels(), ["A", "Dm", "A"]);
  await tray.waitFor({ state: "hidden" });
  await page.getByRole("button", { name: "Close dialog" }).click();
  await page.getByRole("button", { name: "Open timeline" }).click();
  const saveBoth = save.getByRole("button", { name: "Accept and save both lanes", exact: true });
  assert.ok(await saveBoth.evaluate(button => button.classList.contains("primary")));
  await saveBoth.click();
  await save.getByText("Both lanes accepted and saved.", { exact: true }).waitFor();
  const combined = await api({action:'read'});
  assert.deepEqual(Object.keys(combined.songs[0].arrangement.sections[1].timing_acceptance).sort(), ["chords", "lyrics"]);
  const repairEnd = await browser.newPage();
  repairEnd.on("pageerror", e => errors.push(e.message));
  await repairEnd.route("**/api/songs", async route => {
    const request = route.request();
    if (request.postDataJSON().action !== "timing-repair-timeline-open") return route.continue();
    const response = await route.fetch();
    const value = await response.json();
    value.timeline.chords[0].end = null;
    await route.fulfill({ response, json: value });
  });
  await repairEnd.goto(fixtureUrl);
  const repairMarker = repairEnd.getByLabel("Selected marker");
  await repairMarker.selectOption("chord-0");
  assert.match(await repairMarker.locator("option:checked").textContent(), /Unplaced/);
  const repairWave = repairEnd.locator(".tw-wave");
  await repairWave.focus();
  for (let index = 0; index < 7; index++) await repairEnd.keyboard.press("ArrowRight");
  const repairButton = repairEnd.getByRole("button", { name: "Place chord end at playhead", exact: true });
  await repairButton.click();
  assert.doesNotMatch(await repairMarker.locator("option:checked").textContent(), /Unplaced/);
  await repairEnd.getByText(/→ Bar 1 · beat 2/).waitFor();
  assert.ok(await repairButton.isDisabled());
  await repairEnd.close();

  const touch = await browser.newContext({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 850 } });
  const phone = await touch.newPage();
  phone.on("pageerror", error => errors.push(error.message));
  phone.on("dialog", dialog => dialog.accept());
  await phone.goto(`${fixtureUrl}?song=2`);
  await phone.getByLabel("Timeline section").selectOption("intro");
  const phoneWork = phone.getByRole("region", { name: "Waveform listening review" });
  await phoneWork.locator(".tw-wave").waitFor();
  const phoneWave = phoneWork.locator(".tw-wave");
  const phoneCard = phoneWork.getByRole("region", { name: "Unplaced markers" }).getByRole("button", { name: "F", exact: true });
  const phoneMarkerSelect = phoneWork.getByLabel("Selected marker");
  await phoneCard.tap();
  assert.equal(await phoneCard.getAttribute("aria-pressed"), "true");
  assert.equal(await phoneMarkerSelect.inputValue(), "chord-1");
  const phoneBounds = await chordBounds(phoneWave.locator('.tw-chord[data-marker="chord-0"]'));
  await phoneWave.scrollIntoViewIfNeeded();
  const touchFrom = await centerOf(phoneCard);
  const touchTo = await wavePoint(phoneWave, (phoneBounds.start + phoneBounds.end) / 2, 218);
  const cdp = await touch.newCDPSession(phone);
  const gesture = (type, point) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints: point ? [point] : [] });
  await gesture("touchStart", touchFrom);
  await gesture("touchMove", { x: touchFrom.x, y: touchFrom.y - 24 });
  await gesture("touchMove", touchTo);
  await phoneWave.locator(".tw-drop-preview.chords").waitFor();
  await gesture("touchEnd");
  await phoneCard.waitFor({ state: "hidden" });
  const phoneSave = phone.getByRole("group", { name: "Save timeline" });
  const phoneAccepted = phoneSave.getByText(/(?:Chords|Both lanes) accepted and saved/i);
  await cdp.detach();
  await phoneSave.getByRole("button", { name: "Accept and save chords", exact: true }).click();
  await phoneAccepted.or(phoneSave.getByRole("alert")).waitFor({ timeout: 5000 }).catch(async error => {
    console.error(await phoneSave.innerText());
    throw error;
  });
  assert.ok(await phoneAccepted.isVisible(), await phoneSave.innerText());
  const savedSplit = (await api({ action: "read" })).songs[1].arrangement.sections[0].chords;
  assert.deepEqual(savedSplit.map(chord => chord.chord), ["E", "F", "C"]);
  assert.equal(savedSplit[0].repair_position.end, savedSplit[1].repair_position.start);
  assert.equal(savedSplit[1].repair_position.end, 0.75);
  await phone.reload();
  await phone.getByLabel("Timeline section").selectOption("intro");
  await phoneAccepted.waitFor();
  assert.deepEqual(await phoneWave.locator(".tw-chord-label text").allTextContents(), ["E", "F", "C"]);
  assert.equal(await phoneWork.getByLabel("Snap to").inputValue(), "free");
  await touch.close();

  assert.deepEqual(errors, []);
  const report = {
    passed: true,
    checks: [
      "actual TimingRepair API and Document persistence",
      "uncertain chord correction",
      "pointer drag and beat snapping",
      "unplaced cards are selectable by keyboard and touch, with full lyric text on hover and focus",
      "mouse and touch card placement with lane previews, occupied chord splitting, wrong-lane rejection and Escape cancellation",
      "free default, half-beat lyric drop with zoom and pan, and atomic chord split undo/redo",
      "playhead placement and saved card placements reopened through the real timeline API",
      "lyric unplace",
      "chord add/remove",
      "draft undo/redo",
      "10-action draft history, separate lyric edit and cancel, playhead insertion, and keyboard range unplacement",
      "chord regions and lyric text select markers, with seeking confined to the recording lane",
      "1×–128× zoom and playback follow through the opening, centre, and ending of the waveform",
      "research preview replaces the visible chord lane, cancels to a dirty draft, and applies as one undoable action",
      "audible fixture playback and loop",
      "waveform Space play/pause, mapped beat stepping and zoom follow with native chord input",
      "in-place chord editing and cancel, progression preview/apply/undo across sections, and bounded chord and lyric audition",
      "precise keyboard seek, rejection of invalid edits, explicit occupied chord editing, unplaced worklist, and pending-lane save",
      "reopen draft",
      "desktop and phone layout",
      "flat waveform with compact margins, top-right save buttons that stay visible while scrolling, and narrow-screen save and error feedback",
      "native keyboard cross-song and cross-tab clipboard with plain-text round trip, timing gaps and draft undo/redo",
      "invalid or incompatible clipboard rejection, inline text paste and native text history",
      "system clipboard buttons and denied-permission shortcut fallback, plus normal selected page text copy",
      "explicit lane apply",
      "saved-song undo",
      "automatic visual editor without old proposal controls",
      "clean section opens without a research job",
      "full viewport editor",
      "ghost source preview, apply, undo and persistence without changing source",
      "lane acceptance persists through close, reopen and refresh, and combined save writes both lanes",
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
  rmSync(cacheDir, { recursive: true, force: true });
}
