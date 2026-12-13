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
  let damaged = true;
  const key = "a".repeat(32);
  const listing = {profiles:[{name:"Test member",id:"b".repeat(32),revision:"1",mixes:[]}], pairings:[]};
  await page.route("**/api/**", route => route.fulfill({json:
    route.request().url().endsWith("/personal-mix/v1/manage")
      ? {...listing, unavailable:damaged ? [key] : []}
      : {sessions:[],takes:[]}}));
  await page.goto(origin + "#/members");
  await page.getByText("Test member", {exact:true}).first().waitFor();
  await page.getByText(key, {exact:true}).waitFor();
  assert.ok(await page.evaluate(() => document.body.scrollWidth <= innerWidth));
  damaged = false;
  await page.getByRole("button",{name:"Refresh", exact:true}).click();
  await page.getByText(key, {exact:true}).waitFor({state:"detached"});
  sockets.at(-1).send(JSON.stringify({...frame,state:"armed",capture_protected:true,
    armed:{session:"Test",take:"001",channels:[{input:1,name:"Signal"}]}}));
  await page.goto(origin+"#/record");
  await page.getByText(/Studio downloads share 1 MiB/).waitFor();
  sockets.at(-1).send(JSON.stringify(frame));
  await page.getByText(/Studio downloads share 1 MiB/).waitFor({state:"detached"});
  assert.deepEqual(actions, []);
  assert.deepEqual(errors, []);
  console.log("Member warning, healthy listing and refresh passed");
} finally {
  await browser?.close();
  await vite.close();
}
