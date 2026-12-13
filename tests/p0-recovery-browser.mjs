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
  let socket;
  await page.routeWebSocket("**/ws**", ws => {
    socket=ws;
    ws.send(JSON.stringify(status));
  });
  const candidate = {frames:48000, sample_rate:48000, channels:2};
  const take = {session:"Band",take:"001",status:"uncertain",transaction:"gen-new",candidates:[
    {...candidate,role:"previous",generation:"gen-old",verified:true},
    {...candidate,role:"new",generation:"gen-new",verified:false,error:"Track missing"},
  ]};
  let resolved=false, stops=0;
  await page.route("**/api/**", async route => {
    const path = new URL(route.request().url()).pathname.slice(5);
    let json={};
    if (path==="library") json={playlists:[],trash:[],takes:[resolved
      ? {...take,status:"complete",channels:[],attempts:[{status:"retained",generation:"gen-new"}]}
      : take]};
    else if (path==="sessions") json={sessions:["Band"]};
    else if (path==="sessions/Band/takes") json={takes:[take]};
    else if (path==="stop") {
      stops++;
      json={...status,capture_interrupted:true,error:"Recording interrupted. Inspect recovery."};
    }
    else if (path==="resolve-commit") {
      actions.push(route.request().postDataJSON());
      resolved=true;
      json={...take,status:"complete",generation:"gen-old"};
    }
    await route.fulfill({json});
  });
  const button = name => page.getByRole("button",{name,exact:true});
  await page.goto(origin + "#/library");
  await page.getByText("Trash & recovery",{exact:true}).click();
  await page.getByText("Track missing",{exact:false}).waitFor();
  assert.ok(await button("Use new recording").isDisabled());
  await button("Use previous recording").click();
  await button("Cancel").click();
  assert.deepEqual(actions,[]);
  await button("Use previous recording").click();
  await button("Confirm selection").click();
  await page.getByText("Retained recording",{exact:false}).waitFor();
  assert.deepEqual(actions,[{session:"Band",take:"001",transaction:"gen-new",generation:"gen-old",confirmed:true}]);
  socket.send(JSON.stringify({...status,state:"reconciling",error:"Stop could not be confirmed"}));
  await button("Retry Stop").waitFor();
  await page.goto(origin + "#/record");
  assert.ok(await button("Arm new").isDisabled());
  assert.ok(await button("Pi power").isDisabled());
  await button("Retry Stop").click();
  await page.getByText("Recording interrupted",{exact:true}).waitFor();
  assert.equal(stops,1);
  await page.getByRole("link",{name:"Inspect recording recovery"}).click();
  await page.getByRole("heading",{name:"Trash & recording recovery"}).waitFor();
  assert.deepEqual(errors,[]);
  console.log("Phone recovery checks passed");
} finally {
  await browser?.close();
  await vite.close();
}
