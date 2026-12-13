import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
try {
  const page = await browser.newPage({ viewport: { width: 375, height: 720 }, hasTouch:true });
  page.setDefaultTimeout(4000);
  let reply = {capture:"unconfirmed", routing:"recover", drive:{message:"Drive mounted"},
    services:{web:"active", engine:"active", sharing:"inactive"}, job:{state:"idle"}};
  let support = {boots:3,incidents:5,storage:"ready",build:"mixed",stale:false,
    age_ms:3000,activation:"rolled_back", observed_ms:45000, last_change:{component:"drive",state:"unavailable",at_ms:44000}};
  const errors = [], writes = [];
  page.on("pageerror", e => errors.push(e.message));
  await page.route("**/*", route => {
    if (route.request().method() !== "GET") writes.push(route.request().method());
    const path = new URL(route.request().url()).pathname;
    if (path === "/recovery/api/status") return reply ? route.fulfill({json:reply}) : route.abort();
    if (path === "/recovery/api/support") return support ? route.fulfill({json:support}) : route.abort();
    if (path === "/recovery/api/diagnostics") return route.fulfill({json:{schema:1},headers:{"Content-Disposition":'attachment; filename="studio-diagnostics.json"'}});
    const name = path.slice("/recovery/".length) || "index.html";
    const type = {"index.html":"text/html", "recovery.js":"text/javascript", "recovery.css":"text/css"}[name];
    if (!type) return route.abort();
    return route.fulfill({body:readFileSync(new URL("../deploy/recovery/" + name, import.meta.url)), contentType:type + "; charset=utf-8"});
  });
  await page.goto("https://studio.test/recovery/");
  await page.getByText(/Live routing unverified/).waitFor();
  assert.match(await page.locator("#capture").textContent(), /Retry Stop/);
  assert.ok(await page.locator("#check-drive").isDisabled());
  assert.ok(await page.locator("#retry").isDisabled());
  reply = {...reply,services:{...reply.services,web:"unresponsive"},
    links:[{interface:"eth0",carrier:true}],network:[{interface:"eth0",address:"192.0.2.7"}]};
  await page.locator("#refresh").click();
  await page.getByText("eth0 · 192.0.2.7").waitFor();
  assert.equal(await page.locator("#protocol").textContent(), "HTTPS");
  assert.equal(await page.locator("#console").textContent(), "Unknown");
  reply = {...reply,capture:"idle",routing:"return"};
  await page.locator("#refresh").click();
  await page.getByText(/Studio reports a saved return/).waitFor();
  reply = null;
  await page.locator("#refresh").click();
  await page.getByText(/Routing unknown/).waitFor();
  assert.match(await page.locator("#capture").textContent(), /unknown/);
  assert.ok(await page.getByText(/Check channel and Aux input sources/).isVisible());
  await page.getByText(/3 boots/).waitFor();
  await page.getByText(/Build differs/).waitFor();
  await page.getByText(/Previous release restored/).waitFor();
  const download = page.getByRole("link",{name:"Download diagnostic report"});
  const result = page.waitForEvent("download");
  await download.click();
  assert.equal((await result).suggestedFilename(),"studio-diagnostics.json");
  support = {...support,storage:"unavailable",stale:true,build:"deferred",activation:"rollback_failed"};
  await page.locator("#refresh").click();
  await page.getByText(/History cannot be saved/).waitFor();
  await page.getByText(/Last sample is stale/).waitFor();
  await page.getByText(/Rollback unverified/).waitFor();
  assert.equal(await page.getByText(/Previous release restored/).count(),0);
  assert.ok(await page.evaluate(()=>document.body.scrollWidth<=innerWidth));
  support = null;
  await page.locator("#refresh").click();
  await page.getByText(/Diagnostic summary unavailable/).waitFor();
  assert.equal(await page.getByText(/3 boots/).count(),0);
  assert.ok(await download.isVisible());
  assert.deepEqual(errors,[]);
  assert.deepEqual(writes,[]);
  console.log("Independent diagnostics, stale data, rollback warning and phone download passed.");
} finally {
  await browser.close();
}
