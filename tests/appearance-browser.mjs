import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const origin = new URL(process.env.STUDIO_PREVIEW_URL || "http://127.0.0.1:8153").origin;
assert.equal(new URL(origin).hostname, "127.0.0.1", "Use the loopback demo desk");
const status = await (await fetch(origin + "/api/status")).json();
assert.ok(status.engine.simulated && status.mixer.ip === "127.0.0.1", "Expected synthetic audio and the demo OSC console");
const output = new URL("../artifacts/xrsm-53/", import.meta.url);
await mkdir(output, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await context.newPage();
const errors = [];
context.on("page", tab => tab.on("pageerror", error => errors.push(error.message)));
page.on("pageerror", error => errors.push(error.message));
page.setDefaultTimeout(12000);
const screens = [
  ["Record", "Recording"], ["Soundcheck", "Soundcheck"], ["Room Control", "Room Control"],
  ["Library", "Library"], ["Shows", "Shows"], ["Songs", "Songs"], ["Setup", "Setup"],
];
const heading = name => page.getByRole("heading", { level: 1, name, exact: true });
const button = name => page.getByRole("button", { name, exact: true });

async function navigate(name, title = name) {
  const menu = page.getByRole("button", { name: "Open screen menu" });
  let nav = page.getByRole("navigation", { name: "Studio screens" });
  if (await menu.isVisible()) {
    await menu.click();
    nav = page.getByRole("navigation", { name: "Choose workspace" });
  }
  await nav.getByRole("link", { name: new RegExp("^" + name + "( Current screen)?$") }).click();
  await heading(title).waitFor();
}

async function withinViewport(description) {
  const width = await page.evaluate(() => document.documentElement.scrollWidth);
  assert.ok(width <= page.viewportSize().width + 1, description + " overflows to " + width);
}

async function hasTheme(tab, appearance) {
  await tab.waitForFunction(value => document.documentElement.dataset.appearance === value, appearance);
  const scheme = await tab.locator("html").evaluate(el => getComputedStyle(el).colorScheme);
  assert.equal(scheme, appearance === "afterhours" ? "dark" : "light");
}

try {
  await page.goto(origin + "/#/setup");
  await hasTheme(page, "afterhours");
  const shared = await context.newPage();
  await shared.goto(origin + "/showtime");
  for (const appearance of ["daylight", "afterhours"]) {
    await page.getByLabel("Appearance").selectOption(appearance);
    await hasTheme(shared, appearance);
    await page.reload();
    await hasTheme(page, appearance);
    for (const width of [2880, 1440, 1150, 768, 320]) {
      await page.setViewportSize({ width, height: 900 });
      for (const [name, title] of screens) {
        await navigate(name, title);
        if (name === "Room Control") {
          const monitor = page.getByRole("region", { name: "Console input meters" });
          await monitor.getByRole("meter", { name: "Input 17/18 meter" }).waitFor();
          assert.equal(await monitor.getByRole("meter").count(), 17);
          await page.waitForFunction(() =>
            [...document.querySelectorAll('.input-bridge [role="meter"]')].some(el => Number(el.getAttribute("aria-valuenow")) > -60));
          assert.ok((await page.locator(".desk-fader").first().evaluate(el => getComputedStyle(el).getPropertyValue("--cap"))).includes("gradient"));
          await page.screenshot({ path: fileURLToPath(new URL(appearance + "-" + width + ".png", output)) });
        }
        await withinViewport(appearance + " " + width + " " + name);
      }
    }
    await page.setViewportSize({ width: 1440, height: 900 });
  }
  await shared.getByLabel("Appearance").selectOption("daylight");
  await hasTheme(page, "daylight");
  await shared.getByRole("button", { name: "Exit Showtime" }).click();
  await shared.getByRole("button", { name: "Back to mixer" }).click();
  await shared.getByRole("heading", { name: "Recording" }).waitFor();
  await hasTheme(shared, "daylight");
  await shared.close();

  for (const name of ["Storage & backups", "System & recovery", "Song lookup", "Console & audio"]) {
    await button(name).click();
    await page.getByRole("button", { name, exact: true, pressed: true }).waitFor();
  }
  await navigate("Library");
  for (const name of ["Find & playlists", "Trash & recovery", "Sessions & takes"]) {
    await button(name).click();
    assert.equal(await button(name).getAttribute("aria-pressed"), "true");
  }
  await button("New session").click();
  await page.getByRole("dialog", { name: "New recording session" }).waitFor();
  await page.keyboard.press("Escape");
  assert.ok(await button("New session").evaluate(el => document.activeElement === el));
  await navigate("Room Control");
  const roomViews = page.getByRole("group", { name: "Room views" });
  for (const name of ["inputs", "saved mixes", "groups"]) {
    const view = roomViews.getByRole("button", { name, exact: true });
    await view.click();
    assert.equal(await view.getAttribute("aria-pressed"), "true");
  }
  await page.getByLabel("Room mix destination").selectOption("1");
  await page.getByLabel("Room mix destination").selectOption("main");
  await page.getByText("Room tools", { exact: true }).click();
  await button("Member profiles").click();
  await heading("Member profiles").waitFor();
  await button("Live controls").click();
  await button("Export Main LR…").click();
  await page.getByRole("dialog", { name: "Export Main LR" }).waitFor();
  await page.keyboard.press("Escape");
  await page.goto(origin + "/#/mix");
  await page.waitForURL("**/#/room");
  const master = page.getByRole("slider", { name: "Main LR fader" }).first();
  const masterNode = await master.elementHandle();
  await button("Switch to Afterhours").click();
  await hasTheme(page, "afterhours");
  assert.ok(await masterNode.evaluate(node => node.isConnected), "Changing themes remounted the desk");
  await page.setViewportSize({ width: 390, height: 844 });
  await button("Open screen menu").click();
  await page.getByRole("dialog").getByLabel("Appearance").selectOption("daylight");
  await page.keyboard.press("Escape");
  await hasTheme(page, "daylight");
  assert.ok(await masterNode.evaluate(node => node.isConnected));
  await page.setViewportSize({ width: 1440, height: 900 });
  await navigate("Songs");
  await page.goBack();
  await heading("Room Control").waitFor();
  const restricted = await browser.newContext();
  await restricted.addInitScript(() => Object.defineProperty(window, "localStorage", {
    get() { throw new DOMException("Unavailable", "SecurityError"); },
  }));
  const localOnly = await restricted.newPage();
  await localOnly.goto(origin + "/showtime");
  await hasTheme(localOnly, "afterhours");
  await localOnly.getByLabel("Appearance").selectOption("daylight");
  await hasTheme(localOnly, "daylight");
  await restricted.close();
  assert.deepEqual(errors, []);
  console.log("Both themes passed all seven routes at 320, 768, 1150, 1440 and 2880 px, live meters, secondary navigation, dialogs, history and cross-tab Shared Showtime.");
} finally {
  await browser.close();
}
