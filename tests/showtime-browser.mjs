import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, writeFileSync, unlinkSync, rmdirSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "../frontend/node_modules/vite/dist/node/index.js";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const frontend = fileURLToPath(new URL("../frontend/", import.meta.url));
const fixture = mkdtempSync(join(frontend, "showtime-fixture-"));
const name = fixture.slice(frontend.length);
const artifacts = fileURLToPath(new URL("../artifacts/xrsm-89/showtime-browser/", import.meta.url));

const fixtureSource = `import React, { useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Showtime } from '../src/Showtime';
import '../src/tokens.css'; import '../src/style.css'; import '../src/songs.css'; import '../src/appearance.css';

const texts = ['The current lyric is clear', 'Here comes the next line', 'And another line follows', 'The fourth row', 'The fifth row', 'The final row'];
const verse = {
  id: 'verse', name: 'Verse', bars: 8,
  lyrics: texts.map((text, index) => index ? { text, start_bar: index + 1, start_beat: 1 } : { text, repair_position: { start: .25, end: .5 } }),
  chords: [{ chord: 'Am', bar: 1, beat: 1, timing_basis: 'estimated' }, { chord: 'C', bar: 1, beat: 2.5 }, { chord: 'G', bar: 2, beat: 1 }],
};
const solo = { id: 'solo', name: 'Solo', bars: 2, lyrics: [],
  chords: [{ chord: 'Em', bar: 1, beat: 1 }, { chord: 'A', repair_position: { start: .5, end: .875 }, timing_basis: 'estimated' }, { chord: 'D', bar: 2, beat: 1 }, { chord: 'E5' }],
};
const ending = { id: 'unmapped', name: 'Unmapped ending', bars: null, lyrics: [{ text: 'Still readable without a bar map' }] };
const song = { id: 'fixture', title: 'Showtime · performance check', bpm: 120, meter: '4/4', pulse: 'written', arrangement: { sections: [verse, solo, ending], cues: [] } };
const makePosition = (bar, beat = 1, fraction = 0) => {
  const section = bar > 8 ? solo : verse;
  return { phase: 'song', song_bar: bar, section_bar: bar > 8 ? bar - 8 : bar, section_id: section.id, section_name: section.name,
    section_bars: section.bars, beat, beat_fraction: fraction, beats: 4, bpm: 120, meter: '4/4', total_bars: 10, upcoming: section === verse ? solo.name : '' };
};
let position = makePosition(1, 2);
const feed = { read: () => position };
window.advance = (...args) => { position = makePosition(...args); };
window.count = (bar, beat) => {
  position = { ...makePosition(1, beat), phase: 'count-in', count_in_bar: bar, count_in_bars: 2, song_bar: 0 };
};
window.queue = () => { window.queued = true; song.arrangement.sections.pop(); position = null; };
window.stale = () => { position = null; };
window.untimed = () => { verse.lyrics = texts.map(text => ({ text })); };
window.long = () => { verse.lyrics[0].text = 'Long words '.repeat(150); };
window.chorus = () => {
  solo.name = 'Chorus';
  solo.lyrics = [{ text: 'First chorus line', start_bar: 9, start_beat: 2 }, { text: 'Second chorus line', start_bar: 10, start_beat: 1 }];
};
const word = (text, start, end) => ({ text, start_seconds: start * 2, end_seconds: end * 2, start, end });
window.pickup = () => {
  window.chorus();
  solo.lyrics[0] = { text: 'Early chorus', repair_position: { start: -.3, end: .4 },
    word_timings: [word('Early', -.3, .1), word('chorus', .1, .4)] };
  verse.chords.push({ chord: 'A5', repair_position: { start: 7.8, end: 8 } });
};
window.wordChart = () => {
  verse.lyrics = [
    { text: "“DON’T go-go, slowly!”", repair_position: { start: .25, end: 1.5 },
      word_timings: [word("don't", .25, .5), word('go', .5, .625), word('go', .75, 1), word('slowly', 1, 1.5)] },
    { text: 'One more time around this garden tonight.', repair_position: { start: 2.25, end: 4 },
      word_timings: ['one','more','time','around','this','garden','tonight'].map((text, i) => word(text, 2.25 + i * .25, 2.5 + i * .25)) },
    { text: 'Edited lyric', repair_position: { start: 5, end: 6 }, word_timings: [word('old', 5, 5.5), word('lyric', 5.5, 6)] },
  ];
  verse.chords = [['Intro',0], ['Dm',.25], ['F',.375], ['Rest',.625], ['C',.75], ['Interlude',1.75], ['G',3.75], ['Legacy',5.5], ['Tail',6.25]]
    .map(([chord,start]) => ({ chord, repair_position: { start, end: null }, timing_basis: 'transcription' }));
};
function App() {
  const [open, setOpen] = useState(false);
  const [started, setStarted] = useState(false);
  window.startQueued = () => setStarted(true);
  return <><button onClick={() => setOpen(true)}>Enter</button>
    {open && <Showtime song={song} feed={feed} runId={!window.queued || started ? "fixture" : undefined} leadInBars={window.queued ? 2 : undefined}
      bypassSectionBpm={false} connectionError={false} completed={false}
      controls={<button>Stop</button>} onExit={() => setOpen(false)}/>}</>;
}
createRoot(document.getElementById('root')).render(<App/>);`;

let server, browser;
try {
  mkdirSync(artifacts, { recursive: true });
  writeFileSync(join(fixture, "fixture.tsx"), fixtureSource);
  writeFileSync(join(fixture, "index.html"), '<!DOCTYPE html><meta name="viewport" content="width=device-width, initial-scale=1"><div id="root"></div><script type="module" src="./fixture.tsx"></script>');
  server = await createServer({
    configFile: false, root: frontend, base: "/", cacheDir: join(artifacts, "vite-cache"),
    optimizeDeps: { include: ["react", "react-dom/client", "react-dom", "react/jsx-runtime", "react/jsx-dev-runtime"] },
    server: { port: 0, host: "127.0.0.1", hmr: false, watch: null },
  });
  await server.listen();
  const url = `http://127.0.0.1:${server.httpServer.address().port}/${name}/`;
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH });
  const page = await browser.newPage();
  page.setDefaultTimeout(5500);
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  const reading = page.getByRole("main", { name: "Playback chart" });
  const rows = reading.locator(".playback-line");
  const button = name => page.getByRole("button", { name, exact: true });
  const line = id => reading.locator(`[data-line-id="${id}"]`);
  const chord = id => reading.locator(`[data-chord-id="${id}"]`);
  const activeLine = id => line(id).and(page.locator('[aria-current="true"]')).waitFor();
  const activeChord = id => chord(id).and(page.locator('[aria-current="true"]')).waitFor();
  const advance = (bar, beat = 1, fraction = 0) => page.evaluate(args => window.advance(...args), [bar, beat, fraction]);
  async function open(scenario) {
    await page.goto(url);
    if (scenario) await page.evaluate(name => window[name](), scenario);
    await button("Enter").click();
    await reading.waitFor();
    await page.evaluate(() => document.fonts.ready);
  }
  const scrollTop = () => reading.evaluate(pane => pane.scrollTop);
  const visibleInChart = row => row.evaluate(element => {
    const box = element.getBoundingClientRect();
    const pane = element.closest("main").getBoundingClientRect();
    return box.top >= pane.top - 1 && box.bottom <= pane.bottom + 1;
  });
  await open("queue");
  await page.locator(".playback-section-meta").getByText("Verse", { exact: true }).waitFor();
  await page.locator(".playback-section-meta").getByText("120 BPM").waitFor();
  assert.equal(await reading.locator(".playback-chord[aria-current=true]").count(), 0);
  const lead = page.getByRole("progressbar", { name: "Lead-in" });
  assert.equal(await lead.getAttribute("aria-valuemax"), "8");
  assert.equal(await lead.getAttribute("aria-valuenow"), "0");
  await page.evaluate(() => window.startQueued());
  await reading.waitFor();
  for (const [bar, beat, remaining] of [[1, 1, 8], [2, 3, 2], [2, 4, 1]]) {
    await page.evaluate(([bar, beat]) => window.count(bar, beat), [bar, beat]);
    await page.getByText(remaining + (remaining === 1 ? " click" : " clicks") + " to bar 1", {exact:true}).waitFor();
    assert.equal(await lead.getAttribute("aria-valuenow"), String(8 - remaining + 1));
    assert.equal(await reading.isVisible(), true);
  }
  await advance(1);
  await page.getByText("Bar 1 of 10", {exact:true}).waitFor();
  assert.equal(await lead.getAttribute("aria-valuenow"), "8");
  await reading.getByText("Bars 1–8", {exact:true}).waitFor();
  for (const [width, height] of [[1440, 900], [1024, 768], [768, 1024], [844, 390], [390, 740]]) {
    await page.setViewportSize({ width, height });
    await open();
    await activeLine("verse:0");
    await activeChord("verse:chord:0");
    assert.deepEqual(await reading.getByRole("heading").allTextContents(), ["VerseBars 1–8", "SoloBars 9–10", "Unmapped ending"]);
    assert.deepEqual(await line("unmapped:0").locator(".playback-word").allTextContents(), ["Still", "readable", "without", "a", "bar", "map"]);
    assert.ok(await visibleInChart(line("verse:1")), "Upcoming lyric is readable");
    assert.ok(await reading.evaluate(el => el.scrollWidth <= el.clientWidth + 1));
    assert.ok(await page.evaluate(() => {
      const footer = document.querySelector(".playback-footer").getBoundingClientRect();
      return footer.bottom <= innerHeight + 1 && footer.top >= 0 && document.documentElement.scrollHeight <= innerHeight;
    }), "Footer controls fit the viewport");
    await page.screenshot({ path: join(artifacts, `${width}x${height}.png`) });
  }
  const firstLineChords = line("verse:0").locator(".playback-chord");
  assert.deepEqual(await firstLineChords.allTextContents(), ["Am", "C"]);
  assert.match(await firstLineChords.first().getAttribute("title"), /Estimated timing.*within this lyric line/);
  assert.equal(await firstLineChords.last().getAttribute("data-anchor"), "line");
  const chordXs = await firstLineChords.evaluateAll(nodes => nodes.map(n => n.offsetLeft));
  assert.ok(chordXs[1] > chordXs[0] + 10);
  assert.ok(await line("verse:2").locator(".playback-word").evaluateAll(words =>
    words.every(w => getComputedStyle(w).paddingTop === "0px")), "Plain lyrics do not reserve a chord lane");
  await advance(1, 2, .5);
  await activeChord("verse:chord:1");
  await activeLine("verse:0");
  await advance(1, 3);
  await page.waitForFunction(() => !document.querySelector(".playback-line[aria-current]"));
  await advance(1);
  await activeChord("verse:chord:0");
  assert.equal(await rows.and(page.locator("[aria-current]")).count(), 0);
  await advance(2);
  await activeLine("verse:1");
  await activeChord("verse:chord:2");
  assert.ok(await visibleInChart(line("verse:0")), "One past line remains on screen");

  await button("Enter fullscreen").click();
  await button("Return to browser window").waitFor();
  assert.ok(await page.evaluate(() => document.fullscreenElement?.matches(".showtime-stage")));
  await activeLine("verse:1");
  await button("Return to browser window").click();
  await button("Enter fullscreen").waitFor();
  await button("Enter fullscreen").click();
  await button("Return to browser window").waitFor();
  await page.keyboard.press("Escape");
  await button("Enter fullscreen").waitFor();
  await activeLine("verse:1");

  await reading.focus();
  await page.keyboard.press("End");
  await button("Resume following").waitFor();
  const browsed = await scrollTop();
  await advance(4);
  await activeLine("verse:3");
  assert.equal(await scrollTop(), browsed, "Playback advances without taking over manual reading");
  await button("Resume following").click();
  await button("Pause following").waitFor();
  assert.ok(await visibleInChart(line("verse:3")));
  await page.evaluate(() => window.stale());
  await page.locator(".showtime-notice").getByText("Timing updates lost — holding last position").waitFor();
  await activeLine("verse:3");

  await advance(9);
  await activeChord("solo:chord:0");
  const sequence = reading.getByRole("group", { name: "Instrumental progression" });
  assert.deepEqual(await sequence.locator(".playback-chord").allTextContents(), ["Em", "A", "D", "E5Untimed"]);
  assert.equal(await sequence.getByText("Untimed", { exact: true }).count(), 1);
  const countdown = reading.getByRole("progressbar", { name: "Current chord time remaining" });
  const atRemaining = value => page.waitForFunction(expected => document.querySelector(".playback-chord-duration")?.value === expected, value);
  await atRemaining(1);
  await advance(9, 1, .5);
  await atRemaining(.75);
  await page.evaluate(() => window.stale());
  await page.locator(".showtime-notice").getByText("Timing updates lost — holding last position").waitFor();
  assert.equal(await countdown.evaluate(element => element.value), .75);
  await advance(9, 3);
  await activeChord("solo:chord:1");
  await atRemaining(1);
  await advance(9, 4, .5);
  await atRemaining(0);
  assert.equal(await reading.locator(".playback-chord[aria-current]").count(), 0);
  await advance(10, 3);
  await activeChord("solo:chord:2");
  await atRemaining(.5);
  await advance(10);
  await atRemaining(1);
  await page.keyboard.press("Escape");
  assert.equal(await page.getByRole("dialog", { name: "Showtime" }).count(), 0);
  assert.ok(await button("Enter").evaluate(el => el === document.activeElement));

  await open("untimed");
  await page.locator(".showtime-lyric-note").getByText(/Line timing unavailable/).waitFor();
  assert.equal(await rows.and(page.locator("[aria-current]")).count(), 0);
  assert.equal(await rows.locator(".playback-chord").count(), 0);
  await open("long");
  await advance(6);
  await activeLine("verse:5");
  assert.ok(await visibleInChart(line("verse:5")));
  assert.ok(await scrollTop() > 0);
  await button("Enter fullscreen").click();
  await button("Return to browser window").waitFor();
  await button("Exit Showtime").click();
  await page.waitForFunction(() => !document.fullscreenElement);

  await open("chorus");
  await advance(8, 4);
  await activeLine("verse:5");
  assert.ok(await visibleInChart(line("solo:0")), "First chorus line already visible before the section boundary");
  await advance(9);
  await page.waitForFunction(() => !document.querySelector(".playback-line[aria-current]"));
  assert.ok(await visibleInChart(line("verse:5")));
  assert.ok(await visibleInChart(line("solo:0")));
  await advance(9, 2);
  await activeLine("solo:0");
  assert.ok(await visibleInChart(line("verse:5")), "Last verse line remains visible at the chorus entrance");
  await open("pickup");
  await advance(8, 4, .6);
  await activeLine("solo:0");
  await activeChord("verse:chord:3");
  assert.equal(await chord("verse:chord:3").count(), 1);
  assert.equal(await line("solo:0").locator('[data-chord-id="verse:chord:3"]').getAttribute("data-anchor"), "word",
    "A pickup uses its saved word even when the event belongs to the previous section");
  const pickupScroll = await scrollTop();
  await advance(9);
  await activeChord("solo:chord:0");
  await activeLine("solo:0");
  assert.equal(await scrollTop(), pickupScroll, "The section downbeat alone does not move the sheet");

  await page.addInitScript(() => Object.defineProperty(document, "fullscreenEnabled", { value: false }));
  await page.setViewportSize({ width: 320, height: 720 });
  await open("wordChart");
  assert.equal(await button("Enter fullscreen").count(), 0);
  assert.equal(await page.getByRole("dialog", { name: "Showtime" }).evaluate(el => el.clientHeight), await page.evaluate(() => innerHeight));
  const first = line("verse:0");
  assert.deepEqual(await first.locator(".playback-word").allTextContents(), ["“DON’T", "go-", "go,", "slowly!”"]);
  assert.deepEqual(await first.locator(".playback-chord").evaluateAll(labels => labels.map(el => [el.textContent, el.dataset.anchor, el.dataset.word])), [
    ["Intro", "before", "0"], ["Dm", "word", "0"], ["F", "word", "0"], ["Rest", "before", "2"], ["C", "word", "2"],
  ]);
  assert.equal(await chord("verse:chord:0").count(), 1, "Only one label for the opening event");
  assert.equal(await chord("verse:chord:5").getAttribute("data-anchor"), "before");
  assert.equal(await chord("verse:chord:6").getAttribute("data-word"), "6");
  assert.equal(await chord("verse:chord:7").getAttribute("data-anchor"), "line", "Mismatched legacy word evidence falls back to a line estimate");
  assert.equal(await chord("verse:chord:8").getAttribute("data-anchor"), "tail");
  const positions = () => first.locator(".playback-word").evaluateAll(words => words.map(w => [w.offsetLeft, w.offsetTop, w.offsetWidth]));
  const before = await positions();
  await first.locator(".playback-chord").evaluateAll(labels => labels.forEach(el => el.hidden = true));
  assert.deepEqual(await positions(), before, "Chord labels leave natural lyric spacing intact");
  await first.locator(".playback-chord").evaluateAll(labels => labels.forEach(el => el.hidden = false));
  const wordGeometry = await first.evaluate(row => {
    const word = row.querySelector(".playback-word");
    const range = document.createRange();
    range.selectNodeContents(word);
    const lyric = range.getBoundingClientRect();
    return [...row.querySelectorAll('[data-anchor="word"][data-word="0"]')].map(chord => {
      const box = chord.getBoundingClientRect(), style = getComputedStyle(chord);
      return [Math.abs(box.left - lyric.left) < 1, box.bottom <= lyric.top + 1, style.borderWidth, style.padding, box.top, box.bottom];
    });
  });
  assert.ok(wordGeometry.every(g => g[0] && g[1] && g[2] === "0px" && g[3] === "0px"));
  assert.ok(wordGeometry[0][5] <= wordGeometry[1][4], "Coincident chords have separate lanes");
  assert.ok(await line("verse:1").evaluate(row => row.querySelectorAll(".playback-word")[6].offsetTop > row.querySelector(".playback-word").offsetTop), "Long lyrics wrap on phone");
  for (const [bar, beat, fraction, index] of [[1, 2, .499, 1], [1, 2, .5, 2], [1, 3, .5, 3], [1, 4, 0, 4], [2, 4, 0, 5]]) {
    await advance(bar, beat, fraction);
    await activeChord("verse:chord:" + index);
    assert.deepEqual(await positions(), before, "Chord highlighting leaves the words in place");
  }
  assert.equal(await rows.and(page.locator("[aria-current]")).count(), 0);
  await reading.hover();
  await page.mouse.wheel(0, 130);
  await button("Resume following").waitFor();
  await page.setViewportSize({ width: 1024, height: 768 });
  await button("Resume following").click();
  await button("Pause following").waitFor();
  assert.ok(await reading.evaluate(el => el.scrollWidth <= el.clientWidth + 1));
  const daylight = await reading.evaluate(chart => {
    document.documentElement.dataset.appearance = "daylight";
    const luminance = rgb => {
      const [r, g, b] = rgb.match(/[\d.]+/g).map(Number).map(c => {
        c /= 255;
        return c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4;
      });
      return r * .2126 + g * .7152 + b * .0722;
    };
    const background = luminance(getComputedStyle(chart).backgroundColor);
    const samples = chart.querySelectorAll(".playback-line, .playback-chord, .playback-section-label small");
    return {
      background,
      contrast: [...samples].map(el => (background + .05) / (luminance(getComputedStyle(el).color) + .05)),
    };
  });
  assert.ok(daylight.background > .7 && daylight.contrast.every(ratio => ratio >= 4.5), "Lyrics and chord labels stay readable in daylight");
  assert.deepEqual(errors, []);
  console.log("Showtime browser checks passed at five sizes, with narrow-phone word wrapping, fractional changes, forward follow, manual scroll, instrumental countdown, fullscreen, untimed charts and stale hold.");
} finally {
  await browser?.close();
  await server?.close();
  unlinkSync(join(fixture, "fixture.tsx"));
  unlinkSync(join(fixture, "index.html"));
  rmdirSync(fixture);
}
