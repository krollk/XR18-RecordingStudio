import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { preview } from "../frontend/node_modules/vite/dist/node/index.js";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const screens = [
  ["Record", "Recording"], ["Soundcheck", "Soundcheck"], ["Room Control", "Room Control"],
  ["Library", "Library"], ["Shows", "Shows"], ["Songs", "Songs"], ["Setup", "Setup"],
];
const layoutSelect = page => page.getByRole("combobox", { name: "Layout", exact: true });
const screenMenu = page => page.getByRole("button", { name: "Open screen menu" });
const studioNav = page => page.getByRole("navigation", { name: "Studio screens" });
const vite = await preview({
  root: fileURLToPath(new URL("../frontend/", import.meta.url)),
  preview: { host: "127.0.0.1", port: 0, proxy: {} },
});
let browser;
try {
  const [origin] = vite.resolvedUrls.local;
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
  const context = await browser.newContext({
    viewport: { width: 768, height: 1024 },
    hasTouch: true,
    isMobile: true,
  });
  const page = await context.newPage();
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  const layout = layoutSelect(page);
  const menu = screenMenu(page);
  const navigation = studioNav(page);

  await page.goto(origin + "#/setup");
  await menu.waitFor();
  assert.equal(await layout.inputValue(), "auto");
  await layout.selectOption("desktop");
  await navigation.getByRole("link", { name: "Setup" }).waitFor();
  assert.equal(await menu.isVisible(), false);
  assert.equal(await page.getByRole("button", { name: "Switch to Daylight Console" }).isVisible(), true);

  for (const viewport of [{ width: 768, height: 1024 }, { width: 1024, height: 550 }]) {
    await page.setViewportSize(viewport);
    for (const [link, title] of screens) {
      await navigation.getByRole("link", { name: link, exact: true }).click();
      await page.getByRole("heading", { name: title, exact: true, level: 1 }).waitFor();
      const sidebar = await navigation.boundingBox();
      const workspace = await page.locator(".workspace").boundingBox();
      const transport = await page.locator(".transport").boundingBox();
      assert.ok(sidebar.width >= 150, "Desktop shows a labelled navigation rail");
      assert.ok(workspace.x >= sidebar.x + sidebar.width, "The desktop workspace clears the rail");
      assert.equal(transport.x, workspace.x, "The transport lines up with the desktop workspace");
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1),
        `${title} fits at ${viewport.width} × ${viewport.height}`);
    }
  }

  await page.reload();
  await navigation.waitFor();
  assert.equal(await layout.inputValue(), "desktop");
  const otherTab = await context.newPage();
  await otherTab.goto(origin + "#/setup");
  assert.equal(await layoutSelect(otherTab).inputValue(), "desktop");
  await layoutSelect(otherTab).selectOption("auto");
  await menu.waitFor();
  assert.equal(await layout.inputValue(), "auto");
  assert.equal(await navigation.isVisible(), false);

  const separate = await browser.newPage({ viewport: { width: 768, height: 1024 } });
  await layout.selectOption("desktop");
  await separate.goto(origin + "#/setup");
  assert.equal(await layoutSelect(separate).inputValue(), "auto");
  assert.deepEqual(errors, []);
  console.log("Seven Studio screens fit in Desktop layout at 768 × 1024 and 1024 × 550. Automatic mode, reload, cross-tab sync and browser isolation passed.");
} finally {
  await browser?.close();
  await vite.close();
}
