import assert from "node:assert/strict";
import { writeFileSync, unlinkSync, mkdirSync } from "node:fs";
import { createServer } from "../frontend/node_modules/vite/dist/node/index.js";
const { chromium } = await import(
  process.env.PLAYWRIGHT_MODULE || "playwright"
);
const fixture = new URL("../frontend/showtime.fixture.tsx", import.meta.url);
const html = new URL("../frontend/showtime.fixture.html", import.meta.url);
writeFileSync(
  fixture,
  `import React,{useState} from 'react';import{createRoot}from'react-dom/client';import{Showtime}from'./src/Showtime';import './src/tokens.css';import './src/style.css';import './src/songs.css';
const section={id:'verse',name:'Verse',bars:8,lyrics:[{text:'The current lyric is clear',repair_position:{start:.25,end:.5}},{text:'Here comes the next line',start_bar:2,start_beat:1},{text:'And another line follows',start_bar:3,start_beat:1},...['The fourth row','The fifth row','The final row'].map((text,index)=>({text,start_bar:4+index,start_beat:1}))],chords:[{chord:'Am',bar:1,beat:1,timing_basis:'estimated'},{chord:'C',bar:1,beat:2.5,timing_basis:'transcription'},{chord:'G',bar:2,beat:1,timing_basis:'transcription'}]};
const solo={id:'solo',name:'Solo',bars:2,lyrics:[],chords:[{chord:'Em',bar:1,beat:1,timing_basis:'transcription'},{chord:'A',repair_position:{start:.5,end:.875},timing_basis:'estimated'},{chord:'D',bar:2,beat:1,timing_basis:'transcription'},{chord:'E5',timing_basis:'estimated'}].map(chord=>({bar:null,beat:null,start_seconds:null,source_url:null,...chord}))};
const song={lyric_offset_ms:10000,id:'fixture',title:'Showtime · performance check',bpm:120,meter:'4/4',pulse:'written',arrangement:{sections:[section,solo],cues:[]}};
const firstPosition={phase:'song',song_bar:1,section_bar:1,section_id:'verse',section_name:'Verse',section_bars:8,beat:2,beats:4,bpm:120,total_bars:10,upcoming:'Solo'};
let position=firstPosition;
const feed={read:()=>position};
const word=(text,start,end)=>({text,start_seconds:start*2,end_seconds:end*2,start,end});
window.wordChart=()=>{
  section.lyrics=[
    {text:"“DON’T go-go, slowly!”",repair_position:{start:.25,end:1.5},
      word_timings:[word("don't",.25,.5),word('go',.5,.625),word('go',.75,1),word('slowly',1,1.5)]},
    {text:'One more time around this garden tonight.',repair_position:{start:2.25,end:4},
      word_timings:['one','more','time','around','this','garden','tonight'].map((text,i)=>word(text,2.25+i*.25,2.5+i*.25))},
    {text:'Edited lyric',repair_position:{start:5,end:6},word_timings:[word('old',5,5.5),word('lyric',5.5,6)]},
  ];
  section.chords=[['Intro',0],['Dm',.25],['F',.375],['Rest',.625],['C',.75],['Interlude',1.75],['G',3.75],['Legacy',5.5],['Tail',6.25]]
    .map(([chord,start])=>({chord,repair_position:{start,end:null},bar:null,beat:null,start_seconds:null,timing_basis:'transcription'}));
};
function App(){const[open,setOpen]=useState(false),[version,setVersion]=useState(0);window.advance=(bar,beat=1,fraction=0)=>{const current=bar>8?solo:section;position={...firstPosition,song_bar:bar,section_bar:bar>8?bar-8:bar,section_id:current.id,section_name:current.name,section_bars:current.bars,beat,beat_fraction:fraction};};window.stale=()=>{position=null;};window.untimed=()=>{section.lyrics=section.lyrics.map(l=>({text:l.text}));setVersion(v=>v+1);};window.long=()=>{section.lyrics[0].text='Long words '.repeat(150);setVersion(v=>v+1);};return <><button onClick={()=>setOpen(true)}>Enter</button>{open&&<Showtime key={version} song={{...song}} feed={feed} runId="fixture" bypassSectionBpm={false} connectionError={false} completed={false} controls={<button>Stop</button>} onExit={()=>setOpen(false)}/>}</>};createRoot(document.getElementById('root')).render(<App/>);`,
);
writeFileSync(
  html,
  '<html><div id="root"></div><script type="module" src="/showtime.fixture.tsx"></script></html>',
);
let server, browser;
try {
  server = await createServer({
    configFile: false,
    base: "/",
    cacheDir: "../artifacts/xrsm-6/vite-cache-" + Date.now(),
    optimizeDeps: {
      include: [
        "react",
        "react-dom/client",
        "react-dom",
        "react/jsx-runtime",
        "react/jsx-dev-runtime",
      ],
    },
    root: new URL("../frontend", import.meta.url).pathname.replace(
      /^\/([A-Z]:)/,
      "$1",
    ),
    server: { port: 5199, host: "127.0.0.1" },
  });
  await server.listen();
  browser = await chromium.launch({
    headless: true,
    executablePath: process.env.CHROMIUM_PATH,
  });
  const page = await browser.newPage();
  page.setDefaultTimeout(5000);
  page.setDefaultNavigationTimeout(20000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const reading = page.locator(".showtime-reading");
  const bottomAligned = () => page.locator('.showtime-controls').evaluate(footer => {
    const stage = footer.closest('.showtime-stage');
    return Math.abs(innerHeight - footer.getBoundingClientRect().bottom -
      parseFloat(getComputedStyle(stage).paddingBottom)) <= 1;
  });
  const rows = reading.locator(".showtime-lyric-row");
  const currentChord = reading.locator(
    '.showtime-chord-chip[aria-current="true"] strong',
  );
  const firstLineChords = reading
    .getByRole("group", { name: "Chords for this line" })
    .first();
  const currentLine = rows
    .and(page.locator('[aria-current="true"]'))
    .locator("span:last-child");
  const expectedLyrics = [
    "The current lyric is clear",
    "Here comes the next line",
    "And another line follows",
    "The fourth row",
    "The fifth row",
    "The final row",
  ];
  const readLyrics = () => rows.locator("span:last-child").allTextContents();
  const rowPositions = () =>
    rows.evaluateAll((elements) =>
      elements.map((element) => element.getBoundingClientRect().top),
    );
  mkdirSync(new URL("../artifacts/xrsm-6/", import.meta.url), {
    recursive: true,
  });
  for (const [width, height] of [
    [1440, 900],
    [1024, 768],
    [768, 1024],
    [844, 390],
  ]) {
    await page.setViewportSize({ width, height });
    await page.goto("http://127.0.0.1:5199/showtime.fixture.html");
    await page.getByText("Enter", { exact: true }).click();
    assert.equal(await currentLine.textContent(), "The current lyric is clear");
    assert.deepEqual(await readLyrics(), expectedLyrics);
    const lyricCentres = await rows.evaluateAll((elements) =>
      elements.map((element) => {
        const { left, width } = element.getBoundingClientRect();
        return left + width / 2;
      }),
    );
    assert.ok(
      lyricCentres.every((centre) => Math.abs(centre - width / 2) < 1),
      `Lyrics are centered in a ${width}px viewport`,
    );
    const { scrollHeight, clientHeight } = await reading.evaluate(
      (element) => ({
        scrollHeight: element.scrollHeight,
        clientHeight: element.clientHeight,
      }),
    );
    assert.ok(
      scrollHeight <= clientHeight,
      `${width}×${height}: section needs ${scrollHeight}px, reading area has ${clientHeight}px`,
    );
    assert.equal(
      await page.evaluate(
        () => document.documentElement.scrollHeight <= innerHeight,
      ),
      true,
    );
    assert.ok(await bottomAligned());
    await page.screenshot({
      path: new URL(
        "../artifacts/xrsm-6/" + width + "x" + height + ".png",
        import.meta.url,
      ).pathname.replace(/^\/([A-Z]:)/, "$1"),
    });
  }
  console.log("viewports passed");
  await page.evaluate(async () => {
    await document.fonts.ready;
  });
  const initialPositions = await rowPositions();
  assert.deepEqual(await firstLineChords.locator("strong").allTextContents(), [
    "Am",
    "C",
  ]);
  const left = await rows.evaluateAll((elements) =>
    elements.map((element) => element.getBoundingClientRect().left),
  );
  assert.notEqual(
    left[0],
    left.at(-1),
    "Different-length lines start at different positions",
  );
  const [first, later] = await firstLineChords
    .locator(".showtime-chord-chip")
    .evaluateAll((elements) =>
      elements.map((element) => element.getBoundingClientRect().toJSON()),
    );
  const lyricWidth = await rows
    .first()
    .evaluate((element) => element.getBoundingClientRect().width);
  assert.ok(
    Math.abs(first.left - left[0]) < 1,
    "The sounding chord at line start is left-aligned",
  );
  assert.ok(
    later.left - first.right > lyricWidth * 0.15,
    "A later chord is spaced along the lyric",
  );
  assert.ok(
    later.right <= left[0] + lyricWidth + 1,
    "Chord badges stay within the row",
  );
  const secondLineChord = await reading
    .getByRole("group", { name: "Chords for this line" })
    .nth(1)
    .locator(".showtime-chord-chip")
    .evaluate((element) => element.getBoundingClientRect().left);
  assert.ok(
    Math.abs(secondLineChord - left[1]) < 1,
    "Each chord row starts relative to its own lyric line",
  );
  assert.equal(await currentChord.textContent(), "Am");
  await page.evaluate(() => window.advance(1, 2, 0.5));
  await page.waitForFunction(
    () =>
      document.querySelector('.showtime-chord-chip[aria-current="true"] strong')
        ?.textContent === "C",
  );
  assert.equal(await currentLine.textContent(), expectedLyrics[0]);
  assert.deepEqual(await rowPositions(), initialPositions);
  assert.equal(
    await currentLine.evaluate((el) => getComputedStyle(el).fontWeight),
    "700",
  );
  assert.equal(
    await rows.nth(1).evaluate((el) => getComputedStyle(el).fontWeight),
    "400",
  );
  // Jump into the gap at the first lyric's exclusive end.
  await page.evaluate(() => window.advance(1, 3));
  await page.waitForFunction(() =>
    document.querySelector(".showtime-timing")?.textContent.includes("Beat 3"),
  );
  assert.deepEqual(await readLyrics(), expectedLyrics);
  assert.equal(await currentLine.count(), 0);
  assert.deepEqual(await rowPositions(), initialPositions);
  // A seek before the first onset still shows the lyric as a preview.
  await page.evaluate(() => window.advance(1));
  await page.waitForFunction(() =>
    document.querySelector(".showtime-timing")?.textContent.includes("Beat 1"),
  );
  assert.deepEqual(await readLyrics(), expectedLyrics);
  assert.equal(await currentLine.count(), 0);
  await page.evaluate(() => window.advance(2));
  await page.waitForFunction(
    () =>
      document.querySelector(
        '.showtime-lyric-row[aria-current="true"] span:last-child',
      )?.textContent === "Here comes the next line",
  );
  assert.deepEqual(await rowPositions(), initialPositions);
  assert.equal(
    await currentLine.evaluate((el) => getComputedStyle(el).fontWeight),
    "700",
  );
  assert.equal(
    await rows.first().evaluate((el) => getComputedStyle(el).fontWeight),
    "400",
  );
  const enterFullscreen = page.getByRole("button", {
    name: "Enter fullscreen",
  });
  const returnToWindow = page.getByRole("button", {
    name: "Return to browser window",
  });
  assert.equal(await page.evaluate(() => document.fullscreenElement), null);
  assert.equal(
    await page.locator(".showtime-heading").getByRole("button").count(),
    1,
  );
  await enterFullscreen.click();
  await returnToWindow.waitFor();
  assert.equal(await currentChord.textContent(), "G");
  assert.equal(
    await page.evaluate(() => document.fullscreenElement?.className),
    "showtime-stage",
  );
  assert.equal(
    await rows.first().evaluate((element) => {
      const { left, width } = element.getBoundingClientRect();
      return Math.abs(left + width / 2 - innerWidth / 2) < 1;
    }),
    true,
  );
  assert.equal(await currentLine.textContent(), "Here comes the next line");
  await returnToWindow.click();
  await enterFullscreen.waitFor();
  assert.equal(await page.evaluate(() => document.fullscreenElement), null);
  assert.equal(await currentLine.textContent(), "Here comes the next line");
  await enterFullscreen.click();
  await returnToWindow.waitFor();
  await page.keyboard.press("Escape");
  await enterFullscreen.waitFor();
  assert.equal(await currentLine.textContent(), "Here comes the next line");
  await page.getByText("Browse lyrics", { exact: true }).click();
  await page.getByText("Resume auto-scroll", { exact: true }).waitFor();
  await page.evaluate(() => window.advance(3));
  await page.getByText("Resume following", { exact: true }).click();
  await page.waitForFunction(
    () =>
      document.querySelector(
        '.showtime-lyric-row[aria-current="true"] span:last-child',
      )?.textContent === "And another line follows",
  );
  console.log("browse passed");
  await page.evaluate(() => window.stale());
  await page
    .getByText("Timing updates lost — holding last position", { exact: true })
    .waitFor();
  assert.equal(await currentLine.textContent(), "And another line follows");
  await page.evaluate(() => window.advance(9));
  const instrumental = page.getByRole("main", {
    name: "Instrumental progression",
  });
  const chordCountdown = instrumental.getByRole("progressbar", {
    name: "Current chord time remaining",
  });
  const waitForCountdown = (value) => page.waitForFunction(
    (expected) => document.querySelector(".showtime-instrumental progress")?.value === expected,
    value,
  );
  await chordCountdown.waitFor();
  assert.ok(await bottomAligned());
  assert.equal(
    await instrumental.locator(".showtime-instrumental").evaluate((element) => {
      const { left, width } = element.getBoundingClientRect();
      return Math.abs(left + width / 2 - innerWidth / 2) < 1;
    }),
    true,
  );
  assert.equal(await rows.count(), 0);
  assert.deepEqual(
    await instrumental.locator(".showtime-chord-chip strong").allTextContents(),
    ["Em", "A", "D", "E5"],
  );
  assert.equal(await currentChord.textContent(), "Em");
  await waitForCountdown(1);
  // Advance within a beat. The countdown should move before the next whole beat.
  await page.evaluate(() => window.advance(9, 1, 0.5));
  await waitForCountdown(0.75);
  await page.evaluate(() => window.stale());
  await page.getByText("Timing updates lost — holding last position", { exact: true }).waitFor();
  assert.equal(await chordCountdown.evaluate((bar) => bar.value), 0.75);
  await page.evaluate(() => window.advance(9, 3));
  await page.waitForFunction(
    () =>
      document.querySelector('.showtime-chord-chip[aria-current="true"] strong')
        ?.textContent === "A",
  );
  await waitForCountdown(1);
  assert.doesNotMatch(await instrumental.locator(".showtime-chord-sequence").textContent(), /Bar|Beat/);
  assert.equal(
    await instrumental.getByText("Untimed", { exact: true }).count(),
    1,
  );
  await page.evaluate(() => window.advance(9, 4, 0.5));
  await waitForCountdown(0);
  assert.equal(await currentChord.count(), 0);
  // Seek past the gap into the last chord, then back to its start.
  await page.evaluate(() => window.advance(10, 3));
  await waitForCountdown(0.5);
  assert.equal(await currentChord.textContent(), "D");
  await page.evaluate(() => window.advance(10));
  await page.waitForFunction(
    () =>
      document.querySelector('.showtime-chord-chip[aria-current="true"] strong')
        ?.textContent === "D",
  );
  await waitForCountdown(1);
  await page.keyboard.press("Escape");
  assert.equal(await page.locator(".showtime-stage").count(), 0);
  assert.equal(
    await page
      .getByText("Enter", { exact: true })
      .evaluate((el) => el === document.activeElement),
    true,
  );
  console.log("next scenario");
  await page.reload();
  await page.getByText("Enter", { exact: true }).click();
  await page.evaluate(() => window.untimed());
  await page
    .locator(".showtime-lyric-note")
    .getByText("Line timing unavailable", { exact: true })
    .waitFor();
  assert.deepEqual(await readLyrics(), expectedLyrics);
  assert.equal(await currentLine.count(), 0);
  assert.equal(await reading.getByRole("heading").count(), 0);
  assert.equal(await reading.locator(".showtime-chord-chip").count(), 0);
  assert.equal(
    await reading.getByRole("group", { name: "Chords for this line" }).count(),
    0,
  );
  console.log("next scenario");
  await page.reload();
  await page.getByText("Enter", { exact: true }).click();
  await page.evaluate(() => window.long());
  await reading.and(page.locator('[tabindex="0"]')).waitFor();
  assert.equal(await rows.count(), expectedLyrics.length);
  await page.evaluate(() => window.advance(6));
  await page.waitForFunction(
    () =>
      document.querySelector(
        '.showtime-lyric-row[aria-current="true"] span:last-child',
      )?.textContent === "The final row" &&
      document.querySelector(".showtime-reading")?.scrollTop > 0,
  );
  assert.equal(await currentLine.textContent(), "The final row");
  assert.equal(
    await currentLine.evaluate(
      (el) =>
        el.getBoundingClientRect().bottom <=
        el.closest("main").getBoundingClientRect().bottom + 1,
    ),
    true,
  );
  assert.ok(await bottomAligned());
  await enterFullscreen.click();
  await returnToWindow.waitFor();
  await page.getByRole("button", { name: "Exit Showtime" }).click();
  await page.waitForFunction(() => !document.fullscreenElement);
  assert.equal(await page.getByRole("dialog", { name: "Showtime" }).count(), 0);
  // A browser that blocks native fullscreen still gets the viewport-sized stage.
  await page.addInitScript(() => {
    Object.defineProperty(document, "fullscreenEnabled", { value: false });
  });
  await page.reload();
  await page.getByText("Enter", { exact: true }).click();
  assert.equal(await enterFullscreen.count(), 0);
  await currentLine.waitFor();
  assert.equal(
    await page
      .locator(".showtime-stage")
      .evaluate((stage) => stage.clientHeight),
    await page.evaluate(() => innerHeight),
  );
  assert.deepEqual(errors, []);
  await page.setViewportSize({ width: 320, height: 720 });
  await page.reload();
  await page.evaluate(() => window.wordChart());
  await page.getByText("Enter", { exact: true }).click();
  async function checkWordChart(container, expectWrap) {
    const words = container.locator(".lyric-word");
    assert.deepEqual(await words.locator(".lyric-word-text").allTextContents(), [
      "“DON’T", "go-", "go,", "slowly!”", "One", "more", "time", "around", "this", "garden", "tonight.",
    ]);
    const cells = container.locator(".lyric-word, .lyric-chord-gap");
    const labels = await cells.evaluateAll(elements => elements.map(cell => [
      cell.querySelector(".lyric-word-text")?.textContent ?? null,
      [...cell.querySelectorAll(".showtime-chord-chip strong")].map(badge => badge.textContent),
    ]).filter(([, badges]) => badges.length));
    assert.deepEqual(labels, [
      [null, ["Intro"]], ["“DON’T", ["Dm", "F"]], [null, ["Rest"]],
      ["go,", ["C"]], [null, ["Interlude"]], ["tonight.", ["G"]], [null, ["Tail"]],
    ]);
    const alignment = await words.evaluateAll(elements => elements.every(word => {
      const firstChord = word.querySelector(".showtime-chord-chip")?.getBoundingClientRect();
      const lyric = word.querySelector(".lyric-word-text").getBoundingClientRect();
      return !firstChord || (firstChord.bottom <= lyric.top + 1 && Math.abs(firstChord.left - lyric.left) < 1);
    }));
    assert.ok(alignment, "A badge stays above its word on wrapped rows");
    assert.ok(await container.evaluate(el => el.scrollWidth <= el.clientWidth + 1));
    if (expectWrap) {
      assert.ok(await words.nth(10).evaluate(word => word.getBoundingClientRect().top >
        word.parentElement.querySelector(".lyric-word").getBoundingClientRect().top),
        "The long line wraps at phone width");
    }
  }
  await checkWordChart(reading, true);
  const wordLocations = () => reading.locator(".lyric-word-text").evaluateAll(words =>
    words.map(word => { const {x, y} = word.getBoundingClientRect(); return [x, y]; }));
  const beforeChange = await wordLocations();
  await page.evaluate(() => window.advance(1, 2, .499));
  await reading.locator('.lyric-word .showtime-chord-chip[aria-current="true"]').getByText("Dm", {exact:true}).waitFor();
  await page.evaluate(() => window.advance(1, 2, .5));
  await reading.locator('.lyric-word .showtime-chord-chip[aria-current="true"]').getByText("F", {exact:true}).waitFor();
  assert.equal(await rows.and(page.locator('[aria-current="true"]')).count(), 1);
  assert.deepEqual(await wordLocations(), beforeChange, "A chord highlight keeps every word in place");
  await page.evaluate(() => window.advance(1, 3, .5));
  await reading.locator('.lyric-chord-gap .showtime-chord-chip[aria-current="true"]').getByText("Rest", {exact:true}).waitFor();
  await page.evaluate(() => window.advance(1, 4));
  await reading.locator('.lyric-word .showtime-chord-chip[aria-current="true"]').getByText("C", {exact:true}).waitFor();
  await page.evaluate(() => window.advance(2, 4));
  await reading.locator('.lyric-chord-gap .showtime-chord-chip[aria-current="true"]').getByText("Interlude", {exact:true}).waitFor();
  assert.equal(await rows.and(page.locator('[aria-current="true"]')).count(), 0);
  await page.getByText("Browse lyrics", { exact: true }).click();
  await checkWordChart(page.locator(".song-live-lyrics"), true);
  await page.setViewportSize({ width: 1024, height: 768 });
  await checkWordChart(page.locator(".song-live-lyrics"), false);
  await page.getByText("Resume following", { exact: true }).click();
  await checkWordChart(reading, false);
  assert.deepEqual(errors, []);
  console.log(
    "Showtime browser checks passed: word and rest placement, fractional chord changes, wrapping, legacy layouts, instrumental countdown, fullscreen, browse/resume, and stale hold.",
  );
} finally {
  await browser?.close();
  await server?.close();
  unlinkSync(fixture);
  unlinkSync(html);
}
