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
  let rescans = 0;
  let resolved=false, stops=0;
  let changes=[{path:"/routing/usb/01/src",before:8,after:0},{path:"/ch/09/preamp/rtnsw",before:1,after:0}];
  const approvals=[], previews=[];
  await page.addInitScript(() => localStorage.setItem("xr18-studio-preferences-v1", JSON.stringify({
    version:1, selection:{session:"Band",take:""}, inputs:[1], names:{}, playbackMode:"multitrack",
  })));
  await page.route("**/api/**", async route => {
    const path = new URL(route.request().url()).pathname.slice(5);
    let json={};
    if (path==="library") json={playlists:[],trash:[],takes:[resolved
      ? {...take,status:"complete",channels:[],attempts:[{status:"retained",generation:"gen-new"}]}
      : take]};
    else if (path==="sessions") json={sessions:["Band"]};
    else if (path==="sessions/Band/takes") json={takes:[take]};
    else if (path==="prepare-arm") {
      previews.push(route.request().postDataJSON());
      json={token:changes.length ? "preview-"+previews.length : null,device:"Test desk",changes};
    }
    else if (path==="arm") {
      approvals.push(route.request().postDataJSON());
      json=status;
    }
    else if (path==="rescan") {
      rescans++;
      json={recovered:1,pending:0};
    }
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
  await button("Rescan interrupted takes").click();
  await page.getByText("1 newly marked incomplete. Rescan complete.").waitFor();
  assert.equal(rescans,1);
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
  socket.send(JSON.stringify({...status,soundcheck:{active:true,return_available:true,recovery_required:true,error:"Lost mixer"}}));
  await page.getByText("Live routing unverified",{exact:true}).waitFor();
  await page.goto(origin + "#/record");
  await page.getByText("Live routing unverified",{exact:true}).waitFor();
  socket.send(JSON.stringify({...status,soundcheck:{active:true,return_available:true}}));
  await page.getByText("USB soundcheck is active",{exact:true}).waitFor();
  socket.send(JSON.stringify(status));
  await button("Arm new").click();
  await page.getByText("Test desk",{exact:true}).waitFor();
  await page.getByText(/USB send 1 source/).waitFor();
  await page.getByText(/Channel 9 input selector/).waitFor();
  await button("Cancel").click();
  assert.deepEqual(approvals,[]);
  await button("Arm new").click();
  await Promise.all([page.waitForResponse(r=>r.url().endsWith("/api/arm")),button("Apply routing and arm").click()]);
  assert.deepEqual(approvals,[{...previews[1],routing_token:"preview-2",confirmed:true}]);
  changes=[];
  await Promise.all([page.waitForResponse(r=>r.url().endsWith("/api/arm")),button("Arm new").click()]);
  assert.deepEqual(approvals[1],previews[2]);
  assert.deepEqual(errors,[]);
  console.log("Phone recovery checks passed");
} finally {
  await browser?.close();
  await vite.close();
}
