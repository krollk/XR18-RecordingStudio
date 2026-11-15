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
const section={id:'verse',name:'Verse',bars:8,lyrics:[{text:'The current lyric is clear',repair_position:{start:.25,end:.5}},{text:'Here comes the next line',start_bar:2,start_beat:1},{text:'And another line follows',start_bar:3,start_beat:1}],chords:[{chord:'Am',bar:1,beat:1,timing_basis:'estimated'},{chord:'G',bar:2,beat:1,timing_basis:'transcription'}]};
const song={id:'fixture',title:'Showtime · performance check',bpm:120,meter:'4/4',pulse:'written',arrangement:{sections:[section],cues:[]}};
let position={phase:'song',song_bar:1,section_bar:1,section_id:'verse',section_name:'Verse',section_bars:8,beat:2,beats:4,bpm:120,total_bars:8,upcoming:'Chorus'};
const feed={read:()=>position,readDelayed:()=>position};
function App(){const[open,setOpen]=useState(false),[version,setVersion]=useState(0);window.advance=(bar,beat=1)=>{position={...position,song_bar:bar,section_bar:bar,beat};};window.stale=()=>{position=null;};window.untimed=()=>{section.lyrics=section.lyrics.map(l=>({text:l.text}));setVersion(v=>v+1);};window.long=()=>{section.lyrics[0].text='Long words '.repeat(150);setVersion(v=>v+1);};return <><button onClick={()=>setOpen(true)}>Enter</button>{open&&<Showtime key={version} song={{...song}} feed={feed} runId="fixture" offsetMs={0} bypassSectionBpm={false} connectionError={false} completed={false} controls={<button>Stop</button>} onExit={()=>setOpen(false)}/>}</>};createRoot(document.getElementById('root')).render(<App/>);`,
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
    await page.locator(".showtime-current").waitFor();
    assert.equal(
      await page.locator(".showtime-current p").textContent(),
      "The current lyric is clear",
    );
    assert.equal(
      await page.evaluate(
        () =>
          parseFloat(
            getComputedStyle(document.querySelector(".showtime-current p"))
              .fontSize,
          ) >
          parseFloat(
            getComputedStyle(document.querySelector(".showtime-line-chords"))
              .fontSize,
          ),
      ),
      true,
    );
    assert.equal(
      await page.evaluate(
        () => document.documentElement.scrollHeight <= innerHeight,
      ),
      true,
    );
    assert.equal(
      await page
        .locator(".showtime-controls")
        .evaluate((el) => el.getBoundingClientRect().bottom <= innerHeight),
      true,
    );
    await page.screenshot({
      path: new URL(
        "../artifacts/xrsm-6/" + width + "x" + height + ".png",
        import.meta.url,
      ).pathname.replace(/^\/([A-Z]:)/, "$1"),
    });
  }
  console.log("viewports passed");
  const currentLine = page.locator(".showtime-current p");
  const upcomingLine = page.locator(".showtime-upcoming").first();
  assert.equal(await currentLine.getAttribute("aria-current"), "true");
  // Jump into the gap at the first lyric's exclusive end.
  await page.evaluate(() => window.advance(1, 3));
  await page.waitForFunction(() =>
    document.querySelector(".showtime-timing")?.textContent.includes("Beat 3"),
  );
  assert.equal(await currentLine.textContent(), "The current lyric is clear");
  assert.equal(await currentLine.getAttribute("aria-current"), null);
  assert.equal(await upcomingLine.textContent(), "Here comes the next line");
  assert.equal(await upcomingLine.isVisible(), true);
  // A seek before the first onset still shows the lyric as a preview.
  await page.evaluate(() => window.advance(1));
  await page.waitForFunction(() =>
    document.querySelector(".showtime-timing")?.textContent.includes("Beat 1"),
  );
  assert.equal(await currentLine.textContent(), "The current lyric is clear");
  assert.equal(await currentLine.getAttribute("aria-current"), null);
  await page.evaluate(() => window.advance(2));
  await page.waitForFunction(
    () =>
      document.querySelector(".showtime-current p")?.textContent ===
      "Here comes the next line",
  );
  assert.equal(await currentLine.getAttribute("aria-current"), "true");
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
  assert.equal(
    await page.evaluate(() => document.fullscreenElement?.className),
    "showtime-stage",
  );
  assert.equal(await currentLine.textContent(), "Here comes the next line");
  await returnToWindow.click();
  await enterFullscreen.waitFor();
  assert.equal(await page.evaluate(() => document.fullscreenElement), null);
  assert.equal(await currentLine.getAttribute("aria-current"), "true");
  await enterFullscreen.click();
  await returnToWindow.waitFor();
  await page.keyboard.press("Escape");
  await enterFullscreen.waitFor();
  assert.equal(await currentLine.textContent(), "Here comes the next line");
  await page.getByText("Browse lyrics", { exact: true }).click();
  assert.equal(
    await page.getByText("Resume auto-scroll", { exact: true }).count(),
    1,
  );
  await page.evaluate(() => window.advance(3));
  await page.getByText("Resume following", { exact: true }).click();
  await page.waitForFunction(
    () =>
      document.querySelector(".showtime-current p")?.textContent ===
      "And another line follows",
  );
  console.log("browse passed");
  await page.evaluate(() => window.stale());
  await page
    .getByText("Timing updates lost — holding last position", { exact: true })
    .waitFor();
  assert.equal(
    await page.locator(".showtime-current p").textContent(),
    "And another line follows",
  );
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
    .locator(".showtime-controls")
    .getByText("Line timing unavailable", { exact: true })
    .waitFor();
  const reading = page.locator(".showtime-reading");
  assert.equal(
    await reading
      .getByText("The current lyric is clear", { exact: true })
      .isVisible(),
    true,
  );
  assert.equal(await reading.getByRole("heading").count(), 0);
  assert.equal(await reading.locator("small").count(), 0);
  console.log("next scenario");
  await page.reload();
  await page.getByText("Enter", { exact: true }).click();
  await page.evaluate(() => window.long());
  await page.waitForTimeout(300);
  assert.equal(
    await page.locator(".showtime-reading").getAttribute("data-fit"),
    "3",
  );
  assert.equal(
    await page
      .locator(".showtime-controls")
      .evaluate((el) => el.getBoundingClientRect().bottom <= innerHeight),
    true,
  );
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
  console.log(
    "Showtime browser checks passed: four viewports, fullscreen toggle and fallback, lyric previews and timed gaps, progression, browse/resume, stale hold, Escape/focus, untimed footer, long content.",
  );
} finally {
  await browser?.close();
  await server?.close();
  unlinkSync(fixture);
  unlinkSync(html);
}
