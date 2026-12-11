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
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(5000);

  const songsUrl = origin + "#/songs?source=library";
  const songsBundle = /\/static\/ui\/assets\/Songs-[\w-]+\.js$/;
  await page.route(songsBundle, route => route.fulfill({ status: 404 }));
  const missingBundle = page.waitForResponse(response =>
    songsBundle.test(response.url()) && response.status() === 404,
  );
  await page.goto(songsUrl);
  await missingBundle;

  const reload = page.getByRole("button", { name: "Reload Studio" });
  const record = page.getByRole("navigation", { name: "Studio screens" })
    .getByRole("link", { name: "Record", exact: true });
  await reload.waitFor();
  assert.match(await page.getByRole("alert").innerText(), /Songs/);
  assert.doesNotMatch(await page.locator("body").innerText(), /Unexpected Application Error|Failed to fetch dynamically imported module/);

  await record.click();
  await page.getByRole("heading", { name: "Recording", exact: true }).waitFor();
  await page.goBack();
  await reload.waitFor();

  await page.unroute(songsBundle);
  await reload.click();
  await page.getByRole("heading", { name: "Songs", exact: true }).waitFor();
  assert.equal(page.url(), songsUrl);
  assert.equal(await reload.count(), 0);
  console.log("A missing Songs bundle leaves Studio navigation usable. Reload opens Songs at the original URL.");
} finally {
  await browser?.close();
  await vite.close();
}
