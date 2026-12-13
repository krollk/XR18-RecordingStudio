import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { preview } from "../frontend/node_modules/vite/dist/node/index.js";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const vite = await preview({
  root: fileURLToPath(new URL("../frontend/", import.meta.url)),
  preview: { host: "127.0.0.1", port: 0, proxy: {} },
});
let browser;
try {
  const [origin] = vite.resolvedUrls.local;
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
  const page = await browser.newPage({ viewport: {width:390, height:844}, hasTouch:true });
  page.setDefaultTimeout(5000);
  const errors = [], actions = [];
  page.on("pageerror", e => { errors.push(e.message); console.error(e.message); });
  const status = {
    state:"idle", engine_online:true, sample_rate:48000, free_bytes:1e11,
    engine:{mode:"idle", meters:[], seconds:0, xruns:0}, routing:{mode:"live"},
    mixer:{channels:[]}, console:{state:"online"}, soundcheck:{active:false}, sharing:{}, render:{state:"idle"},
  };
  const frame = { ...status, appliance: {
    links: [{interface:"eth0",carrier:true}], network:[{interface:"eth0",address:"192.0.2.5"}]},
    console:{device:"Test desk",state:"online",last_read_age_ms:1200,retry_seconds:0} };
  const sockets = [];
  await page.routeWebSocket("**/ws**", ws => {
    sockets.push(ws);
    ws.onMessage(msg => { if (JSON.parse(msg).command) actions.push(msg); });
    ws.send(JSON.stringify(frame));
  });
  await page.route("**/api/**", route => route.fulfill({json:{sessions:[],takes:[]}}));
  await page.goto(origin + "#/library");
  const system = page.getByRole("button",{name:/System status/});
  await system.click();
  await page.getByText("eth0 · connected", {exact:true}).waitFor();
  await page.getByText("eth0 · 192.0.2.5", {exact:true}).waitFor();
  await page.getByText("Test desk · 1.2 s ago", {exact:true}).waitFor();
  await page.getByText("Reconnecting — transport continues on the Pi").waitFor();
  await page.waitForTimeout(1800);
  assert.ok(sockets.length >= 2, "an open socket without status expires");
  await page.getByText("Test desk · 1.2 s ago",{exact:true}).waitFor();
  await page.keyboard.press("Escape");
  const recording = {...frame,state:"recording",active:{session:"Test",take:"001",
    channels:[{input:1,name:"Signal"}]},free_bytes:48000*3*60*85+10000,reserve_bytes:10000,
    engine:{...frame.engine,mode:"recording",capture_queue_high_water_blocks:97,
      capture_queue_capacity_blocks:128, capture_sync_max_ms:510}};
  sockets.at(-1).send(JSON.stringify(recording));
  await page.goto(origin + "#/record");
  await page.getByText(/Recording under pressure/).first().waitFor();
  await page.getByText("About 85 min left after reserve").waitFor();
  await page.getByText(/Peak queue 97\/128 blocks/).waitFor();
  sockets.at(-1).send(JSON.stringify({...frame,appliance:{...frame.appliance,
    available:true,current:"candidate",previous:"known-good",activation_pending:true,
    releases:[{id:"known-good",label:"Rollback"}],job:{state:"failed"}}}));
  await page.goto(origin+"#/setup?section=system");
  await page.getByText("Rollback pending", {exact:true}).waitFor();
  assert.ok(await page.getByRole("combobox",{name:/Prepared release/}).isDisabled());
  assert.ok(await page.getByRole("button",{name:/Install update/}).isDisabled());
  assert.ok(await page.getByRole("button",{name:/Roll back/}).isEnabled());
  assert.deepEqual(actions, []);
  assert.deepEqual(errors, []);
  console.log("LAN facts, stale-status expiry and fresh socket without replay passed");
} finally {
  await browser?.close();
  await vite.close();
}
