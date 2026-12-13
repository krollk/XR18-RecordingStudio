import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
try {
  const page = await browser.newPage({ viewport: { width: 375, height: 720 }, hasTouch:true });
  page.setDefaultTimeout(4000);
  let reply = {capture:"unconfirmed", routing:"recover", drive:{message:"Drive mounted"},
    services:{web:"active", engine:"active", sharing:"inactive"}, job:{state:"idle"}};
  const errors = [], writes = [];
  page.on("pageerror", e => errors.push(e.message));
  await page.route("**/*", route => {
    if (route.request().method() !== "GET") writes.push(route.request().method());
    const path = new URL(route.request().url()).pathname;
    if (path === "/recovery/api/status") return reply ? route.fulfill({json:reply}) : route.abort();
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
  assert.deepEqual(errors,[]);
  assert.deepEqual(writes,[]);
  console.log("Independent phone Recovery shows uncertainty and manual XR18 fallback without writing.");
} finally {
  await browser.close();
}
