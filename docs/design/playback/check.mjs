// Run against the generated, local Summer of 69 preview.
import assert from "node:assert/strict";
import { dirname, join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const { chromium } = await import(
  process.env.PLAYWRIGHT_MODULE || "playwright"
);
const url = pathToFileURL(resolve(process.argv[2])).href;
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH,
});
try {
  for (const [width, height] of [
    [1366, 900],
    [960, 600],
    [390, 844],
    [320, 844],
  ]) {
    const page = await browser.newPage({ viewport: { width, height } });
    const errors = [],
      external = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("request", (req) => {
      if (/^https?:/.test(req.url())) external.push(req.url());
    });
    await page.clock.install({ time: new Date("2026-01-01T12:00:00Z") });
    await page.clock.pauseAt(new Date("2026-01-01T12:00:01Z"));
    await page.goto(url);
    await page.evaluate(() => document.fonts.ready);
    const button = (name) => page.getByRole("button", { name, exact: true });
    const stage = page.locator("#player");
    const bar = () => stage.getAttribute("data-bar");
    const chart = page.locator("#chart");
    const sections = page.locator("#map .segment");
    const gap = page.locator('.lyric[data-section="0"]').first();
    assert.equal(await sections.count(), 9);
    assert.equal(await bar(), "10");
    assert.equal(await page.locator("#total-bars").textContent(), "144");
    if (process.argv.includes("--screenshots") && [390, 1366].includes(width)) {
      const filename =
        width === 1366 ? "tablet-showtime.png" : "phone-practice.png";
      await page.screenshot({
        path: join(dirname(resolve(process.argv[2])), filename),
      });
    }
    assert.deepEqual(await gap.locator(".chord").allTextContents(), [
      "D5",
      "A5",
    ]);
    assert.deepEqual(
      await page.locator('.lyric[data-section="0"] .chord').allTextContents(),
      ["D5", "A5", "D5", "A5", "D5", "A5", "D5", "A5"],
    );
    const anchorRow = page.locator('.lyric[data-section="0"]').nth(5);
    assert.equal(await anchorRow.locator(".word").first().textContent(), "Had");
    assert.equal(await anchorRow.locator(".chord").first().textContent(), "A5");
    assert.equal(
      await page
        .locator('.lyric[data-section="0"]')
        .nth(4)
        .locator(".word")
        .last()
        .textContent(),
      "school",
    );
    const layout = await chart.evaluate((pane) => {
      const row = pane.querySelector(".lyric");
      const before = [...row.querySelectorAll(".word")].map((w) => [
        w.offsetLeft,
        w.offsetWidth,
      ]);
      for (const c of row.querySelectorAll(".chord")) c.hidden = true;
      const after = [...row.querySelectorAll(".word")].map((w) => [
        w.offsetLeft,
        w.offsetWidth,
      ]);
      for (const c of row.querySelectorAll(".chord")) c.hidden = false;
      const style = getComputedStyle(row.querySelector(".chord"));
      const noLane = pane.querySelectorAll(".lyric")[1];
      return {
        before,
        after,
        size: parseFloat(style.fontSize),
        border: style.borderWidth,
        pad: style.padding,
        noLane: [...noLane.querySelectorAll(".word")].every(
          (w) => getComputedStyle(w).paddingTop === "0px",
        ),
      };
    });
    assert.deepEqual(
      layout.before,
      layout.after,
      "Chord placement must preserve the natural word positions",
    );
    assert.ok(layout.size >= 11.5 && layout.noLane);
    assert.equal(layout.border, "0px");
    assert.equal(layout.pad, "0px");
    const spans = await sections.evaluateAll((nodes) =>
      nodes.map((n) => n.getBoundingClientRect().width),
    );
    const perBar = spans.reduce((a, b) => a + b, 0) / 144;
    [18, 14, 8, 18, 8, 8, 8, 34, 28].forEach((length, i) =>
      assert.ok(Math.abs(spans[i] - length * perBar) < 1),
    );
    const timerGeometry = () =>
      page.locator("#meter").evaluate((e) => [e.offsetWidth, e.offsetHeight]);
    const fullSize = await timerGeometry();
    assert.deepEqual(fullSize, [286, 56]);
    const headerFit = () =>
      page.evaluate(() => {
        const rect = (id) => document.querySelector(id).getBoundingClientRect();
        const timer = rect("#meter"),
          canvas = rect("#player");
        return (
          timer.left >= canvas.left &&
          timer.right <= canvas.right &&
          Math.abs(timer.left + timer.right - canvas.left - canvas.right) < 2
        );
      });
    async function longMetadata() {
      await page.evaluate(() => {
        for (const id of ["title", "section-name", "upcoming", "source"]) {
          const node = document.getElementById(id);
          node.dataset.old = node.textContent;
          node.textContent = "Unusually long performance metadata ".repeat(7);
        }
      });
      assert.deepEqual(await timerGeometry(), fullSize);
      assert.ok(await headerFit());
      await page.evaluate(() => {
        for (const node of document.querySelectorAll("[data-old]")) {
          node.textContent = node.dataset.old;
          delete node.dataset.old;
        }
      });
    }
    await longMetadata();
    await page.evaluate(() => {
      window.observed = [];
      const player = document.querySelector("#player");
      new MutationObserver(() => {
        const chord = document.querySelector(".chord.sounding");
        if (chord)
          window.observed.push([
            player.dataset.bar,
            player.dataset.beat,
            chord.textContent,
            chord.dataset.anchor,
          ]);
      }).observe(player, {
        subtree: true,
        attributes: true,
        attributeFilter: ["class", "data-beat", "data-bar"],
      });
    });
    await button("Play").click();
    await page.clock.runFor(4700);
    await button("Pause").click();
    const observed = await page.evaluate(() => window.observed);
    assert.ok(
      observed.some(
        ([b, i, c, a]) =>
          b === "11" && i === "1" && c === "D5" && a === "before",
      ),
      "Bar 11 D5",
    );
    assert.ok(
      observed.some(
        ([b, i, c, a]) =>
          b === "12" && i === "4" && c === "A5" && a === "before",
      ),
      "Pre-downbeat A5",
    );
    const frozen = await stage.getAttribute("data-position");
    await button("Tablet Showtime").click();
    await sections.nth(1).click();
    assert.match(
      await page.locator("#section-preview").innerText(),
      /19\s*[–-]\s*32/,
    );
    assert.equal(await button("Jump here").count(), 0);
    assert.equal(await stage.getAttribute("data-position"), frozen);
    await page.keyboard.press("Escape");
    await button("Phone Practice").click();
    assert.equal(await stage.getAttribute("data-position"), frozen);
    assert.deepEqual(await timerGeometry(), fullSize);
    await sections.nth(1).click();
    await button("Jump here").click();
    assert.equal(await bar(), "19");
    await button("Previous bar").click();
    assert.equal(await bar(), "18");
    assert.ok(
      await chart.evaluate((pane) => {
        const next = pane
            .querySelector('.lyric[data-section="1"]')
            .getBoundingClientRect(),
          view = pane.getBoundingClientRect();
        return next.top >= view.top && next.bottom <= view.bottom;
      }),
      "First chorus line already in view before the section change",
    );
    await button("Next bar").click();
    assert.equal(await bar(), "19");
    assert.ok(
      await chart.evaluate((pane) => {
        const lastVerse = [...pane.querySelectorAll('.lyric[data-section="0"]')]
          .at(-1)
          .getBoundingClientRect();
        const firstChorus = pane
          .querySelector('.lyric[data-section="1"]')
          .getBoundingClientRect();
        const bounds = pane.getBoundingClientRect();
        return (
          lastVerse.top >= bounds.top - 1 && firstChorus.bottom <= bounds.bottom
        );
      }),
      "Keep the last verse lyric and first chorus lyric visible during the chorus lead-in",
    );
    await chart.focus();
    await page.keyboard.press("PageDown");
    await page.clock.runFor(200);
    assert.equal(await button("Resume following").isVisible(), true);
    await button("Resume following").click();
    assert.ok(await button("Pause following").isVisible());
    await longMetadata();
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    const moments = page.getByRole("combobox", { name: "Review moment" });
    await moments.selectOption({ label: "Opening D5" });
    assert.equal(await bar(), "1");
    assert.equal(await page.locator(".chord.sounding").count(), 1);
    await moments.selectOption({ label: "A5 before bar 13" });
    assert.equal(await bar(), "12");
    assert.equal(await stage.getAttribute("data-beat"), "4");
    assert.equal(await page.locator(".chord.sounding").textContent(), "A5");
    const top = await chart.evaluate((pane) => pane.scrollTop);
    const sheetState = () =>
      stage.evaluate((p) => ({
        bar: p.dataset.position,
        lyric: document.querySelector(".lyric.current")?.querySelector(".word")
          ?.textContent,
        top: document.querySelector("#chart").scrollTop,
        following: document.querySelector("#follow").textContent,
        time: performance.now(),
        width: document.querySelector("#chart").clientWidth,
        height: document.querySelector("#chart").clientHeight,
      }));
    const beforeDownbeat = await sheetState();
    await page.locator("#play").evaluate((b) => b.click());
    await page.clock.runFor(100);
    await page.locator("#play").evaluate((b) => b.click());
    assert.equal(await bar(), "13");
    assert.equal(
      await chart.evaluate((pane) => pane.scrollTop),
      top,
      "A downbeat alone does not scroll the sheet: " +
        JSON.stringify([beforeDownbeat, await sheetState()]),
    );
    await page.evaluate(() => {
      const p = document.querySelector("#player");
      document.querySelector("#play").click();
      const before = Number(p.dataset.position);
      document.querySelector("#tablet").click();
      document.querySelector("#phone").click();
      if (
        !p.classList.contains("playing") ||
        Number(p.dataset.position) < before
      )
        throw new Error("Switching views interrupted playback");
    });
    await page.clock.runFor(600);
    await page.locator("#play").evaluate((b) => b.click());
    assert.ok(Number(await stage.getAttribute("data-position")) > 12.3);
    await moments.selectOption({ label: "Verse 1 → Chorus 1" });
    assert.equal(await bar(), "18");
    await button("Play").click();
    await page.clock.runFor(650);
    await button("Pause").click();
    assert.equal(await bar(), "19");
    await moments.selectOption({ label: "Opening D5" });
    await page.evaluate(() => {
      for (let bar = 2; bar <= 144; bar++) {
        document.querySelector("#next").click();
        const shown = document.querySelector("#player").dataset.bar;
        if (Number(shown) !== bar)
          throw new Error("Next bar expected " + bar + ", got " + shown);
      }
      document.querySelector("#next").click();
    });
    assert.ok(await button("Next bar").isDisabled());
    assert.equal(await page.locator("#state").textContent(), "Ended");
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
    console.log(
      width +
        "px: timing, layout, follow, section preview, jump and offline checks passed",
    );
    await page.close();
  }
} finally {
  await browser.close();
}
