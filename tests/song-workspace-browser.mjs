import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { preview } from "../frontend/node_modules/vite/dist/node/index.js";

const { chromium } = await import(
  process.env.PLAYWRIGHT_MODULE || "playwright"
);
const output = new URL("../artifacts/xrsm-11/", import.meta.url);
mkdirSync(output, { recursive: true });

const intro = { id: "intro", name: "Percussion intro", bars: 10, lyrics: [] };
const verse = {
  id: "verse",
  name: "Verse",
  bars: 8,
  bpm: 132,
  meter: "3/4",
  lyrics: [{ text: "A fixture line", start_bar: 1, start_beat: 1 }],
  chords: [{ chord: "Am", bar: 1, beat: 1 }],
};
const song = {
  id: "fixture",
  title: "Workspace fixture",
  artist: "Test musician",
  recording: "Studio",
  bpm: 116,
  meter: "4/4",
  pulse: "written",
  key: "A minor",
  arrangement: {
    sections: [intro, verse],
    cues: [
      { id: "cue", section_id: "verse", bar: 1, text: "This is the verse" },
    ],
  },
};
const makeSong = (id, title) => ({ ...structuredClone(song), id, title });
let library = {
  version: 1,
  revision: "1",
  can_undo: false,
  can_redo: false,
  issues: { fixture: ["Fixture timing needs review"] },
  songs: [
    ...Array.from({ length: 20 }, (_, i) =>
      makeSong(`copy-${i}`, `Fixture copy ${i}`),
    ),
    song,
  ],
};
const status = {
  state: "idle",
  engine_online: true,
  sample_rate: 48000,
  engine: { simulated: true },
  console: { status: "online" },
  routing: { mode: "recording" },
  soundcheck: { active: false },
  mixer: { channels: [] },
};
const reference = {
  asset: "available",
  timing: "unverified",
  message: "Fixture reference",
  anchors: [],
  alignment: { offset_seconds: 0, bpm: 116 },
  base_bpm: 116,
  verification: {
    basis: "fixture-map",
    sections: [],
    available: true,
    needs_review: false,
  },
};
const sockets = new Set();
let prepared,
  session,
  job,
  nextRun = 0,
  nextToken = 0;
let loseStartReply = false,
  loseSaveReply = false,
  rejectSave = false,
  loseTransportCheck = false;
let finishRecording;
const commands = [];
const unexpected = [];
const broadcast = () =>
  sockets.forEach((socket) => socket.send(JSON.stringify(status)));

const server = await preview({
  configFile: fileURLToPath(
    new URL("../frontend/vite.config.ts", import.meta.url),
  ),
  root: fileURLToPath(new URL("../frontend/", import.meta.url)),
  preview: { host: "127.0.0.1", port: 5198, strictPort: true, proxy: {} },
});
let browser;
try {
  browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
  });
  const errors = [];
  async function newClient() {
    const page = await browser.newPage({
      viewport: { width: 1440, height: 900 },
    });
    page.setDefaultTimeout(6000);
    let socket;
    page.on("pageerror", (error) => errors.push(error.message));
    await page.addInitScript(() => {
      localStorage.setItem(
        "xr18-studio-preferences-v1",
        JSON.stringify({
          version: 1,
          selection: { session: "Fixture takes", take: "" },
          inputs: [1, 2],
        }),
      );
    });
    await page.routeWebSocket("**/ws?*", (ws) => {
      socket = ws;
      sockets.add(ws);
      ws.onClose(() => sockets.delete(ws));
      ws.send(JSON.stringify(status));
    });
    await page.route("**/api/**", async (route) => {
      const path = new URL(route.request().url()).pathname;
      const body = route.request().postDataJSON() ?? {};
      const json = (value) => route.fulfill({ json: value });
      if (path === "/api/songs") {
        commands.push(body);
        switch (body.action) {
          case "read":
            return json(library);
          case "save":
            if (rejectSave) {
              rejectSave = false;
              return route.fulfill({
                status: 400,
                json: { error: "Fixture rejected the save." },
              });
            }
            if (body.revision !== library.revision)
              return route.fulfill({
                status: 409,
                json: {
                  error: "Library changed elsewhere.",
                  code: "edit_conflict",
                },
              });
            library = {
              ...library,
              songs: body.songs,
              revision: String(Number(library.revision) + 1),
            };
            if (loseSaveReply) {
              loseSaveReply = false;
              return route.abort();
            }
            return json(library);
          case "save-recover":
            return json({
              library,
              saved:
                JSON.stringify(
                  library.songs.find((entry) => entry.id === body.song.id),
                ) === JSON.stringify(body.song),
            });
          case "transport-recover":
            if (loseTransportCheck) {
              loseTransportCheck = false;
              return route.abort();
            }
            return json(status);
          case "import":
            return json({ songs: body.document.songs, issues: {} });
          case "reference-status":
            return json(reference);
          case "reference-position":
            return json({ position: null });
          case "timing-repair-inspect":
            return json({ affected_ids: [], sections: [], latest: null });
          case "prepare":
            prepared = { ...body, token: `token-${++nextToken}` };
            return json({ token: prepared.token, warnings: [] });
          case "start":
          case "record-start": {
            assert.equal(body.token, prepared.token);
            assert.equal(status.state, "idle");
            prepared.token = null;
            const recording = body.action === "record-start";
            const section = prepared.song.arrangement.sections[1];
            session = {
              song: prepared.song,
              run_id: `fixture-run-${++nextRun}`,
              draft:
                JSON.stringify(prepared.song) !==
                JSON.stringify(
                  library.songs.find((entry) => entry.id === prepared.song.id),
                ),
              capture: false,
              warnings: [],
              bypass_section_bpm: prepared.options.bypass_section_bpm,
            };
            status.state = recording ? "recording" : "songs";
            status.songs = {
              run_id: session.run_id,
              song_id: session.song.id,
              title: session.song.title,
              lyric_offset_ms:
                library.songs.find((entry) => entry.id === session.song.id)
                  ?.lyric_offset_ms ?? 0,
              warnings: [],
            };
            if (recording)
              status.active = {
                session: body.recording.session,
                take: "take-0001",
                channels: body.recording.channels,
                song_run_id: session.run_id,
              };
            status.engine.song_position = {
              phase: "song",
              song_bar: prepared.song.arrangement.sections[0].bars + 1,
              section_bar: 1,
              section_id: section.id,
              section_name: section.name,
              section_bars: section.bars,
              bpm: session.bypass_section_bpm ? session.song.bpm : section.bpm,
              meter: section.meter,
              beat: 1,
              beats: 3,
              offset: 0,
              total_bars: 20,
              upcoming: "",
              cue: "",
              count_in_bars: 4,
              count_in_bar: 0,
            };
            if (loseStartReply) {
              loseStartReply = false;
              sockets.delete(socket);
              await socket.close();
              return route.abort();
            }
            broadcast();
            return json(session);
          }
          case "session":
            return json(session);
          case "stop":
            assert.equal(body.run_id, session.run_id);
            if (status.state === "recording") {
              status.state = "finalising";
              await new Promise((resolve) => {
                finishRecording = resolve;
                broadcast();
              });
            }
            status.state = "idle";
            delete status.active;
            delete status.songs;
            delete status.engine.song_position;
            broadcast();
            return json({ ok: true });
          case "reference-verify-section":
            assert.equal(body.basis, reference.verification.basis);
            reference.verification.sections = body.checked
              ? [body.section_id]
              : [];
            return json({});
        }
      }
      if (path === "/api/backup-check") return json({});
      if (path === "/api/openai/status") return json({ unlocked: true });
      if (path === "/api/openai/research-ready")
        return json({ available: true, message: "Ready" });
      if (path === "/api/openai/research-start") {
        job = {
          id: "research-fixture",
          status: "done",
          message: "Research complete",
          results: [],
          query: {
            title: body.title,
            artist: body.artist,
            recording: "Original album release",
          },
          song: {
            ...makeSong("researched", body.title),
            artist: body.artist,
            source_map: { song: { title: body.title } },
          },
        };
        return json(job);
      }
      if (path === "/api/openai/cloud-status") return json(job);
      unexpected.push({ path, action: body.action });
      return route.fulfill({
        status: 404,
        json: { error: "Unexpected fixture request" },
      });
    });
    return page;
  }
  const page = await newClient();

  const button = (name) => page.getByRole("button", { name, exact: true });
  const transport = page.getByRole("group", { name: "Playback controls" });
  const row = (name) =>
    page
      .locator(".song-section-editor")
      .filter({ has: page.locator("summary strong", { hasText: name }) });
  const disclosure = (text) =>
    page.locator("summary").filter({ hasText: text });
  async function inFirstView(locator) {
    assert.equal(
      await locator.evaluate((el) => {
        const rect = el.getBoundingClientRect();
        return (
          rect.top >= 0 &&
          rect.bottom <=
            document.querySelector(".transport").getBoundingClientRect().top
        );
      }),
      true,
    );
  }
  async function expectSections(title) {
    await page.getByRole("heading", { name: title, exact: true }).waitFor();
    assert.equal(await button("Sections").getAttribute("aria-pressed"), "true");
    assert.equal(await button("Arrangement").count(), 0);
    assert.equal(
      await page.getByText("Run of show", { exact: true }).count(),
      0,
    );
    await page
      .getByRole("heading", { name: "Sections", exact: true })
      .waitFor();
  }

  await page.goto("http://127.0.0.1:5198/static/ui/#/songs");
  const search = page.getByRole("textbox", { name: "Search song library" });
  await search.fill("fixture");
  const fixture = button(song.title);
  await fixture.scrollIntoViewIfNeeded();
  const scroll = await page.evaluate(() => scrollY);
  await fixture.click();
  await expectSections(song.title);
  await inFirstView(page.getByRole("heading", { name: song.title }));
  await inFirstView(
    page.getByText("Saved", { exact: true }).filter({ visible: true }),
  );
  await inFirstView(transport.getByRole("button", { name: "Play song" }));
  assert.equal(await page.locator(".song-tool[open]").count(), 0);
  await page.screenshot({
    path: fileURLToPath(new URL("desktop-sections.png", output)),
  });
  await button("Back to songs").click();
  assert.equal(await search.inputValue(), "fixture");
  assert.equal(
    await fixture.evaluate((el) => document.activeElement === el),
    true,
  );
  assert.equal(await page.evaluate(() => scrollY), scroll);
  await fixture.click();

  const introRow = row("Percussion intro");
  const verseRow = row("Verse").filter({
    has: page.locator("summary strong", { hasText: /^Verse$/ }),
  });
  await introRow.locator(":scope > summary").press("Enter");
  await introRow.getByRole("spinbutton", { name: "Whole bars" }).fill("12");
  assert.match(
    await verseRow.locator(":scope > summary").innerText(),
    /8 bars.*132 BPM.*3\/4[\s\S]*13–20/,
  );
  const savedBars = () =>
    library.songs.find((entry) => entry.id === song.id).arrangement.sections[0]
      .bars;
  const playDraft = transport.getByRole("button", {
    name: "Play draft",
    exact: true,
  });
  const stopPlayback = transport.getByRole("button", {
    name: "Stop",
    exact: true,
  });
  loseStartReply = true;
  loseTransportCheck = true;
  await playDraft.click();
  await button("Check playback on the Pi").waitFor();
  assert.equal(await playDraft.isDisabled(), true);
  await page
    .getByText("Transport checked on the Pi. The current run is shown below.", {
      exact: true,
    })
    .waitFor();
  await page.getByText("Playing draft", { exact: true }).waitFor();
  await page.getByText("Stop to edit sections.", { exact: true }).waitFor();
  assert.equal(status.engine.song_position.song_bar, 13);
  assert.equal(savedBars(), 10);
  assert.equal(nextRun, 1);
  await stopPlayback.click();
  const length = introRow.getByRole("spinbutton", {
    name: "Whole bars",
    exact: true,
  });
  await length.fill("0");
  assert.equal(await length.getAttribute("aria-invalid"), "true");
  await introRow
    .getByText("Use a whole number from 1 to 10,000 before playing.", {
      exact: true,
    })
    .waitFor();
  await length.fill("12");
  rejectSave = true;
  await button("Save song").click();
  await page
    .getByRole("alert")
    .filter({ hasText: "Fixture rejected the save." })
    .waitFor();
  assert.equal(await length.inputValue(), "12");
  assert.equal(savedBars(), 10);
  loseSaveReply = true;
  await button("Save song").click();
  await page
    .getByText("Saved", { exact: true })
    .filter({ visible: true })
    .waitFor();
  await page.getByText("Song saved.", { exact: true }).waitFor();
  assert.equal(commands.filter(({ action }) => action === "save").length, 2);
  assert.equal(
    library.songs.find((entry) => entry.id === song.id).arrangement.sections[0]
      .bars,
    12,
  );
  await button("Back to songs").click();
  await fixture.click();
  await introRow.locator(":scope > summary").press("Enter");
  assert.equal(await length.inputValue(), "12");
  await transport.getByRole("button", { name: "Play song" }).click();
  await page.getByText("Playing saved song", { exact: true }).waitFor();
  await verseRow.locator("summary[aria-current=step]").waitFor();
  assert.equal(
    await introRow.getByRole("spinbutton", { name: "Whole bars" }).isDisabled(),
    true,
  );
  assert.equal(
    await transport
      .getByRole("button", { name: "Stop", exact: true })
      .isEnabled(),
    true,
  );
  const starts = () =>
    commands.filter((command) => command.action === "start").length;
  const playCount = starts();
  await button("Lyrics").click();
  await page
    .locator(".song-lyrics-with-offset")
    .getByText("A fixture line", { exact: true })
    .waitFor();
  assert.equal(
    await transport
      .getByRole("button", { name: "Stop", exact: true })
      .isEnabled(),
    true,
  );
  await page.screenshot({
    path: fileURLToPath(new URL("desktop-lyrics-running.png", output)),
  });
  await button("Sections").click();
  await verseRow.locator("summary[aria-current=step]").waitFor();
  assert.equal(starts(), playCount);
  await transport.getByRole("button", { name: "Stop", exact: true }).click();
  assert.equal(
    await introRow.getByRole("spinbutton", { name: "Whole bars" }).isVisible(),
    true,
  );

  await disclosure("Playback settings").click();
  await page
    .getByText("Use song default BPM (bypass section tempos)", { exact: true })
    .click();
  assert.match(
    await verseRow.locator(":scope > summary").innerText(),
    /116 BPM.*3\/4/,
  );
  await button("Preview cue").click();
  await verseRow.locator("summary[aria-current=step]").waitFor();
  assert.equal(prepared.preview, true);
  assert.equal(prepared.options.bypass_section_bpm, true);
  await transport.getByRole("button", { name: "Stop", exact: true }).click();
  await disclosure("Playback settings").click();
  loseStartReply = true;
  await transport
    .getByRole("button", { name: "Record song from beginning" })
    .click();
  await transport
    .getByRole("button", { name: "Stop & save recording" })
    .click();
  await transport.getByRole("button", { name: "Saving recording…" }).waitFor();
  assert.equal(
    await transport
      .getByRole("button", { name: "Saving recording…" })
      .isDisabled(),
    true,
  );
  finishRecording();
  await page.getByText("Recording saved.", { exact: true }).waitFor();
  assert.equal(
    commands.filter(({ action }) => action === "record-start").length,
    1,
  );
  const recording = commands.find(
    (command) => command.action === "record-start",
  ).recording;
  assert.equal(recording.session, "Fixture takes");
  assert.deepEqual(
    recording.channels.map(({ input }) => input),
    [1, 2, 17, 18],
  );

  await disclosure("Review timing").click();
  await page
    .getByText("Fixture timing needs review", { exact: true })
    .waitFor();
  await page.getByText("Recording timing checks", { exact: true }).waitFor();
  await page.getByLabel("Show listening checks in Sections").check();
  const verseCheck = page.getByRole("checkbox", {
    name: "Checked by ear: Verse",
  });
  await verseCheck.click();
  await page.waitForFunction(
    () =>
      document.querySelector('[aria-label="Checked by ear: Verse"]')?.checked,
  );
  assert.deepEqual(reference.verification.sections, ["verse"]);
  await disclosure("Review timing").click();

  const other = await newClient();
  await other.goto("http://127.0.0.1:5198/static/ui/#/songs");
  await other.getByRole("button", { name: song.title, exact: true }).click();
  await other
    .locator(".song-section-editor")
    .first()
    .locator(":scope > summary")
    .press("Enter");
  const otherLength = other.getByRole("spinbutton", {
    name: "Whole bars",
    exact: true,
  });
  await length.fill("14");
  await otherLength.fill("13");
  await other.getByRole("button", { name: "Save song", exact: true }).click();
  await other.getByText("Song saved.", { exact: true }).waitFor();
  await button("Save song").click();
  const conflict = page.getByRole("dialog", {
    name: "Review conflicting song changes",
  });
  const conflictRow = conflict
    .getByRole("row")
    .filter({ hasText: "Percussion intro · Whole bars" });
  await conflictRow.waitFor();
  assert.deepEqual(await conflictRow.getByRole("cell").allTextContents(), [
    "13",
    "14",
  ]);
  assert.equal(savedBars(), 13);
  await page.keyboard.press("Escape");
  assert.equal(await length.inputValue(), "14");
  await button("Save song").click();
  await conflict
    .getByRole("button", { name: "Save my reviewed version" })
    .click();
  await page.getByText("Song saved.", { exact: true }).waitFor();
  assert.equal(savedBars(), 14);
  assert.deepEqual(reference.verification.sections, ["verse"]);
  await otherLength.fill("16");
  await other.getByRole("button", { name: "Play draft", exact: true }).click();
  await page.getByText("Playing draft", { exact: true }).waitFor();
  assert.equal(await length.inputValue(), "16");
  assert.equal(await length.isDisabled(), true);
  await stopPlayback.click();
  await page.waitForFunction(
    () => !document.querySelector(".song-section-content")?.disabled,
  );
  assert.equal(await length.inputValue(), "14");
  assert.equal(savedBars(), 14);
  await other.close();
  await button("Showtime").click();
  await page.locator(".showtime-stage").waitFor();
  await page.keyboard.press("Escape");
  await page.locator(".showtime-stage").waitFor({ state: "hidden" });

  await button("Back to songs").click();
  const libraryRow = page.getByRole("row").filter({ has: fixture });
  await libraryRow
    .getByRole("button", { name: /Open reference alignment/ })
    .click();
  await expectSections(song.title);
  const referenceTool = disclosure("Reference audio");
  assert.equal(
    await referenceTool.evaluate(
      (el) => el.parentElement.open && el === document.activeElement,
    ),
    true,
  );
  await page
    .getByText("Align clicks and cues to the recording", { exact: true })
    .waitFor();
  await page
    .getByRole("checkbox", { name: "Reference audio", exact: true })
    .uncheck();
  await button("Back to songs").click();
  await libraryRow.getByRole("button", { name: /Open lyrics/ }).click();
  await page
    .locator(".song-lyrics-with-offset")
    .getByText("A fixture line", { exact: true })
    .waitFor();
  assert.equal(await button("Lyrics").getAttribute("aria-pressed"), "true");
  await button("Back to songs").click();

  await button("New song").click();
  await expectSections("Untitled song");
  await page
    .getByText("Unsaved changes", { exact: true })
    .filter({ visible: true })
    .waitFor();
  await page
    .getByRole("textbox", { name: "Song title" })
    .fill("New workspace song");
  await button("Save song").click();
  await page
    .getByText("Saved", { exact: true })
    .filter({ visible: true })
    .waitFor();
  await button("Back to songs").click();
  await search.clear();
  await page.locator('input[type="file"]').setInputFiles({
    name: "import.json",
    mimeType: "application/json",
    buffer: Buffer.from(
      JSON.stringify({
        version: 1,
        songs: [makeSong("imported", "Imported song")],
      }),
    ),
  });
  await button("Accept reviewed import").click();
  await button("Imported song").click();
  await expectSections("Imported song");
  await button("Back to songs").click();
  await button("Research song").click();
  const dialog = page.getByRole("dialog", { name: "Research song" });
  await dialog
    .getByRole("textbox", { name: "Song title" })
    .fill("Researched song");
  await dialog.getByRole("textbox", { name: "Artist" }).fill("Test musician");
  await dialog
    .getByRole("button", { name: "Research song", exact: true })
    .click();
  await button("Review researched song").click();
  await expectSections("Researched song");
  await page
    .getByText("Unsaved changes", { exact: true })
    .filter({ visible: true })
    .waitFor();
  await disclosure("Review timing").click();
  await disclosure("Sources and verification notes").waitFor();

  assert.deepEqual(errors, []);
  assert.deepEqual(unexpected, []);
  console.log(
    "Songs browser acceptance passed: draft and saved playback; start, record and save reply recovery; field errors and rejected save; two-client conflict and remote run; Phase 1 navigation and transport regressions.",
  );
} finally {
  await browser?.close();
  await server.close();
}
