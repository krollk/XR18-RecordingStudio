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
  await page.goto(origin + "#/setup?section=storage");
  const toggle = page.getByRole("checkbox",{name:"Enable Windows drive sharing"});
  await toggle.waitFor();
  assert.ok(await toggle.isDisabled());
  const update = (sharing) => sockets.at(-1).send(JSON.stringify({...frame,sharing}));
  const running = {enabled:true,available:true,active:true};
  update(running);
  await page.getByText(/Access policy unverified/).waitFor();
  assert.ok(await toggle.isEnabled());
  update({...running,enabled:false,active:true});
  await page.getByRole("button",{name:"Stop Windows sharing"}).waitFor();
  assert.ok(await toggle.isDisabled());
  update({...running,enabled:false,active:false});
  await page.getByText(/Sharing service is stopped/).waitFor();
  assert.ok(await toggle.isDisabled());
  const early = {...running, read_only:true,network:"waiting",addresses:[],avahi:"active",legacy_discovery:false};
  update(early);
  await page.getByText(/Waiting for a LAN address/).waitFor();
  await page.getByText(/Read-only guest access/).waitFor();
  const late = {...early, network:"ready",addresses:["192.0.2.83"],avahi:"inactive"};
  update(late);
  const direct = page.getByText(String.raw`\\192.0.2.83\XR18-Drive`,{exact:true});
  await direct.waitFor();
  await page.getByText(/Local name service is offline/).waitFor();
  assert.ok(await page.evaluate(() => document.body.scrollWidth <= innerWidth));
  update({...late,avahi:"active",path:"test-name.local"});
  await page.getByText("test-name.local",{exact:true}).waitFor();
  update({...late,network:"different-subnet",addresses:[]});
  await page.getByText(/outside the allowed network/).waitFor();
  await direct.waitFor({state:"detached"});
  update({...late,active:false});
  await page.getByText(/Sharing service is stopped/).waitFor();
  assert.equal(await direct.count(),0);
  update({...late,available:false});
  await page.getByText(/Sharing status unavailable/).waitFor();
  assert.ok(await toggle.isDisabled());
  assert.equal(await direct.count(),0);
  assert.deepEqual(actions,[]);
  assert.deepEqual(errors,[]);
  console.log("Old helper, late link, name service, wrong subnet and stale share status passed");
} finally {
  await browser?.close();
  await vite.close();
}
