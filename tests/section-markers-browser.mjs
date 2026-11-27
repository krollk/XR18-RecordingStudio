// Run against the disposable Linux simulator in section_markers_server.py.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "../frontend/node_modules/typescript/lib/typescript.js";

// Compare the saved chart through the same playback lookup used in Showtime.
const code = ts.transpileModule(
  readFileSync(new URL("../frontend/src/lyric-timeline.ts", import.meta.url), "utf8"),
  { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 } },
).outputText;
const { lyricTimeline, chordAt, chordCueAt, lyricAt } = await import(
  "data:text/javascript;base64," + Buffer.from(code).toString("base64")
);
function comparePlayback(before, after) {
  const charts = [before, after].map((s) => lyricTimeline(s));
  const times = new Set(
    charts.flatMap((t) => [...t.timed, ...t.timedChords].flatMap((e) => [e.start, e.end])),
  );
  for (const t of times)
    for (const bar of [t - 0.00001, t, t + 0.00001]) {
      const sounding = charts.map((chart) => {
        const span = chart.sections.find((s) => bar >= s.start && bar < s.end);
        if (!span) return null;
        const pulse = (bar % 1) * span.pulses;
        const pos = {
          phase: "song",
          song_bar: Math.floor(bar) + 1,
          beats: span.pulses,
          beat: Math.floor(pulse) + 1,
          beat_fraction: pulse % 1,
        };
        return [
          chart.timedChords.find((c) => c.id === chordAt(chart, pos))?.chord.chord,
          chart.timed.find((l) => l.id === lyricAt(chart, pos))?.line.text,
          chordCueAt(chart, pos)?.remaining.toFixed(8),
        ];
      });
      assert.deepEqual(sounding[0], sounding[1], "Playback at song bar " + (bar + 1));
    }
}
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH });
const base = "http://127.0.0.1:18081";
const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, hasTouch: true });
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const button = (name) => page.getByRole("button", { name, exact: true });
async function api(body) {
  return page.evaluate(async (input) => {
    const r = await fetch("/api/songs", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Studio-Client": "1" },
      body: JSON.stringify(input),
    });
    if (!r.ok) throw Error(await r.text());
    return r.json();
  }, body);
}
async function open(id) {
  await page.goto(base + "/static/ui/index.html#/songs/" + id);
  await button("Edit alignment").click();
  await page.waitForFunction(
    () =>
      !document.querySelector('[aria-label="Start at song bar"]')?.disabled &&
      !!document.querySelector('[aria-label="Start at song bar"]'),
  );
}
async function move(bar) {
  const input = page.getByRole("spinbutton", { name: "Start at song bar" });
  await input.fill(String(bar));
  await input.press("Enter");
}
async function ready() {
  await page.waitForFunction(() =>
    [...document.querySelectorAll("button")].some(
      (b) => b.textContent === "Save changes" && !b.disabled,
    ),
  );
}
async function drag(touch) {
  const handle = page.getByRole("slider", { name: "Verse 1 start", exact: true });
  await handle.scrollIntoViewIfNeeded();
  const point = await handle.evaluate((node) => {
    const svg = node.ownerSVGElement;
    const p = new DOMPoint(2, 8).matrixTransform(node.getScreenCTM());
    let delta;
    if (svg.classList.contains("reference-wave")) {
      const x = Number(node.transform.baseVal[0].matrix.e);
      const prior = [...svg.querySelectorAll(".reference-wave-bar line")]
        .map((l) => l.x1.baseVal.value)
        .filter((v) => v < x - 0.001);
      delta = (x - Math.max(...prior)) * svg.getScreenCTM().a;
    } else delta = svg.getBoundingClientRect().width / 43;
    return { x: p.x, y: p.y, delta };
  });
  if (touch) {
    const client = await page.context().newCDPSession(page);
    await client.send("Input.dispatchTouchEvent", {
      type: "touchStart",
      touchPoints: [{ x: point.x, y: point.y }],
    });
    await client.send("Input.dispatchTouchEvent", {
      type: "touchMove",
      touchPoints: [{ x: point.x - point.delta, y: point.y }],
    });
    await client.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    await client.detach();
  } else {
    await page.mouse.move(point.x, point.y);
    await page.mouse.down();
    await page.mouse.move(point.x - point.delta, point.y, { steps: 6 });
    await page.mouse.up();
  }
  await ready();
}
try {
  for (const id of ["marker-chart", "marker-wave"]) {
    await open(id);
    const before = await api({ action: "reference-marker-snapshot", song_id: id });
    assert.equal(
      before.song.arrangement.sections[0].bars,
      31,
      "Restart the disposable fixture before this test",
    );
    const nextOffset = before.reference.alignment?.offset_seconds === 0.125 ? 0.25 : 0.125;
    if (id === "marker-wave") {
      await button("Recording grid").click();
      const offset = page.getByLabel("Alignment offset in seconds");
      await offset.fill(String(nextOffset));
      await offset.press("Enter");
      await button("Save alignment").click();
      await page.waitForFunction(() =>
        [...document.querySelectorAll("button")].some(
          (b) => b.textContent === "Save alignment" && b.disabled,
        ),
      );
      const bpm = page.getByLabel("Alignment BPM");
      await bpm.fill("241");
      await bpm.press("Enter");
      await button("Revert").click();
      await page.waitForFunction(
        () => Number(document.querySelector('[aria-label="Alignment BPM"]').value) === 240,
      );
      await button("Zoom in").click();
      await button("Zoom out").click();
      await button("Section starts").click();
    }
    await page.setViewportSize(id === "marker-chart" ? {width:1366,height:768} : {width:390,height:844});
    assert.equal(await button("Section starts").getAttribute("aria-pressed"), "true");
    assert.equal(await page.getByLabel("Alignment offset in seconds").count(), 0);
    await button("Zoom in").click();
    assert.ok(await page.getByRole("slider",{name:"Verse 1 start"}).isVisible());
    if (id === "marker-wave") {
      const scroll = page.getByLabel("Scroll alignment timeline");
      const initialLeft = Number(await scroll.inputValue());
      const wave = await page.locator("svg.reference-wave").boundingBox();
      await page.mouse.move(wave.x + wave.width/2, wave.y + wave.height/2);
      await page.mouse.down();
      await page.mouse.move(wave.x + wave.width/2 + 24, wave.y + wave.height/2);
      await page.mouse.up();
      assert.ok(Number(await scroll.inputValue()) < initialLeft, "Waveform drag pans the view");
      assert.equal(await button("Save changes").isDisabled(), true);
    }
    await button("Zoom out").click();
    await drag(id === "marker-chart");
    assert.equal(await page.getByLabel("Start at song bar").inputValue(), "31");
    await page.getByRole("heading",{name:"Verse 1 starts one bar earlier."}).waitFor();
    await page.getByText("1 unsaved section change",{exact:true}).waitFor();
    assert.ok(!(await page.getByLabel("Material at the boundary").isVisible()));
    await page.getByText("Show details",{exact:true}).click();
    const footer = await button("Save changes").boundingBox();
    assert.ok(footer.y >= 0 && footer.y + footer.height <= page.viewportSize().height);
    const modal = await page.getByRole("dialog",{name:"Edit alignment"}).boundingBox();
    assert.equal(Math.round(modal.width),page.viewportSize().width);
    assert.equal(Math.round(modal.height),page.viewportSize().height);
    assert.ok((await page.getByLabel("Material at the boundary").innerText()).includes("Unplaced"));
    const handle = page.getByRole("slider", { name: "Verse 1 start", exact: true });
    await handle.press("ArrowRight");
    assert.equal(await page.getByLabel("Start at song bar").inputValue(), "32");
    await move(33);
    await ready();
    await button("Revert").click();
    await button("Move one bar earlier").click();
    await ready();
    await button("Move one bar later").click();
    await move(31);
    await ready();
    await button("Audition bars 30–32").click();
    await page.locator(".marker-footer p").filter({ hasText: "Verse 1 · Bar 31" }).waitFor();
    if (id === "marker-chart") {
      await ready(); // The bounded native chart stops after the two destination bars.
      await button("Audition bars 30–32").click();
    }
    await button("Stop audition").click();
    await ready();
    assert.equal(
      (await api({ action: "reference-marker-snapshot", song_id: id })).song.arrangement.sections[0].bars,
      31,
    );
    const save = page.waitForResponse(
      (r) =>
        r.request().method() === "POST" && r.request().postDataJSON()?.action === "reference-marker-save",
    );
    await button("Save changes").click();
    assert.ok((await save).ok());
    const saved = await api({ action: "reference-marker-snapshot", song_id: id });
    assert.equal(saved.song.arrangement.sections[0].bars, 30);
    assert.deepEqual(
      saved.song.arrangement.sections[1].chords.map((c) => c.chord),
      ["Am", "D"],
    );
    if (id === "marker-wave") assert.equal(saved.reference.alignment.offset_seconds, nextOffset);
    comparePlayback(before.song, saved.song);
    await page.keyboard.press("Escape");
    await button("Edit alignment").click();
    await page.waitForFunction(
      () => document.querySelector('[aria-label="Start at song bar"]')?.value === "31",
    );
    await api({ action: "undo", revision: saved.revision });
    const undone = await api({ action: "reference-marker-snapshot", song_id: id });
    assert.deepEqual(undone.song, before.song);
    console.log(id + " passed drag, keyboard, exact bar, revert, native audition, save, reopen and undo");
    await page.goto("about:blank");
  }
  assert.deepEqual(errors, []);
} catch (error) {
  console.error((await page.locator("body").innerText()).slice(-4800));
  throw error;
} finally {
  await browser.close();
}
