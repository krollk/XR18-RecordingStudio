import assert from "node:assert/strict";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { preview } from "../frontend/node_modules/vite/dist/node/index.js";

const { chromium } = await import(
  process.env.PLAYWRIGHT_MODULE || "playwright"
);
const output = new URL(process.env.SONGS_BROWSER_ARTIFACTS ?? "../artifacts/xrsm-12/", import.meta.url);
const screenReader = process.env.SONGS_SCREEN_READER === "1";
const port = screenReader ? 5199 : 5198;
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
const longSong = makeSong("long", "Rehearsal fixture with a deliberately long title that wraps on phones");
longSong.arrangement.sections = Array.from({ length: 24 }, (_, i) => ({
  ...structuredClone(i % 2 ? verse : intro),
  id: `long-${i}`,
  name: i === 19 ? "A long section name to check wrapping while following a repeated part of the rehearsal arrangement" :
    i % 2 ? "Chorus" : "Verse",
}));
longSong.arrangement.cues = [];
const timingSong = makeSong("timing-context", "Timing context fixture");
timingSong.arrangement = {
  cues: [],
  sections: [
    { ...intro, id: "previous", name: "Chorus", bars: 3, lyrics: [{ text: "Previous line missing timing" }] },
    {
      ...intro, id: "edited", name: "Edited verse", bars: 4,
      lyrics: [{ text: "Manually moved line", start_bar: 4, start_beat: 1,
        timing_review: { status: "unresolved", reasons: ["Check the boundary with the previous Chorus."] } }],
      chords: [{ chord: "D", bar: null, beat: null, start_seconds: null, timing_basis: "estimated" }],
    },
    { ...intro, id: "next", name: "Chorus", bars: 2, chords: [{ chord: "E", timing_basis: "estimated" }] },
    { ...intro, id: "quiet", name: "Outro", bars: 2, chords: [{ chord: "G", bar: 1, beat: 1, timing_basis: "estimated" }] },
  ],
};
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
    longSong,
    timingSong,
  ],
};
library.songs[0].bpm = 149.568;
const referenceAudio = { "copy-0": "reference", "copy-1": "stems" };
const acceptedSection = library.songs[0].arrangement.sections[1];
acceptedSection.lyrics = [...acceptedSection.lyrics, { text: "Accepted without an onset" }];
acceptedSection.timing_acceptance = { lyrics: { snapshot: {
  bars: 8, bpm: 132, meter: "3/4", pulse: "written", origin: null,
  items: [["A fixture line", null, null, 1, 1, null], ["Accepted without an onset", null, null, null, null, null]],
} } };
library.songs[1].arrangement.sections[1].chords = [{ chord: "Am" }];
library.songs[3].unplaced_lyrics = [{text:"A fixture line", line_number:45}];
const initialLibrary = structuredClone(library);
const status = {
  state: "idle",
  engine_online: true,
  sample_rate: 48000,
  engine: { simulated: true },
  console: { status: "online" },
  routing: { mode: "recording" },
  soundcheck: { active: false },
  mixer: { channels: [] },
  sharing: { enabled: false },
};
const reference = {
  asset: "retained",
  timing: "unverified",
  message: "Fixture reference",
  anchors: [],
  alignment: { offset_seconds: 0, bpm: 116 },
  base_bpm: 116,
};
const gridAnchors = [
  ...Array.from({ length: intro.bars * 4 }, (_, i) => ({
    seconds: .25 + i * .53, section_id: intro.id, bar: 1 + Math.floor(i / 4), beat: 1 + i % 4,
  })),
  ...Array.from({ length: verse.bars * 3 }, (_, i) => ({
    seconds: 21.75 + i * .45, section_id: verse.id, bar: 1 + Math.floor(i / 3), beat: 1 + i % 3,
  })),
];
const initialAlignment = { offset_seconds: .35, bpm: song.bpm };
let savedAlignment = initialAlignment, workingAlignment = savedAlignment, referencePosition, referenceOptions;
let rejectWaveform = true;
let recoveryPreviewStart = null;
let recoveryFitsTail = false;
let measuredRecovery = false;
let recoveryReferenceRevision = "fixture-saved-grid";
let conflictOnRecoveryApply = false;
let delayReferenceStopStatus = false;
let songLookupReady = true;
const fullResearchRequests = [];
const researchReads = [];
const sockets = new Set();
let prepared,
  session,
  job,
  nextRun = 0,
  nextToken = 0;
let loseStartReply = false,
  staleSaveReply = false,
  loseSaveReply = false,
  rejectSave = false,
  loseTransportCheck = false;
let rejectMajor = false;
let finishRecording;
let prepareGate;
let timingJob;
let timelinePlayback;
let researchJob;
let researchStatus = "running";
let researchCount = 0;
function timelineData(sectionId, job = timingJob) {
  const section = job.song.arrangement.sections.find(s => s.id === sectionId);
  return { section_id: section.id, name: section.name, bars: section.bars, pulses: 4, bpm: 120, meter: '4/4',
    segments: Array.from({ length: section.bars*4 }, (_, i) => ({ start: i*.5, end: (i+1)*.5, from: i/4, to: (i+1)/4 })),
    start_seconds: 0, end_seconds: section.bars*2, peaks: Array(100).fill(.3), audio: '', suggestions: [],
    chords: (section.chords || []).map((c,i) => ({ id: 'chord-'+i, chord: c.chord, start: i*2, end: (i+1)*2, note: 'Fixture chord' })),
    lyrics: section.lyrics.map((l,i) => ({ id: 'lyric-'+i, index: i, text: l.text, start: i*2, note: 'Fixture lyric' })) };
}
let pendingReferenceRefresh;
const commands = [];
const unexpected = [];
let fixtureHasStems = false;
let stemJob = null;
const stemActions = [];
const broadcast = () =>
  sockets.forEach((socket) => socket.send(JSON.stringify(status)));
function setPosition(index, beat = 1) {
  const sections = session.song.arrangement.sections;
  const section = sections[index];
  status.engine.song_position = {
    phase: "song",
    song_bar: sections.slice(0, index).reduce((total, item) => total + item.bars, 1),
    section_bar: 1,
    section_id: section.id,
    section_name: section.name,
    section_bars: section.bars,
    bpm: (session.bypass_section_bpm ? null : section.bpm) ?? session.song.bpm,
    meter: section.meter ?? session.song.meter,
    beat,
    beats: Number((section.meter ?? session.song.meter).split("/")[0]),
    offset: 0,
    total_bars: sections.reduce((total, item) => total + item.bars, 0),
    upcoming: "",
    cue: "",
    count_in_bars: 4,
    count_in_bar: 0,
  };
}

const server = await preview({
  configFile: fileURLToPath(
    new URL("../frontend/vite.config.ts", import.meta.url),
  ),
  root: fileURLToPath(new URL("../frontend/", import.meta.url)),
  preview: { host: "127.0.0.1", port, strictPort: true, proxy: {} },
});
let browser;
try {
  browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    headless: !screenReader,
    args: screenReader ? ["--force-renderer-accessibility"] : [],
  });
  const errors = [];
  let repairProposal;
  let repairPolls = 0;
  async function newClient(options = {}) {
    const page = await browser.newPage({
      viewport: { width: 1440, height: 900 },
      ...options,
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
      const pulse = setInterval(() => ws.send(JSON.stringify(status)), 400);
      pulse.unref();
      ws.onClose(() => { clearInterval(pulse); sockets.delete(ws); });
      ws.send(JSON.stringify(status));
    });
    await page.route("**/api/**", async (route) => {
      const path = new URL(route.request().url()).pathname;
      const body = route.request().postDataJSON() ?? {};
      const json = (value, status = 200) => route.fulfill({ json: value, status });
      if (path === "/api/songs") {
        commands.push(body);
        const catalog = () => ({...library, reference_audio: Object.fromEntries(
          library.songs.map(song => [song.id, referenceAudio[song.id] ?? "missing"])
        ), songs: library.songs.map(song => {
          const { source_map, unplaced_lyrics, ...summary } = structuredClone(song);
          for (const section of summary.arrangement?.sections ?? []) {
            section._timing_accepted = Object.keys(section.timing_acceptance ?? {});
            delete section.timing_acceptance;
          }
          return {...summary, _catalog: true, _has_unassigned_lyrics: unplaced_lyrics?.some(line => line.text?.trim())};
        })});
        switch (body.action) {
          case "read":
            return json(body.view === 'catalog' ? catalog() : library);
          case "read-song": {
            const song = library.songs.find(song => song.id === body.song_id);
            if (!song) return route.fulfill({status:404, json:{error:'Song not found'}});
            return json({song, revision:library.revision,
              ...(body.catalog_revision === library.revision ? {} : {catalog:catalog()})});
          }
          case "save":
            assert.ok(body.songs.every(song => !song._catalog), 'Catalog entries must never be saved');
            if (staleSaveReply) {
              staleSaveReply = false;
              return json(library);
            }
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
          case "version-major":
            assert.equal(body.revision, library.revision);
            if (rejectMajor) {
              rejectMajor = false;
              return route.fulfill({status: 503, json: {error: "Fixture archive write failed."}});
            }
            if (body.full_audio_review === true) {
              const selected = library.songs.find(item => item.id === body.song_id);
              for (const [sid, lane, index] of [...body.expected_unplaced].reverse()) {
                const rows = sid === null ? selected.unplaced_lyrics : selected.arrangement.sections.find(s => s.id === sid)[lane];
                rows.splice(index, 1);
              }
              library.revision = String(Number(library.revision) + 1);
              return json({id: 'major-fixture', library});
            }
            return json({id: 'major-fixture'});
          case "version-lyric-duplicate": {
            assert.equal(body.revision, library.revision);
            const selected = library.songs.find(item => item.id === body.song_id);
            const rows = body.section_id === null ? selected.unplaced_lyrics : selected.arrangement.sections.find(s => s.id === body.section_id).lyrics;
            assert.deepEqual(rows[body.index], body.lyric);
            rows.splice(body.index, 1);
            library.revision = String(Number(library.revision) + 1);
            return json(library);
          }
          case "version-list":
            return json({revision: library.revision, versions: [{id: 'legacy-fixture', kind: 'legacy',
              source: '4dc19735-sample', at: '2026-11-16T19:17:33.402Z', bpm: 167}]});
          case "version-preview":
            return json({id: body.version_id, title: 'Fixture checkpoint', kind: 'legacy', bpm: 167,
              audio: 'missing', reference: [], approved: {chords: 8, lyrics: 8}, sections: 8,
              revision: library.revision, basis: 'fixture-restore-basis'});
          case "transport-recover":
            if (loseTransportCheck) {
              loseTransportCheck = false;
              return route.abort();
            }
            return json(status);
          case "import":
            return json({ songs: body.document.songs, issues: {} });
          case "reference-stems-status":
            return json({ available: fixtureHasStems && body.song_id === song.id, job: body.song_id === song.id ? stemJob : null });
          case "reference-marker-snapshot": {
            const saved = library.songs.find(s=>s.id===body.song_id);
            return json({revision:library.revision, song:saved, reference:body.song_id===song.id ? {
              ...reference, status_revision:"fixture-marker-grid", audio_sha256:"fixture-waveform",
              alignment:savedAlignment, saved_alignment:savedAlignment,
              anchors:gridAnchors.map(a=>({...a,seconds:gridAnchors[0].seconds+(a.seconds-gridAnchors[0].seconds)*song.bpm/savedAlignment.bpm+savedAlignment.offset_seconds}))
            }:reference});
          }
          case "reference-status":
            if (pendingReferenceRefresh && body.song.id === timingSong.id) await pendingReferenceRefresh;
            if (body.song.id === song.id) return json({
              ...reference,
              audio_sha256: "fixture-waveform",
              anchors: gridAnchors.map(a => ({ ...a, seconds: gridAnchors[0].seconds +
                (a.seconds - gridAnchors[0].seconds) * song.bpm / workingAlignment.bpm + workingAlignment.offset_seconds })),
              alignment: workingAlignment, saved_alignment: savedAlignment,
              alignment_dirty: workingAlignment !== savedAlignment,
              position: referencePosition,
              live_options: referencePosition ? referenceOptions : undefined,
            });
            return json(reference);
          case "reference-summary":
            return json(reference);
          case "reference-recovery-preview": {
            assert.equal(body.section_id, "edited");
            assert.equal(body.revision, library.revision);
            assert.equal(body.status_revision, undefined);
            const downbeat = body.downbeats.edited;
            const ready = !!downbeat || recoveryFitsTail || measuredRecovery;
            const split = body.gap_split ?? 1;
            return json({basis: "recovery-preview", status_revision: recoveryReferenceRevision, can_apply: ready,
              gap_repair: measuredRecovery && body.continuous_bars ? {previous: "edited", following: "next",
                downbeats: [22.5], end_seconds: 24, from_bars: 4, to_bars: 4 + split, following_bar: 8 + split,
                following_from_bars: 2, following_to_bars: 3 - split, following_seconds: split ? 24 : 22.5, split} : null,
              preserved_section_ids: ["outro"], spans: [{section_ids: ["edited"],
                state: ready ? "provisional" : "pending", before_beats: 0, after_beats: ready ? 12 : 0,
                start_seconds: downbeat ?? recoveryPreviewStart, end_seconds: recoveryFitsTail ? 34 : 24,
                fit_to_recording_end: recoveryFitsTail, start_basis: measuredRecovery ? "audio-model" : recoveryFitsTail ? "saved" : null,
                ...(measuredRecovery ? {section_downbeats: {edited: 22.25}, unassigned_bars: 0} : {})}]});
          }
          case "reference-recovery-apply":
            assert.equal(body.basis, "recovery-preview");
            assert.equal(body.revision, library.revision);
            assert.equal(body.status_revision, recoveryReferenceRevision);
            if (conflictOnRecoveryApply) {
              conflictOnRecoveryApply = false;
              recoveryReferenceRevision = "fixture-changed-saved-grid";
              return json({error: "The reference changed. Preview recovery again."}, 409);
            }
            if (recoveryFitsTail || measuredRecovery) assert.deepEqual(body.downbeats, {});
            else assert.ok(body.downbeats.edited > 0);
            reference.review.edited_grid.state = "provisional";
            delete reference.section_gaps;
            reference.status_revision = "fixture-recovered-grid";
            library = {...library, revision: String(Number(library.revision) + 1)};
            return json(library);
          case "reference-position":
            return json({ position: referencePosition ?? null });
          case "reference-timeline-start":
            assert.equal(status.state, "idle");
            assert.equal(body.revision, library.revision);
            assert.equal(body.id, timingJob.id);
            assert.equal(body.options.reference, true);
            assert.equal(body.options.click, false);
            assert.equal(body.options.voice, true);
            assert.equal(body.options.route, "right");
            status.state = "routing";
            broadcast();
            await new Promise(resolve => setTimeout(resolve, 150));
            timelinePlayback = { requestId: body.request_id,
              position: { seconds: body.seconds, paused: false, pending: false } };
            status.state = "songs";
            status.songs = { run_id: "timeline-run", song_id: timingSong.id, title: timingSong.title,
              timeline_preview: true, reference: true, warnings: [] };
            broadcast();
            return json({ position: timelinePlayback.position, warnings: [] });
          case "reference-timeline-position":
            return json({ position: timelinePlayback?.requestId === body.request_id ? timelinePlayback.position : null });
          case "reference-timeline-pause":
          case "reference-timeline-resume":
            assert.equal(body.request_id, timelinePlayback.requestId);
            timelinePlayback.position.paused = body.action === "reference-timeline-pause";
            return json({ position: timelinePlayback.position });
          case "reference-timeline-seek":
            assert.equal(body.request_id, timelinePlayback.requestId);
            timelinePlayback.position.seconds = body.seconds;
            return json({ position: timelinePlayback.position });
          case "reference-timeline-stop": {
            const position = timelinePlayback?.requestId === body.request_id ? timelinePlayback.position : null;
            if (position) {
              timelinePlayback = undefined;
              status.state = "idle";
              delete status.songs;
              broadcast();
            }
            return json({ position });
          }
          case "reference-estimate-edited-grid":
            assert.equal(body.song_id, timingSong.id);
            assert.equal(body.revision, library.revision);
            assert.equal(body.status_revision, reference.status_revision);
            assert.ok(Number.isFinite(body.seconds) && body.seconds > 0);
            reference.review.edited_grid.state = "provisional";
            return json(reference);
          case "reference-waveform":
            assert.ok(body.song.id === song.id || (body.song.id === timingSong.id && reference.review?.edited_grid));
            if (rejectWaveform) {
              rejectWaveform = false;
              return route.fulfill({ status: 404, json: { error: "Fixture waveform missing" } });
            }
            return json({ duration: 34, step: .01, peaks: Array.from({ length: 3400 }, (_, i) =>
              .1 + Math.abs(Math.sin(i / 41)) * Math.abs(Math.cos(i / 151)) * .85) });
          case "reference-start": {
            const run_id = `reference-${++nextRun}`;
            assert.equal(body.options.reference, true);
            assert.equal(body.options.bypass_section_bpm, false);
            referenceOptions = body.options;
            workingAlignment = savedAlignment;
            session = { song: body.song, run_id, reference: true, preview: true, capture: false, warnings: [] };
            referencePosition = { song_id: body.song.id, run_id, seconds: -1, anchor: null, paused: false, pending: false,
              count_in: { bar: 1, bars: 1, beat: 1, beats: 4, bpm: song.bpm } };
            status.state = "songs";
            status.songs = { run_id, song_id: body.song.id, title: body.song.title, reference: true,
              warnings: ["Unverified reference timing map", "Fixture playback warning"] };
            broadcast();
            return json({ run_id });
          }
          case "reference-pause":
          case "reference-resume":
            assert.equal(body.run_id, referencePosition?.run_id);
            referencePosition = { ...referencePosition, paused: body.action === "reference-pause" };
            return json({ position: referencePosition });
          case "reference-mix":
            assert.equal(body.run_id, referencePosition?.run_id);
            referenceOptions = { ...referenceOptions, ...body.options };
            return json({ options: referenceOptions });
          case "reference-seek":
            assert.equal(body.run_id, referencePosition?.run_id);
            referencePosition = { ...referencePosition, seconds: body.seconds, anchor: {
              section_id: body.section_id, bar: body.bar, beat: body.beat, seconds: body.seconds,
            } };
            return json({ position: referencePosition });
          case "reference-align":
            assert.equal(body.run_id, referencePosition?.run_id);
            workingAlignment = { ...workingAlignment,
              offset_seconds: body.offset_seconds ?? workingAlignment.offset_seconds,
              bpm: body.bpm ?? workingAlignment.bpm };
            return json({ position: referencePosition });
          case "reference-save-alignment":
            savedAlignment = workingAlignment;
            return json({ position: referencePosition });
          case "reference-revert-alignment":
            workingAlignment = savedAlignment;
            return json({ position: referencePosition });
          case "reference-stop":
            assert.equal(body.run_id, referencePosition?.run_id);
            referencePosition = undefined;
            workingAlignment = savedAlignment;
            status.state = "idle";
            delete status.songs;
            if (!delayReferenceStopStatus) broadcast();
            return json({ ok: true });
          case "timing-repair-inspect":
            return json({ affected_ids: [], sections: [], latest:
              timingJob && body.song.id === timingSong.id && (!body.section_id || timingJob.section_ids.includes(body.section_id))
                ? timingJob : null });
          case 'timing-repair-timeline-open': {
            assert.equal(body.revision, library.revision);
            if (body.section_id === "edited" && reference.review?.edited_grid?.state === "pending") {
              return json({error: "This section needs its reference beat map rebuilt in Edit alignment before the timeline can be saved."}, 422);
            }
            const owner = library.songs.find(s => s.id === body.song_id);
            if (researchJob?.status === 'ready' && researchJob.song.id === owner.id &&
                researchJob.revision === body.revision && researchJob.section_ids.includes(body.section_id)) {
              timingJob = researchJob;
            } else if (!timingJob || timingJob.song.id !== owner.id || !timingJob.section_ids.includes(body.section_id)) {
              timingJob = { id: 'timeline-session', status: 'ready', message: 'Saved section', song: owner, section_ids: [body.section_id], sections: [] };
            }
            if (body.include_timeline) return json({
              id: timingJob.id, status: timingJob.status, section_ids: timingJob.section_ids,
              timeline: timelineData(body.section_id),
              has_research: timingJob.sections?.some(section => section.section_id === body.section_id),
            });
            return json(timingJob);
          }
          case 'timing-repair-timeline':
            assert.equal(body.revision, library.revision);
            assert.equal(body.id, researchJob.id);
            assert.equal(researchJob.status, 'ready');
            assert.equal(body.view, 'preview');
            const chords = researchJob.sections.find(section => section.section_id === body.section_id)?.chords.events;
            return json({ chords: chords?.map((chord, index) => ({
              id: "research-" + index, chord: chord.chord, start: index * 2, end: (index + 1) * 2,
              note: "Research proposal",
            })) ?? null, lyrics: [], suggestions: [] });
          case 'timing-repair-timeline-apply': {
            assert.equal(body.revision, library.revision);
            timingJob = body.id === researchJob?.id ? researchJob : timingJob;
            const result = structuredClone(timingJob.song);
            const section = result.arrangement.sections.find(s => s.id === body.section_id);
            if (body.chords) section.chords = body.chords.map(c => ({ chord: c.chord, bar: 1, beat: 1, timing_basis: 'transcription' }));
            if (body.lyrics) section.lyrics = section.lyrics.map((line, i) => ({ ...line, start_seconds: body.lyrics[i].start }));
            library = { ...library, revision: String(Number(library.revision)+1), songs: library.songs.map(s => s.id === result.id ? result : s) };
            timingJob = { ...timingJob, song: result };
            return json(body.include_timeline ? {library, timeline: {
              ...timelineData(body.section_id), accepted: {chords:!!body.chords, lyrics:!!body.lyrics},
              ...(body.chords ? {chords:body.chords} : {}), ...(body.lyrics ? {lyrics:body.lyrics} : {}),
            }} : library);
          }
          case "timing-repair-start":
            assert.equal(body.song_id, timingSong.id);
            assert.equal(body.revision, library.revision);
            researchJob = {
              id: `timing-job-${++researchCount}`, status: "running", revision: body.revision,
              song: library.songs.find(item => item.id === timingSong.id),
              section_ids: body.section_ids, choices: {},
              sections: body.section_ids.map((id) => ({
                section_id: id, name: timingSong.arrangement.sections.find(section => section.id === id).name,
                rows: [],
                ...(id === "edited" ? { chords: { basis: "Fixture analysis", unresolved: [],
                  events: [{ chord: "Dm", bar: 1, beat: 1, start_seconds: 6 }] } } : {}),
              })),
            };
            return json(researchJob);
          case "timing-repair-status":
            assert.equal(body.id, researchJob.id);
            researchJob = { ...researchJob, status: researchStatus,
              message: researchStatus === "failed" ? "Fixture research failed." : "Listening to the fixture recording." };
            return json(researchJob);
          case "timing-repair-cancel":
            assert.equal(body.id, researchJob.id);
            researchJob = { ...researchJob, status: "cancelled", message: "Research cancelled." };
            return json(researchJob);
          case "timing-repair-review":
            assert.equal(body.id, timingJob.id);
            assert.equal(body.item, "edited:chord:0");
            timingJob.choices[body.item] = body.choice;
            return json(timingJob);
          case "timing-repair-apply-selected": {
            assert.equal(body.id, timingJob.id);
            assert.deepEqual(timingJob.choices, { "edited:chord:0": "accept" });
            timingJob = body.id === researchJob?.id ? researchJob : timingJob;
            const result = structuredClone(timingJob.song);
            Object.assign(result.arrangement.sections[1].chords[0], { bar: 1, beat: 1 });
            library = { ...library, revision: String(Number(library.revision) + 1),
              songs: library.songs.map(item => item.id === result.id ? result : item) };
            timingJob = { ...timingJob, applied: ["edited:chord:0"], song: result };
            return json(library);
          }
          case "prepare":
            prepared = { ...body, token: `token-${++nextToken}` };
            if (prepareGate) await prepareGate;
            return json({ token: prepared.token, warnings: [] });
          case "start":
          case "record-start": {
            assert.equal(body.token, prepared.token);
            assert.equal(status.state, "idle");
            prepared.token = null;
            const recording = body.action === "record-start";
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
              warnings: [],
            };
            if (recording)
              status.active = {
                session: body.recording.session,
                take: "take-0001",
                channels: body.recording.channels,
                song_run_id: session.run_id,
              };
            setPosition(Math.min(1, session.song.arrangement.sections.length - 1));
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
          case "jump-section": {
            assert.equal(status.state, "songs");
            assert.equal(body.run_id, session.run_id);
            const index = session.song.arrangement.sections.findIndex(section => section.id === body.section_id);
            assert.ok(index >= 0);
            setPosition(index);
            Object.assign(status.engine.song_position, {
              phase: "count-in", count_in_bar: 1, count_in_bars: 2, song_bar: 0, section_bar: 0,
            });
            broadcast();
            return json(status.engine);
          }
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
        }
      }
      if (path === "/api/backup-check") return json({});
      if (["stems-start", "stems-cancel", "stems-retry"].some(action => path === "/api/openai/" + action)) {
        assert.equal(body.song_id, song.id);
        const action = path.split("/").at(-1);
        if (body.resume_job_id !== undefined) {
          assert.equal(action, "stems-retry");
          assert.equal(body.resume_job_id, "fixture-split");
        }
        stemActions.push(body.resume_job_id ? "stems-resume" : action);
        stemJob = action === "stems-cancel"
          ? { id: "fixture-split", status: "cancelled", message: "Split cancelled." }
          : { id: "fixture-split", status: "running", message: "Separating reference audio in the cloud." };
        return json(stemJob);
      }
      const lookupStatus = () => ({ configured: true, ready: songLookupReady,
        migration_required: !songLookupReady, protected_connection: true, local_setup: false });
      if (path.startsWith("/api/openai/repair-")) {
        assert.equal(body.song_id, timingSong.id);
        const action = path.split("/").at(-1);
        if (action === "repair-status") {
          if (repairProposal?.status === "running" && ++repairPolls >= 1)
            repairProposal.status = "ready";
          return json(repairProposal ?? null);
        }
        if (action === "repair-start") {
          assert.equal(body.revision, library.revision);
          assert.equal(body.section_id ?? null, body.prompt.includes("this section") ? "edited" : null);
          repairPolls = 0;
          repairProposal = {
            id: "fixture-ai-repair", revision: body.revision, status: "running", message: "Review the proposed changes.",
            findings: "The recording grid places the lyric later.", methods: ["Saved lyric timestamps"],
            sources: [], warnings: [], changes: [{
              label: "Manually moved line",
              before: { section: "Edited verse", bar: 1, beat: 2, seconds: 0.5, end: null },
              after: { section: "Edited verse", bar: 1, beat: 3, seconds: 1, end: null },
            }],
          };
          return json({ ...repairProposal, changes: [] });
        }
        assert.equal(body.id, repairProposal.id);
        if (action === "repair-cancel") {
          repairProposal = undefined;
          return json(null);
        }
        assert.equal(action, "repair-apply");
        assert.equal(body.revision, library.revision);
        const target = library.songs.find(song => song.id === body.song_id);
        target.arrangement.sections.find(section => section.id === "edited").lyrics[0].start_seconds = 1;
        library.revision = String(Number(library.revision) + 1);
        repairProposal = undefined;
        return json(library);
      }
      if (path === "/api/openai/status") return json(lookupStatus());
      if (path === "/api/openai/connections") return json({ services: [], public_sources: [] });
      if (path === "/api/openai/migrate") {
        assert.deepEqual(body, { passphrase: "Fixture passphrase for migration" });
        songLookupReady = true;
        return json(lookupStatus());
      }
      if (path === "/api/openai/research-ready")
        return json({ available: true, message: "Ready" });
      if (path === "/api/openai/research-history") {
        researchReads.push(body.song_id);
        return json(job?.song.id === body.song_id ? job : null);
      }
      if (path === "/api/openai/research-start") {
        fullResearchRequests.push(body);
        job = {
          id: body.job_id,
          status: "done",
          message: "Research complete",
          results: [],
          query: {
            title: body.title,
            artist: body.artist,
            recording: body.recording || "Original album release",
            audio_reference_url: body.audio_reference_url,
          },
          song: {
            ...makeSong(body.song_id || "researched", body.title),
            artist: body.artist,
            bpm: null,
            arrangement: { sections: [{ ...intro, bars: null }, verse], cues: [] },
            source_map: { song: { title: body.title } },
          },
        };
        return json(job);
      }
      if (path === "/api/openai/cloud-status") {
        researchReads.push(body.job_id);
        return json(job);
      }
      if (path === "/api/shows") return json({version: 1, shows: [], revision: "fixture-shows"});
      unexpected.push({ path, action: body.action });
      return route.fulfill({
        status: 404,
        json: { error: "Unexpected fixture request" },
      });
    });
    return page;
  }

  const url = `http://127.0.0.1:${port}/static/ui/#/songs`;
  const byButton = (page, name) => page.getByRole("button", { name, exact: true });
  const closePrompt = (page) => page.getByRole("dialog", { name: "Save a major revision before leaving?" });
  async function backToList(client, method = "click") {
    await byButton(client, "Back to songs")[method]();
    const list = client.getByRole("textbox", { name: "Search song library" });
    const prompt = closePrompt(client);
    await list.or(prompt).waitFor();
    if (await prompt.isVisible()) await byButton(prompt, "Close without a major revision")[method]();
    await list.waitFor();
  }
  const stopButton = (page) => page.getByRole("group", { name: "Playback controls" }).getByRole("button", { name: "Stop", exact: true });
  const summaries = (page) => page.locator(".song-section-editor > summary");
  const live = (page) => page.locator(".song-sr-status");
  const focused = (locator) => locator.evaluate((el) => document.activeElement === el);
  const step = (index, beat) => {
    setPosition(index, beat);
    broadcast();
  };
  const noOverflow = async (page) => {
    const { width, scrollWidth } = await page.evaluate(() => ({
      width: document.documentElement.clientWidth,
      scrollWidth: document.documentElement.scrollWidth,
    }));
    assert.ok(scrollWidth <= width + 1, `Page overflows: ${scrollWidth}px at ${width}px`);
  };
  const checkResearchCard = async (timeline) => {
    const progressions = timeline.getByRole("region", { name: "Progressions", exact: true });
    const research = timeline.getByRole("region", { name: "Research new suggestions", exact: true });
    const [above, below] = await Promise.all([progressions.boundingBox(), research.boundingBox()]);
    assert.equal(below.x, above.x);
    assert.equal(below.width, above.width);
    assert.ok(below.y >= above.y + above.height);
    assert.equal(await timeline.locator(".modal-body").evaluate(body => body.scrollWidth > body.clientWidth), false);
    return research;
  };
  const visibleBetweenControls = (locator) => locator.evaluate((el) => {
    const rect = el.getBoundingClientRect();
    const toolbar = document.querySelector(".song-rehearsal");
    const top = (el.closest(".song-rehearsal") ? document.querySelector(".topbar") : toolbar)
      .getBoundingClientRect().bottom;
    const bottom = document.querySelector(".transport").getBoundingClientRect().top;
    return rect.top >= top - 1 && rect.bottom <= bottom + 1;
  });
  async function tabTo(page, target) {
    for (let i = 0; i < 120; i++) {
      if (await focused(target)) {
        if (await target.evaluate((el) => Boolean(el.closest(".song-rehearsal, .song-section-editor"))))
          assert.ok(await visibleBetweenControls(target), `Focus obscured: ${await target.evaluate((el) => el.outerHTML.slice(0, 150))}`);
        return;
      }
      await page.keyboard.press("Tab");
    }
    assert.fail(`Could not Tab to ${await target.evaluate((el) => el.outerHTML.slice(0, 150))}`);
  }
  const waitForFocus = (locator) => locator.evaluate((element) => new Promise((resolve) => {
    if (document.activeElement === element) return resolve(true);
    element.addEventListener("focus", () => resolve(true), { once: true });
    setTimeout(() => resolve(false), 1000);
  }));
  async function keyboardLoop(page) {
    library = { ...library, songs: library.songs.map((entry) => entry.id === song.id ? structuredClone(song) : entry) };
    await page.goto(url);
    const search = page.getByRole("textbox", { name: "Search song library" });
    await search.waitFor();
    if (screenReader && process.env.SONGS_SR_READY && process.env.SONGS_SR_START) {
      await page.evaluate(() => { document.title = "XRSM-12 Songs accessibility fixture"; });
      await page.bringToFront();
      writeFileSync(process.env.SONGS_SR_READY, "");
      const timeout = Date.now() + 25000;
      while (!existsSync(process.env.SONGS_SR_START)) {
        assert.ok(Date.now() < timeout, "Timed out waiting for the screen-reader operator");
        await new Promise((resolve) => setTimeout(resolve, 200));
      }
      assert.ok(await page.evaluate(() => document.hasFocus()), "The Songs fixture window is not foregrounded");
    }
    await tabTo(page, search);
    await page.keyboard.type(song.title);
    assert.equal(await search.inputValue(), song.title);
    await tabTo(page, byButton(page, song.title));
    await page.keyboard.press("Enter");
    const items = summaries(page);
    await items.first().waitFor();
    await tabTo(page, items.first());
    await page.keyboard.press("Enter");
    assert.match(await items.first().ariaSnapshot(), /Section 1, Percussion intro, bars 1 to 10.*\[expanded\]/);
    const bars = page.locator(".song-section-editor").first().getByRole("spinbutton", { name: "Whole bars" });
    await tabTo(page, bars);
    await page.keyboard.press("Control+A");
    await page.keyboard.type("11");
    const play = byButton(page, "Play draft");
    await tabTo(page, play);
    let release;
    prepareGate = new Promise((resolve) => { release = resolve; });
    try {
      await page.keyboard.press("Enter");
      await page.getByRole("status").filter({ hasText: /Preparing song/ }).waitFor();
      assert.equal(await play.getAttribute("aria-disabled"), "true");
      assert.ok(await focused(play));
    } finally {
      prepareGate = undefined;
      release();
    }
    await live(page).filter({ hasText: "Playing draft. Section 2, Verse." }).waitFor({ state: "attached" });
    const stop = stopButton(page);
    await tabTo(page, stop);
    const workspace = page.locator(".song-workspace");
    const workspaceTop = () => workspace.evaluate(el => el.getBoundingClientRect().top + window.scrollY);
    const events = [];
    await live(page).evaluate((el) => {
      window.songAnnouncements = [];
      new MutationObserver(() => window.songAnnouncements.push(el.textContent))
        .observe(el, { subtree: true, childList: true, characterData: true });
    });
    for (const beat of [2, 3, 1, 2, 3]) {
      step(1, beat);
      if (screenReader) await new Promise((resolve) => setTimeout(resolve, 140));
    }
    step(0);
    await live(page).filter({ hasText: "Playing draft. Section 1, Percussion intro." }).waitFor({ state: "attached" });
    events.push(...await page.evaluate(() => window.songAnnouncements));
    assert.deepEqual(events, ["Playing draft. Section 1, Percussion intro."]);
    assert.ok(await focused(stop));
    if (screenReader) await new Promise((resolve) => setTimeout(resolve, 700));
    const beforeStop = await workspaceTop();
    await page.keyboard.press("Enter");
    const stopped = page.locator(".feedback-toast").filter({ hasText: "Playback stopped." });
    await stopped.getByRole("status").getByText("Playback stopped.", { exact: true }).waitFor();
    assert.equal(await workspaceTop(), beforeStop);
    assert.ok(await focused(stop));
    const offsets = await page.locator(".feedback-toasts").evaluate(el => {
      const box = el.getBoundingClientRect();
      const transport = document.querySelector(".transport").getBoundingClientRect();
      return {
        right: document.documentElement.clientWidth - box.right,
        aboveTransport: transport.top - box.bottom,
      };
    });
    assert.ok(offsets.right >= 11 && offsets.right <= 13, JSON.stringify(offsets));
    assert.ok(offsets.aboveTransport >= 10, JSON.stringify(offsets));
    await stopped.waitFor({ state: "hidden", timeout: 8000 });
    assert.equal(await workspaceTop(), beforeStop);
    const save = byButton(page, "Save song");
    await tabTo(page, save);
    await page.keyboard.press("Enter");
    await page.locator(".song-save-state").getByText("Saved", { exact: true }).waitFor();
    assert.ok(await focused(save));
    await tabTo(page, byButton(page, "Back to songs"));
    await page.keyboard.press("Enter");
    await closePrompt(page).waitFor();
    await tabTo(page, byButton(closePrompt(page), "Close without a major revision"));
    await page.keyboard.press("Enter");
    await byButton(page, song.title).waitFor();
    assert.ok(await waitForFocus(byButton(page, song.title)));
    await page.keyboard.press("Enter");
    await tabTo(page, byButton(page, "Play song"));
    await page.keyboard.press("Enter");
    await live(page).filter({ hasText: "Playing saved song." }).waitFor({ state: "attached" });
    assert.equal(session.song.arrangement.sections[0].bars, 11);
    await tabTo(page, stop);
    await page.keyboard.press("Enter");
    await stopped.waitFor();
    await stopped.getByRole("button", { name: "Dismiss notification" }).click();
    await stopped.waitFor({ state: "hidden" });
    await noOverflow(page);
    if (screenReader) await new Promise((resolve) => setTimeout(resolve, 1000));
    await page.close();
  }
  if (screenReader) {
    await keyboardLoop(await newClient());
    assert.deepEqual(errors, []);
    assert.deepEqual(unexpected, []);
    console.log("Keyboard loop completed in the browser; verify screen-reader output separately.");
  } else {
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
    assert.equal(await page.getByRole("navigation", { name: "Song workspace" }).count(), 0);
    assert.equal(await button("Arrangement").count(), 0);
    assert.equal(
      await page.getByText("Run of show", { exact: true }).count(),
      0,
    );
    await page
      .getByRole("heading", { name: "Sections", exact: true })
      .waitFor();
  }

  const beforeList = commands.length;
  await page.goto("http://127.0.0.1:5198/static/ui/#/songs");
  const search = page.getByRole("textbox", { name: "Search song library" });
  await search.fill("fixture");
  const fixture = button(song.title);
  const libraryRow = page.getByRole("row").filter({ has: fixture });
  await fixture.scrollIntoViewIfNeeded();
  assert.equal(await page.getByRole("link", { name: /Shared Showtime|Practice downloads/ }).count(), 0);
  assert.deepEqual(commands.slice(beforeList).filter(cmd=>['read','read-song'].includes(cmd.action)).map(cmd=>[cmd.action, cmd.view]), [['read', 'catalog']]);
  const bookFor = (scope, title, status) => scope.filter({ has: button(title) })
    .getByRole("button", { name: `Open sections: ${status}`, exact: true });
  const clearBook = bookFor(page.getByRole("row"), "Fixture copy 2", "No section timing warnings");
  const unplacedBook = bookFor(page.getByRole("row"), "Fixture copy 0", "Song has unplaced lyrics");
  const warningBook = bookFor(page.getByRole("row"), "Fixture copy 1", "Sections have timing warnings");
  const palette = await page.evaluate(() => {
    const probe = document.createElement("span");
    document.body.append(probe);
    const color = token => {
      probe.style.color = `var(--${token})`;
      return getComputedStyle(probe).color;
    };
    const result = { clear: color("accent"), warning: color("amber") };
    probe.remove();
    return result;
  });
  assert.notEqual(palette.clear, palette.warning);
  assert.equal(await clearBook.evaluate(el => getComputedStyle(el).color), palette.clear);
  assert.equal(await warningBook.evaluate(el => getComputedStyle(el).color), palette.warning);
  assert.equal(await unplacedBook.evaluate(el => getComputedStyle(el).color), palette.warning);
  assert.equal(await page.getByRole("button", { name: /Open reference alignment/ }).count(), 0);
  assert.equal(commands.slice(beforeList).filter(cmd=>cmd.action === "reference-summaries").length, 0);
  const audioStatuses = [
    [song.title, "missing", "No reference audio", "rgb(255, 176, 187)"],
    ["Fixture copy 0", "reference", "Reference audio available. No stems", palette.warning],
    ["Fixture copy 1", "stems", "Reference audio and stems available", "rgb(131, 214, 156)"],
  ];
  async function checkAudioIcons() {
    for (const [title, state, label, color] of audioStatuses) {
      const open = button(title);
      const icon = open.locator('.song-audio-icon');
      assert.equal(await icon.getAttribute("data-audio"), state);
      assert.equal(await icon.getAttribute("title"), label);
      assert.equal(await icon.locator("svg").evaluate(el => getComputedStyle(el).stroke), color);
      const description = await open.evaluate(el => el.getAttribute("aria-describedby").split(" ")
        .map(id => document.getElementById(id)?.textContent).join(" "));
      assert.ok(description.includes(label));
    }
  }
  await checkAudioIcons();
  assert.equal(await page.getByRole("row").filter({ has: button("Fixture copy 0") })
    .getByRole("cell").nth(2).textContent(), "150");
  await page.setViewportSize({ width: 390, height: 844 });
  await checkAudioIcons();
  assert.match(await button("Fixture copy 0").textContent(), /150 BPM/);
  const mobileBook = bookFor(page.locator(".song-card"), "Fixture copy 0", "Song has unplaced lyrics");
  assert.equal(await mobileBook.evaluate(el => getComputedStyle(el).color), palette.warning);
  await mobileBook.click();
  const mobileReview=page.getByRole("dialog",{name:"Song book · Fixture copy 0"});
  await mobileReview.getByText("Accepted without an onset",{exact:true}).waitFor();
  await byButton(mobileReview,"Return to song").click();
  await page.getByRole("heading", { name: "Fixture copy 0", exact: true }).waitFor();
  await expectSections("Fixture copy 0");
  const unplacedLane = button("Review lyric timing for section 2, Verse · 1 unplaced lyric line");
  assert.equal(await unplacedLane.evaluate(el => getComputedStyle(el).color), palette.warning);
  assert.ok(await button("Edit chord timing for section 2, Verse").isVisible());
  assert.ok(await button("Edit lyric timing for section 1, Percussion intro").isVisible());
  await page.locator(".song-titlebar").getByText("150 BPM", { exact: true }).waitFor();
  referenceAudio["copy-0"] = "stems";
  await button("Back to songs").click();
  assert.equal(await mobileBook.evaluate(el => document.activeElement === el), true);
  await button("Fixture copy 0").locator('.song-audio-icon[data-audio="stems"]').waitFor();
  await page.setViewportSize({ width: 1440, height: 900 });
  await fixture.scrollIntoViewIfNeeded();
  const scroll = await page.evaluate(() => scrollY);
  const beforeOpen = commands.length;
  await fixture.click();
  await expectSections(song.title);
  assert.deepEqual(commands.slice(beforeOpen).filter(cmd=>['read','read-song'].includes(cmd.action)).map(cmd=>cmd.action), ['read-song']);
  await inFirstView(page.getByRole("heading", { name: song.title }));
  await inFirstView(
    page.getByText("Saved", { exact: true }).filter({ visible: true }),
  );
  await inFirstView(transport.getByRole("button", { name: "Play song" }));
  const songActions = page.locator(".song-back");
  const back = await byButton(songActions, "Back to songs").boundingBox();
  const saveAndExit = await byButton(songActions, "Save and exit").boundingBox();
  const save = await byButton(songActions, "Save song").boundingBox();
  const history = await button("Version history").boundingBox();
  assert.ok(Math.abs(back.y - save.y) <= 1 && save.x > back.x && save.y + save.height < history.y);
  assert.ok(Math.abs(back.y - saveAndExit.y) <= 1 && saveAndExit.x >= back.x + back.width && saveAndExit.x < save.x);
  const primaryTransport = transport.getByRole("group", { name: "Playback", exact: true });
  const icons = primaryTransport.getByRole("button");
  assert.deepEqual(await icons.evaluateAll(buttons => buttons.map(button => button.getAttribute('aria-label'))),
    ['Previous section', 'Play song', 'Stop', 'Next section']);
  assert.equal(await primaryTransport.locator('button svg').count(), 4);
  assert.equal(await icons.allTextContents().then(text => text.join('')), '');
  assert.equal(await page.getByRole("dialog", { name: "Playback settings" }).count(), 0);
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
  await byButton(page, "Version history").click();
  const versionHistory = page.getByRole("dialog", {name: "Version history"});
  await versionHistory.getByRole("button", {name: /Legacy.*167 BPM.*4dc19735/}).click();
  await versionHistory.getByText(/Approved lanes: 8 chord · 8 lyric/).waitFor();
  await byButton(versionHistory, "Restore this version").click();
  await byButton(versionHistory, "Confirm song-only restore").waitFor();
  await byButton(versionHistory, "Cancel restore").click();
  await byButton(versionHistory, "Close").last().click();
  await versionHistory.waitFor({state: 'hidden'});
  assert.equal(commands.filter(cmd => cmd.action === 'version-restore').length, 0);

  const introRow = row("Percussion intro");
  const verseRow = row("Verse").filter({
    has: page.locator("summary strong", { hasText: /^Verse$/ }),
  });
  await introRow.locator(":scope > summary").click();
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
  staleSaveReply = true;
  await button("Save song").click();
  await page.getByText(/The Pi does not show this save/).first().waitFor();
  assert.equal(await length.inputValue(), "12");
  assert.equal(savedBars(), 10);
  loseSaveReply = true;
  await button("Save song").click();
  await page
    .getByText("Saved", { exact: true })
    .filter({ visible: true })
    .waitFor();
  await page.getByText("Song saved.", { exact: true }).waitFor();
  assert.equal(commands.filter(({ action }) => action === "save").length, 3);
  assert.equal(
    library.songs.find((entry) => entry.id === song.id).arrangement.sections[0]
      .bars,
    12,
  );
  await button("Back to songs").click();
  const majorPrompt = closePrompt(page);
  await majorPrompt.waitFor();
  assert.equal(await majorPrompt.getByRole("checkbox").isChecked(),false);
  await majorPrompt.getByRole("checkbox").check();
  await byButton(majorPrompt, "Keep editing").click();
  await majorPrompt.waitFor({ state: "hidden" });
  await expectSections(song.title);
  await page.goBack();
  await majorPrompt.waitFor();
  await byButton(majorPrompt, "Save major revision").click();
  assert.equal(commands.findLast(c => c.action === "version-major")?.full_audio_review,undefined);
  await search.waitFor();
  assert.equal(commands.filter(({ action }) => action === "save").length, 3);
  assert.equal(commands.filter(({ action }) => action === "version-major").length, 1);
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
  assert.equal(await button("Lyrics").count(), 0);
  await verseRow.locator("summary[aria-current=step]").waitFor();
  assert.equal(starts(), playCount);
  await transport.getByRole("button", { name: "Stop", exact: true }).click();
  assert.equal(
    await introRow.getByRole("spinbutton", { name: "Whole bars" }).isVisible(),
    true,
  );

  const playbackSettings = byButton(transport, "Playback settings");
  const playbackDialog = page.getByRole("dialog", { name: "Playback settings", exact: true });
  assert.equal((await playbackSettings.textContent()).trim(), "");
  assert.equal(await playbackSettings.locator("svg").count(), 1);
  assert.equal(await page.locator("summary").filter({ hasText: "Playback settings" }).count(), 0);
  await playbackSettings.press("Enter");
  await playbackDialog.waitFor();
  assert.equal(await playbackDialog.getByText("Lyric timing offset",{exact:true}).count(),0);
  assert.ok(await playbackDialog.evaluate(el => el.contains(document.activeElement)));
  await playbackDialog
    .getByText("Use song default BPM (bypass section tempos)", { exact: true })
    .click();
  assert.match(
    await verseRow.locator(":scope > summary").innerText(),
    /116 BPM.*3\/4/,
  );
  await byButton(playbackDialog, "Preview cue").click();
  await playbackDialog.waitFor({ state: "detached" });
  await verseRow.locator("summary[aria-current=step]").waitFor();
  assert.equal(prepared.preview, true);
  assert.equal(prepared.options.bypass_section_bpm, true);
  await transport.getByRole("button", { name: "Stop", exact: true }).click();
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

  const detailsButton = button("Song details");
  const detailsDialog = page.getByRole("dialog", { name: "Song details", exact: true });
  assert.ok(await detailsButton.evaluate(el => el.nextElementSibling?.textContent?.trim() === "Showtime"));
  assert.equal(await page.locator(".song-workspace-tools summary").filter({ hasText: "Song details" }).count(), 0);
  await detailsButton.press("Enter");
  await detailsDialog.waitFor();
  assert.ok(await waitForFocus(detailsDialog.getByRole("textbox", { name: "Song title" })));
  await page.keyboard.press("Escape");
  assert.ok(await waitForFocus(detailsButton));
  await detailsButton.click();
  await disclosure("Timing and sources").click();
  await page
    .getByText("Fixture timing needs review", { exact: true })
    .waitFor();
  await page.getByRole('region', { name: 'Waveform listening review' }).waitFor();
  assert.equal(await page.getByLabel("Show listening checks in Sections").count(), 0);
  await byButton(detailsDialog, "Done").click();
  assert.equal(await page.getByRole("checkbox", { name: /Checked by ear/ }).count(), 0);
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

  await backToList(page);
  await fixture.click();
  await expectSections(song.title);
  const splitButton = byButton(transport, "Split into stems");
  const recordButton = byButton(transport, "Record song from beginning");
  assert.equal((await recordButton.textContent()).trim(), "", "The record control is icon-only");
  assert.equal(await recordButton.locator("svg").count(), 1);
  assert.ok(await splitButton.evaluate(el => el.previousElementSibling?.getAttribute("aria-label") === "Record song from beginning"));
  assert.equal(await page.locator("details.reference-stems").count(), 0);
  await page.setViewportSize({ width: 390, height: 844 });
  assert.equal((await recordButton.boundingBox()).y, (await splitButton.boundingBox()).y);
  await splitButton.click();
  const splitDialog = page.getByRole("dialog", { name: "Split reference into stems" });
  const splitProgress = splitDialog.getByRole("progressbar", { name: "Stem split progress" });
  await splitDialog.getByText("Separating reference audio in the cloud.").waitFor();
  await splitProgress.waitFor();
  assert.equal(await splitProgress.getAttribute("aria-valuenow"), null, "The provider reports no percentage");
  assert.ok(await splitProgress.locator("span").evaluate(el => el.getBoundingClientRect().width > 0));
  assert.equal(await splitDialog.getByText(/Song lookup in Setup/).count(), 0);
  await byButton(splitDialog, "Hide progress").click();
  await byButton(transport, "View split progress").click();
  stemJob = { id: "fixture-split", status: "downloading", message: "Cloud split finished. Saving stems to the recording drive.",
    progress: { completed: 2, total: 6, unit: "files", source: "bass", bytes: 3_200_000 } };
  await splitDialog.getByText("2 of 6 stem files saved · Downloading bass (3.2 MB received)").waitFor();
  assert.equal(await splitProgress.getAttribute("aria-valuenow"), "2");
  assert.equal(await splitProgress.getAttribute("aria-valuemax"), "6");
  stemJob = { id: "fixture-split", status: "failed", resume_available: true, message: "The stem download timed out." };
  await splitDialog.getByRole("alert").filter({ hasText: "The stem download timed out." }).waitFor();
  await byButton(splitDialog, "Resume split").click();
  await splitDialog.getByText("Separating reference audio in the cloud.").waitFor();
  stemJob = { id: "fixture-split", status: "converting", message: "Preparing offline playback audio.",
    progress: { completed: 5, total: 12, unit: "blocks" } };
  await splitDialog.getByText("5 of 12 offline audio blocks prepared").waitFor();
  await byButton(splitDialog, "Cancel split").click();
  await splitDialog.getByText("Split cancelled.").waitFor();
  await byButton(splitDialog, "Retry split").click();
  await splitDialog.getByText("Separating reference audio in the cloud.").waitFor();
  fixtureHasStems = true;
  stemJob = { id: "fixture-split", status: "ready", message: "Five aligned stem groups are ready." };
  await splitDialog.getByText("Reference stems are ready.").waitFor();
  assert.equal(await splitProgress.getAttribute("aria-valuenow"), "1");
  await byButton(splitDialog, "Done").click();
  assert.equal(await byButton(transport, "Stems ready").isDisabled(), true);
  assert.ok(await waitForFocus(byButton(transport, "Stems ready")));
  assert.deepEqual(stemActions, ["stems-start", "stems-resume", "stems-cancel", "stems-retry"]);
  await page.setViewportSize({ width: 1440, height: 900 });
  const stemToolbar = transport.getByRole("group", { name: "Reference stems" });
  await stemToolbar.waitFor();
  assert.equal(await stemToolbar.getByRole("button", { pressed: true }).count(), 5);
  await byButton(stemToolbar, "Vocals").click();
  const editAlignment = button("Edit alignment");
  await editAlignment.click();
  const alignmentDialog = page.getByRole("dialog", { name: "Edit alignment" });
  const referenceTool = alignmentDialog.getByRole("region", { name: "Reference controls" });
  await alignmentDialog.waitFor();
  assert.ok(await alignmentDialog.evaluate(el => el.contains(document.activeElement)));
  await referenceTool.getByRole("alert").filter({ hasText: "Fixture waveform missing" }).waitFor();
  await byButton(referenceTool, "Retry waveform").click();
  await referenceTool.getByRole("group", { name: "Reference waveform with bar and beat grid" }).waitFor();
  await page.keyboard.press("Escape");
  await alignmentDialog.waitFor({ state: "detached" });
  await expectSections(song.title);
  assert.ok(await waitForFocus(editAlignment));
  assert.equal(await editAlignment.evaluate(el => el.nextElementSibling?.textContent?.trim()), "Add section");
  const referenceToggle = page.getByRole("checkbox", { name: "Reference audio", exact: true });
  assert.ok(await referenceToggle.evaluate(el => el.closest("label")?.previousElementSibling?.textContent?.includes("Spoken cues")));
  assert.equal(await referenceToggle.isChecked(), false, "Opening the alignment dialog leaves the audio preference alone");
  await referenceToggle.check();
  assert.equal(await page.locator(".reference-wave").count(), 0, "Reference playback does not mount the editor on the main screen");
  await playbackSettings.click();
  const volume = playbackDialog.getByRole("slider", { name: "Reference volume" });
  await volume.waitFor();
  await playbackDialog.getByRole("slider", { name: "guitar stem volume" }).waitFor();
  assert.ok(await volume.evaluate(el => el.closest("label")?.previousElementSibling?.textContent?.includes("Voice")));
  for (const width of [1440, 390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    const layout = await playbackDialog.evaluate(el => ({
      sliders: [...el.querySelectorAll('input[type="range"]')].map(input => {
        const { x, width, height } = input.getBoundingClientRect();
        return [x, width, height];
      }),
      overflow: el.querySelector(".modal-body").scrollWidth > el.querySelector(".modal-body").clientWidth,
    }));
    assert.equal(layout.sliders.length, 8);
    assert.ok(layout.sliders[0][1] >= 100);
    assert.ok(layout.sliders[0][2] >= 44);
    assert.ok(layout.sliders.every(row => row.every((value, i) => Math.abs(value - layout.sliders[0][i]) <= 1)));
    assert.equal(layout.overflow, false);
  }
  await volume.fill("0.35");
  assert.equal(await volume.getAttribute("aria-valuetext"), "35%");
  await byButton(playbackDialog, "Done").click();
  assert.ok(await waitForFocus(playbackSettings));
  await playbackSettings.click();
  assert.equal(await volume.inputValue(), "0.35");
  await page.keyboard.press("Escape");
  await playbackDialog.waitFor({ state: "detached" });
  assert.ok(await waitForFocus(playbackSettings));
  await page.setViewportSize({ width: 1440, height: 900 });
  await referenceToggle.uncheck();
  await editAlignment.click();
  await alignmentDialog.waitFor();
  await byButton(alignmentDialog, "Recording grid").click();
  const alignmentWave = referenceTool.getByRole("group", { name: "Reference waveform with bar and beat grid" });
  const offsetField = referenceTool.getByRole("spinbutton", { name: "Alignment offset in seconds" });
  const alignZoom = referenceTool.getByLabel("Zoom level", { exact: true });
  const alignmentZoomIn = byButton(referenceTool, "Zoom in");
  const alignmentZoomOut = byButton(referenceTool, "Zoom out");
  async function zoomAlignment(level) {
    let current = Number((await alignZoom.textContent()).replace("×", ""));
    while (current !== level) {
      await (current < level ? alignmentZoomIn : alignmentZoomOut).click();
      current = Number((await alignZoom.textContent()).replace("×", ""));
    }
  }
  const alignPan = referenceTool.getByRole("slider", { name: "Scroll alignment timeline" });
  const saveAlignment = byButton(referenceTool, "Save alignment");
  await alignmentWave.waitFor();
  assert.equal(await offsetField.isDisabled(), false, "The saved reference can be aligned while stopped");
  assert.ok((await alignmentWave.textContent()).includes("Percussion intro"));
  assert.ok((await alignmentWave.textContent()).includes(`Bar ${savedBars() + 1}`), "Bar numbers continue across the meter change");
  const gridBeforeZoom = await alignmentWave.locator(".reference-wave-section line").first().getAttribute("x1");
  await zoomAlignment(8);
  await byButton(referenceTool, "Play reference").click();
  await referenceTool.getByText("Wait for the count-in to finish before adjusting alignment.").waitFor();
  assert.equal(await alignZoom.textContent(), "8×", "Starting playback keeps the preselected alignment zoom");
  assert.equal(referenceOptions.reference_source, "stems");
  assert.equal(referenceOptions.stems.vocals.enabled, false);
  const referenceRun = referencePosition.run_id;
  const modalStems = referenceTool.getByRole("group", { name: "Reference stems" });
  assert.ok((await modalStems.boundingBox()).x >= (await byButton(referenceTool, "Stop").boundingBox()).x);
  const switchedToMaster = page.waitForResponse(response =>
    response.request().method() === "POST" && response.request().postDataJSON()?.action === "reference-mix");
  await byButton(modalStems, "Vocals").click();
  assert.ok((await switchedToMaster).ok());
  assert.equal(referenceOptions.reference_source, "master");
  assert.equal(referencePosition.run_id, referenceRun);
  assert.equal(await offsetField.isDisabled(), true);
  referencePosition = { ...referencePosition, seconds: 2, anchor: gridAnchors[3], count_in: null };
  await page.waitForFunction(() => document.querySelector(".reference-wave")?.dataset.editable === "true");
  await alignPan.waitFor();
  await page.waitForFunction((prior) => document.querySelector(".reference-wave-section line")?.getAttribute("x1") !== prior, gridBeforeZoom);
  assert.ok(await alignmentWave.locator(".reference-wave-beat").count(), "Zoom shows beat lines");
  for (const [seconds, min, max] of [[0.5, 0, .35], [15, .49, .51], [33.9, .8, 1]]) {
    referencePosition = { ...referencePosition, seconds };
    await page.waitForFunction(({ min, max }) => {
      const line = document.querySelector(".reference-wave-playhead");
      const fraction = line.x1.baseVal.value / line.ownerSVGElement.viewBox.baseVal.width;
      return fraction >= min && fraction <= max;
    }, { min, max });
  }
  await zoomAlignment(128);
  assert.ok(await alignmentZoomIn.isDisabled());
  await zoomAlignment(8);
  referencePosition = { ...referencePosition, seconds: 2, paused: true };
  await page.waitForFunction(() => !document.querySelector('input[aria-label="Scroll alignment timeline"]').disabled);
  await alignPan.press("End");
  assert.equal(await alignmentWave.locator(".reference-wave-playhead").evaluate(el => Number(el.getAttribute("x1")) < 0), true);
  await byButton(referenceTool, "Show playhead").click();
  assert.equal(await alignmentWave.locator(".reference-wave-playhead").evaluate(el => Number(el.getAttribute("x1")) > 0), true);

  const waveTicks = alignmentWave.locator(".reference-wave-grid line");
  const gridBeforeDrag = await waveTicks.evaluateAll(lines => lines.map(line => Number(line.getAttribute("x1"))));
  const waveAudio = alignmentWave.locator(".reference-wave-audio");
  const pendingBefore = commands.filter(c => c.action === "reference-align").length;
  await alignmentWave.scrollIntoViewIfNeeded();
  const box = await alignmentWave.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * .55, box.y + box.height / 2, { steps: 5 });
  assert.match(await waveAudio.getAttribute("transform"), /^translate\([1-9]/);
  assert.deepEqual(await waveTicks.evaluateAll(lines => lines.map(line => Number(line.getAttribute("x1")))), gridBeforeDrag);
  assert.equal(commands.filter(c => c.action === "reference-align").length, pendingBefore, "No engine traffic while dragging");
  await page.mouse.up();
  await referenceTool.getByText("Unsaved alignment", { exact: true }).waitFor();
  const afterDrag = commands.filter(c => c.action === "reference-align");
  assert.equal(afterDrag.length, pendingBefore + 1);
  assert.ok(Math.abs(afterDrag.at(-1).offset_seconds - .13) <= .01, "Dragging right makes the click grid earlier");
  assert.ok((await waveTicks.evaluateAll(lines => lines.map(line => Number(line.getAttribute("x1")))))
    .every((x, i) => Math.abs(x - gridBeforeDrag[i]) < 1e-6), "Grid stays fixed after the preview is applied");
  await byButton(alignmentDialog, "Close dialog").click();
  await alignmentDialog.waitFor({ state: "detached" });
  assert.ok(await waitForFocus(editAlignment));
  assert.equal(status.state, "songs", "Closing the dialog leaves playback running");
  assert.equal(await page.locator(".reference-wave").count(), 0);
  assert.equal(await page.getByRole("region", { name: "Reference playback position" }).count(), 0);
  await editAlignment.click();
  await referenceTool.getByText("Unsaved alignment", { exact: true }).waitFor();
  assert.equal(await alignZoom.textContent(), "1×", "Reopening alignment starts a fresh view");
  assert.ok(Math.abs(Number(await offsetField.inputValue()) - afterDrag.at(-1).offset_seconds) < .001);
  await byButton(referenceTool, "Revert").click();
  await referenceTool.getByText("Saved alignment", { exact: true }).waitFor();
  assert.equal(await offsetField.inputValue(), "0.350");
  await offsetField.fill(".42");
  await offsetField.press("Enter");
  await referenceTool.getByText("Unsaved alignment", { exact: true }).waitFor();
  const bpmField = referenceTool.getByRole("spinbutton", { name: "Alignment BPM" });
  await bpmField.fill("120.2");
  await bpmField.press("Enter");
  await saveAlignment.click();
  await referenceTool.getByText("Saved alignment", { exact: true }).waitFor();
  assert.deepEqual(savedAlignment, {offset_seconds: .42, bpm: 120.2});
  await page.setViewportSize({ width: 390, height: 844 });
  await noOverflow(page);
  assert.equal(await alignmentDialog.locator(".modal-body").evaluate(el => el.scrollWidth > el.clientWidth), false);
  await zoomAlignment(8);
  await alignmentWave.scrollIntoViewIfNeeded();
  const mobileWave = await alignmentWave.boundingBox();
  const touch = await page.context().newCDPSession(page);
  await touch.send("Emulation.setTouchEmulationEnabled", { enabled: true, maxTouchPoints: 1 });
  const x = Math.round(mobileWave.x + mobileWave.width / 2);
  const y = Math.round(mobileWave.y + mobileWave.height / 2);
  const touchDrag = async (end) => {
    await touch.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
    await touch.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: x - 23, y }] });
    assert.match(await waveAudio.getAttribute("transform"), /^translate\(-[1-9]/);
    await touch.send("Input.dispatchTouchEvent", { type: end, touchPoints: [] });
  };
  const touchBefore = commands.filter(c => c.action === "reference-align").length;
  await touchDrag("touchCancel");
  assert.equal(commands.filter(c => c.action === "reference-align").length, touchBefore, "Cancelled touch does not apply an offset");
  assert.equal(await waveAudio.getAttribute("transform"), "translate(0 0)");
  await touchDrag("touchEnd");
  await referenceTool.getByText("Unsaved alignment", { exact: true }).waitFor();
  const afterTouch = commands.filter(c => c.action === "reference-align");
  assert.equal(afterTouch.length, touchBefore + 1);
  assert.ok(afterTouch.at(-1).offset_seconds > .42, "Dragging left makes the click grid later");
  await byButton(referenceTool, "Revert").click();
  await referenceTool.getByText("Saved alignment", { exact: true }).waitFor();
  await touch.send("Emulation.setTouchEmulationEnabled", { enabled: false });
  await touch.detach();
  await page.setViewportSize({ width: 1440, height: 900 });
  await byButton(referenceTool, "Resume").click();
  await byButton(referenceTool, "Pause").click();
  await byButton(referenceTool, "Resume").waitFor();
  assert.equal(referencePosition.paused, true);
  await byButton(referenceTool, "Resume").click();
  await byButton(referenceTool, "Pause").waitFor();
  assert.equal(await page.getByLabel("Go to bar or beat").count(), 0);
  await page.keyboard.press("Escape");
  await alignmentDialog.waitFor({ state: "detached" });
  await transport.getByRole("button", {name:"Pause", exact:true}).waitFor();
  assert.equal(await page.getByLabel("Go to bar or beat").count(), 0);
  assert.equal(await page.getByText("Unverified reference timing map", {exact:true}).count(), 0);
  await page.getByText("Fixture playback warning", {exact:true}).waitFor();
  const oldBackups = status.backups;
  status.backups = { path: "/fixture/backups", available: false, message: "Fixture backup unavailable." };
  broadcast();
  await editAlignment.click();
  await alignmentDialog.waitFor();
  const dialogToast = text => alignmentDialog.locator(".feedback-toast").filter({ hasText: text });
  const confirmation = dialogToast("Playback stopped.");
  if (await confirmation.isVisible())
    await confirmation.getByRole("button", { name: "Dismiss notification" }).click();
  await dialogToast("Fixture playback warning").waitFor();
  await dialogToast("Fixture backup unavailable.").waitFor();
  delayReferenceStopStatus = true;
  try {
    await byButton(referenceTool, "Stop").click();
    await confirmation.waitFor();
    assert.equal(await dialogToast("Fixture playback warning").count(), 0);
    assert.equal(await dialogToast("Fixture backup unavailable.").count(), 1);
  } finally {
    delayReferenceStopStatus = false;
    status.backups = oldBackups;
    broadcast();
  }
  await dialogToast("Fixture backup unavailable.").getByRole("button", { name: "Dismiss notification" }).click();
  await page.waitForFunction(() => document.querySelector(".reference-wave")?.dataset.editable === "true"
    && document.querySelector('[aria-label="Alignment offset in seconds"]')?.value === "0.420");
  await page.keyboard.press("Escape");
  await alignmentDialog.waitFor({ state: "detached" });
  await referenceToggle.uncheck();
  await backToList(page);
  await libraryRow.getByRole("button", { name: /Open sections/ }).click();
  await expectSections(song.title);
  await button("Back to songs").click();

  await button("New song").click();
  await expectSections("Untitled song");
  await page
    .getByText("Unsaved changes", { exact: true })
    .filter({ visible: true })
    .waitFor();
  await detailsButton.click();
  await detailsDialog
    .getByRole("textbox", { name: "Song title" })
    .fill("New workspace song");
  await byButton(detailsDialog, "Save song").click();
  await detailsDialog.waitFor({ state: "hidden" });
  await page
    .getByText("Saved", { exact: true })
    .filter({ visible: true })
    .waitFor();
  const newlySaved = library.songs.find(entry => entry.title === "New workspace song");
  assert.ok(newlySaved);
  await page.waitForURL(`${url}/${encodeURIComponent(newlySaved.id)}`);
  await backToList(page);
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
  await page.evaluate(() => localStorage.setItem("xr18-song-research-job", "unrelated-running-job"));
  await button("Research song").click();
  const dialog = page.getByRole("dialog", { name: "Research song" });
  assert.equal(await dialog.getByLabel("Song title").inputValue(), "");
  assert.equal(await dialog.getByLabel("Artist", {exact: true}).inputValue(), "");
  assert.equal(await dialog.getByRole("region", {name: "Research progress"}).count(), 0);
  assert.equal(await dialog.getByLabel("What should Studio review?").count(), 0);
  await dialog
    .getByRole("textbox", { name: "Song title" })
    .fill("Researched song");
  await dialog.getByRole("textbox", { name: "Artist" }).fill("Test musician");
  await dialog
    .getByRole("button", { name: "Research song", exact: true })
    .click();
  await button("Review researched song").click();
  const freshJob = fullResearchRequests.at(-1);
  assert.equal(freshJob.song_id, undefined);
  assert.equal(freshJob.previous_job_id, undefined);
  assert.equal(freshJob.resume, undefined);
  assert.ok(!researchReads.includes("unrelated-running-job"));
  await expectSections("Researched song");
  await page
    .getByText("Unsaved changes", { exact: true })
    .filter({ visible: true })
    .waitFor();
  assert.equal(await page.getByText("Research timing may include estimates.", { exact: false }).count(), 0);
  await byButton(page, "Set the song tempo").click();
  await detailsDialog.waitFor();
  const missingTempo = page.locator("#song-base-bpm");
  assert.ok(await waitForFocus(missingTempo));
  assert.equal(await missingTempo.getAttribute("aria-invalid"), "true");
  await disclosure("Timing and sources").click();
  await disclosure("Sources and verification notes").waitFor();
  await page.keyboard.press("Escape");
  await byButton(page, "Set bars for section 1, Percussion intro").click();
  assert.ok(await waitForFocus(page.locator("#song-section-intro-bars")));
  assert.match(await summaries(page).first().ariaSnapshot(), /bar range unknown.*\[expanded\]/);
  await page.locator("#song-section-intro-bars").fill("7");
  await page.getByLabel("Lyrics for this section", {exact:false}).first().fill("My corrected opening line");
  await page.evaluate(() => localStorage.setItem("xr18-song-research-job", "another-song-job"));
  await button("Research song").click();
  await dialog.getByText("This review includes the last research log for this song.").waitFor();
  assert.equal(await dialog.getByLabel("Song title").inputValue(), "Researched song");
  assert.ok(await dialog.getByRole("button", {name:"Start review"}).isDisabled());
  await dialog.getByLabel("What should Studio review?").fill("Check the new opening length and vocal entrance.");
  await dialog.getByRole("button", {name:"Start review"}).click();
  await button("Review researched song").waitFor();
  const followup = fullResearchRequests.at(-1);
  assert.equal(followup.song_id, "researched");
  assert.equal(followup.previous_job_id, freshJob.job_id);
  assert.notEqual(followup.job_id, freshJob.job_id);
  assert.equal(followup.review_reason, "Check the new opening length and vocal entrance.");
  assert.equal(followup.current_song.arrangement.sections[0].bars, 7);
  assert.equal(followup.current_song.arrangement.sections[0].lyrics[0].text, "My corrected opening line");
  assert.deepEqual(followup.current_song.arrangement.sections[1].lyrics[0], verse.lyrics[0]);
  assert.ok(!researchReads.includes("another-song-job"));
  await page.close();

  library = structuredClone(initialLibrary);
  const linkedSong = makeSong("special / ? # %2F", "Song with a direct link");
  library = { ...library, songs: [...library.songs, linkedSong] };
  const linkedUrl = `${url}/${encodeURIComponent(linkedSong.id)}`;
  const links = await newClient();
  await links.goto(url);
  await byButton(links, linkedSong.title).click();
  await links.waitForURL(linkedUrl);
  const linkedHeading = links.getByRole("heading", { name: linkedSong.title, exact: true });
  await linkedHeading.waitFor();
  await links.reload();
  await linkedHeading.waitFor();
  assert.equal(await links.title(), "Songs · XR18 Studio");
  await links.goBack();
  await links.waitForURL(url);
  await byButton(links, linkedSong.title).waitFor();
  await links.goForward();
  await links.waitForURL(linkedUrl);
  await linkedHeading.waitFor();
  await byButton(links, "Play song").click();
  await live(links).filter({ hasText: "Playing saved song" }).waitFor({ state: "attached" });
  const linkedRun = session.run_id;
  const startsBeforeReload = commands.filter(command => command.action === "start").length;
  await links.reload();
  await live(links).filter({ hasText: "Playing saved song" }).waitFor({ state: "attached" });
  assert.equal(session.run_id, linkedRun);
  assert.equal(commands.filter(command => command.action === "start").length, startsBeforeReload);
  await stopButton(links).click();
  await links.close();

  const direct = await newClient({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  await direct.goto(linkedUrl);
  await direct.getByRole("heading", { name: linkedSong.title, exact: true }).waitFor();
  await byButton(direct, "Back to songs").tap();
  await direct.waitForURL(url);
  await direct.goto(`${url}/unknown-song`);
  await direct.getByText("This song could not be found in the saved library.", { exact: true }).waitFor();
  await byButton(direct, linkedSong.title).tap();
  await direct.waitForURL(linkedUrl);
  await direct.close();
  library = structuredClone(initialLibrary);

  await keyboardLoop(await newClient());
  await keyboardLoop(await newClient({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }));

  const phone = await newClient({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  await phone.goto(url);
  await byButton(phone, "New song").tap();
  const first = byButton(phone, "Add first section");
  await first.waitFor();
  assert.equal(await summaries(phone).count(), 0);
  await first.tap();
  assert.ok(await waitForFocus(phone.getByLabel("Name", { exact: true })));
  await byButton(phone, "Song details").tap();
  const phoneDetails = phone.getByRole("dialog", { name: "Song details", exact: true });
  const phoneTitle = phoneDetails.getByRole("textbox", { name: "Song title" });
  await phoneTitle.fill("Minimal rehearsal fixture");
  await noOverflow(phone);
  assert.ok(await phoneDetails.evaluate(el => el.clientWidth <= innerWidth - 20 && el.clientHeight <= innerHeight - 20));
  await byButton(phoneDetails, "Done").tap();
  await phoneDetails.waitFor({ state: "hidden" });
  await phone.getByRole("heading", { name: "Minimal rehearsal fixture", exact: true }).waitFor();
  await byButton(phone, "Song details").tap();
  assert.equal(await phoneTitle.inputValue(), "Minimal rehearsal fixture");
  await byButton(phoneDetails, "Save song").tap();
  await phoneDetails.waitFor({ state: "hidden" });
  await phone.locator(".song-save-state").getByText("Saved", { exact: true }).waitFor();
  await phone.locator(".feedback-toasts-page").getByText("Song saved.", { exact: true }).waitFor();
  await byButton(phone, "Play song").tap();
  await live(phone).filter({ hasText: "Playing saved song. Section 1, Intro." }).waitFor({ state: "attached" });
  await stopButton(phone).tap();
  await backToList(phone, "tap");
  await phone.getByRole("textbox", { name: "Search song library" }).fill("deliberately long title");
  await byButton(phone, longSong.title).tap();
  await summaries(phone).first().tap();
  const longBars = phone.locator(".song-section-editor").first().getByRole("spinbutton", { name: "Whole bars" });
  await longBars.tap();
  await longBars.fill("14");
  await noOverflow(phone);
  await byButton(phone, "Play draft").tap();
  await live(phone).filter({ hasText: "Playing draft. Section 2, Chorus." }).waitFor({ state: "attached" });
  const section20 = summaries(phone).nth(19);
  step(19);
  await section20.and(phone.locator("[aria-current=step]")).waitFor();
  await phone.screenshot({ path: fileURLToPath(new URL("mobile-following.png", output)) });
  assert.ok(await visibleBetweenControls(section20));
  assert.match(await section20.innerText(), /132 BPM.*3\/4/);
  const jump = byButton(phone, "Jump to playing section");
  await jump.waitFor();
  await noOverflow(phone);
  const scrollBeforeSwipe = await phone.evaluate(() => scrollY);
  const cdp = await phone.context().newCDPSession(phone);
  await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x: 180, y: 370 }] });
  for (const y of [400, 445, 490, 535, 580, 625]) {
    await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: 180, y }] });
    await new Promise((resolve) => setTimeout(resolve, 45));
  }
  await new Promise((resolve) => setTimeout(resolve, 160)); // Lift after the gesture has stopped, without a fling.
  await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  await cdp.detach();
  await phone.waitForFunction((earlier) => scrollY < earlier - 50, scrollBeforeSwipe);
  const browsedPosition = await phone.evaluate(() => new Promise((resolve) => {
    let last = scrollY;
    let idleFrames = 0;
    function settled() {
      idleFrames = last === scrollY ? idleFrames + 1 : 0;
      last = scrollY;
      if (idleFrames === 8) resolve(scrollY);
      else requestAnimationFrame(settled);
    }
    requestAnimationFrame(settled);
  }));
  step(22);
  const section23 = summaries(phone).nth(22).and(phone.locator("[aria-current=step]"));
  await section23.waitFor();
  assert.ok(await phone.evaluate(() => scrollY) <= browsedPosition + 1);
  assert.equal(await visibleBetweenControls(section23), false);
  await jump.tap();
  assert.ok(await visibleBetweenControls(section23));
  step(20);
  await summaries(phone).nth(20).and(phone.locator("[aria-current=step]")).waitFor();
  assert.ok(await visibleBetweenControls(summaries(phone).nth(20)));
  await stopButton(phone).tap();
  await byButton(phone, "Save song").tap();
  await phone.locator(".song-save-state").getByText("Saved", { exact: true }).waitFor();
  await backToList(phone, "tap");
  await byButton(phone, longSong.title).tap();
  let release;
  prepareGate = new Promise((resolve) => { release = resolve; });
  try {
    await byButton(phone, "Play song").tap();
    await phone.getByRole("status").filter({ hasText: /Preparing song/ }).waitFor();
    await byButton(phone, "Back to songs").tap();
    const search = phone.getByRole("textbox", { name: "Search song library" });
    await search.fill("deliberately long title");
    await byButton(phone, longSong.title).waitFor();
  } finally {
    prepareGate = undefined;
    release();
  }
  await phone.getByRole("status").filter({ hasText: /Preparing song/ }).waitFor({ state: "hidden" });
  await byButton(phone, longSong.title).tap();
  await live(phone).filter({ hasText: "Playing saved song" }).waitFor({ state: "attached" });
  assert.equal(session.song.arrangement.sections[0].bars, 14);
  const navigation = phone.getByRole("group", { name: "Playback", exact: true });
  const requestCount = commands.length;
  const playing = (index) => summaries(phone).nth(index).and(phone.locator("[aria-current=step]"));
  await byButton(navigation, "Previous section").tap();
  await playing(0).waitFor();
  assert.ok(await byButton(navigation, "Previous section").isDisabled());
  await byButton(phone, "Restart section").press("Enter");
  await byButton(navigation, "Next section").tap();
  await playing(1).waitFor();
  await summaries(phone).nth(3).tap();
  await playing(3).waitFor();
  await live(phone).filter({ hasText: "Count-in. Playing saved song." }).waitFor({ state: "attached" });
  step(3);
  assert.deepEqual(commands.slice(requestCount).filter(command => command.action === "jump-section")
    .map(command => command.section_id), [0, 0, 1, 3].map(index => longSong.arrangement.sections[index].id));
  await noOverflow(phone);
  await stopButton(phone).tap();
  await phone.close();

  for (const [width, height] of [[1024, 768], [844, 390], [720, 450]]) {
    const rehearsal = await newClient({ viewport: { width, height } });
    await rehearsal.goto(url);
    await rehearsal.getByRole("textbox", { name: "Search song library" }).fill("rehearsal fixture");
    await byButton(rehearsal, longSong.title).click();
    const controls = rehearsal.locator(".song-rehearsal");
    const before = await controls.getByRole("button", { name: "Play song" }).evaluate((el) => parseFloat(getComputedStyle(el).fontSize));
    await rehearsal.evaluate(() => {
      const root = document.documentElement;
      root.style.fontSize = `${parseFloat(getComputedStyle(root).fontSize) * 2}px`;
    });
    const after = await controls.getByRole("button", { name: "Play song" }).evaluate((el) => parseFloat(getComputedStyle(el).fontSize));
    assert.equal(after, before * 2);
    await noOverflow(rehearsal);
    const firstSummary = summaries(rehearsal).first();
    await firstSummary.press("Enter");
    await tabTo(rehearsal, rehearsal.locator(".song-section-editor").first().getByRole("spinbutton", { name: "Whole bars" }));
    await rehearsal.screenshot({ path: fileURLToPath(new URL(`scaled-${width}x${height}.png`, output)) });
    await byButton(rehearsal, "Play song").click();
    await live(rehearsal).filter({ hasText: "Playing saved song" }).waitFor({ state: "attached" });
    step(19);
    const active = summaries(rehearsal).nth(19).and(rehearsal.locator("[aria-current=step]"));
    await active.waitFor();
    if (!(await visibleBetweenControls(active))) {
      await rehearsal.screenshot({ path: fileURLToPath(new URL(`scaled-${width}x${height}-playing.png`, output)) });
      assert.fail(`Playing section is not fully in view at ${width} × ${height} with doubled text`);
    }
    await noOverflow(rehearsal);
    await stopButton(rehearsal).click();
    await rehearsal.close();
  }

  const reviewPage = await newClient();
  await reviewPage.addInitScript(() => localStorage.setItem("xr18-song-options", JSON.stringify({
    reference: false, click: false, voice: true, route: "right",
  })));
  reference.timing = "missing";
  await reviewPage.goto(url);
  await byButton(reviewPage, timingSong.title).click();
  const lyricWarning = byButton(reviewPage, "Review lyric timing for section 2, Edited verse");
  const chordWarning = byButton(reviewPage, "Review chord timing for section 2, Edited verse");
  await lyricWarning.waitFor();
  // Clean sections expose both lanes, too.
  assert.equal(await reviewPage.getByRole("button", { name: /Edit .* timing for section 4/ }).count(), 2);
  await lyricWarning.press("Enter");
  const review = reviewPage.getByRole("dialog", { name: /^Timeline · / });
  await review.getByText(/current arrangement needs a matching timing map/).waitFor();
  assert.equal(await review.getByRole("button", { name: "Research this section", exact: true }).count(), 0);
  await review.getByRole("button", { name: "Recover section timing" }).click();
  const reviewAlignment = reviewPage.getByRole("dialog", { name: "Edit alignment" });
  await reviewAlignment.getByText("Prepare an estimated grid to align the recording.").waitFor();
  assert.ok(await reviewAlignment.evaluate(el => el.contains(document.activeElement)));
  await byButton(reviewAlignment, "Close dialog").click();
  assert.equal(commands.filter(command => command.action === "timing-repair-start").length, 0);
  const preparedReference = reviewPage.waitForResponse(async (response) =>
    response.request().method() === 'POST' && response.request().postDataJSON()?.action === 'reference-status' &&
    response.ok() && (await response.json()).can_prepare_review === true);
  reference.can_prepare_review = true;
  await preparedReference;
  const referenceStarts = commands.filter(command => command.action === "reference-start").length;
  await chordWarning.click();
  const wave = review.locator(".tw-wave");
  await wave.waitFor({timeout: 8000}).catch(async (error) => {
    throw new Error(`${error.message}\nTimeline: ${await review.allTextContents()}\nRecent commands: ${commands.slice(-12).map(item => item.action)}`);
  });
  assert.equal(commands.filter(command => command.action === "reference-start").length, referenceStarts);
  delete reference.can_prepare_review;
  reference.timing = "unverified";
  assert.equal(await review.getByRole('button', { name: 'Accept', exact: true }).count(), 0);
  assert.equal(await review.getByRole('button', { name: 'Defer', exact: true }).count(), 0);
  assert.equal(await review.getByRole('button', { name: 'Listen', exact: true }).count(), 0);
  assert.equal(await review.getByLabel('Selected marker').inputValue(), 'chord-0');
  assert.equal(commands.filter(command => command.action === 'timing-repair-start').length, 0);
  const playback = review.getByRole("region", { name: "Playback and navigation" });
  const mixerWaveform = await wave.elementHandle();
  assert.equal(await playback.getByLabel("Listening output").inputValue(), "mixer");
  assert.equal(await review.locator("audio").count(), 0);
  for (let step = 0; step < 3; step++) await byButton(review, "Zoom in").click();
  await byButton(playback, "Play").click();
  await byButton(playback, "Pause").waitFor();
  for (const [seconds, min, max] of [[.15, .1, .2], [3, .49, .51], [7.85, .8, .9], [.15, .1, .2]]) {
    timelinePlayback.position.seconds = seconds;
    await reviewPage.waitForFunction(({ min, max }) => {
      const line = document.querySelector(".tw-playhead");
      const fraction = line.x1.baseVal.value / line.ownerSVGElement.viewBox.baseVal.width;
      return fraction >= min && fraction <= max;
    }, { min, max });
  }
  await byButton(review, "Zoom in").focus();
  await reviewPage.keyboard.press("Insert");
  const insert = reviewPage.getByRole("dialog", { name: "Insert at playhead" });
  await insert.waitFor();
  assert.equal(timelinePlayback.position.paused, true);
  await reviewPage.keyboard.press("Escape");
  await insert.waitFor({ state: "detached" });
  for (let step = 0; step < 3; step++) await byButton(review, "Zoom out").click();
  await byButton(playback, "Play").waitFor();
  await wave.press("ArrowRight");
  await playback.getByText("0.50s in recording", { exact: true }).waitFor();
  await byButton(playback, "Play").click();
  await byButton(playback, "Pause").waitFor();
  const loopReady = reviewPage.waitForResponse(response => response.request().method() === "POST" &&
    response.request().postDataJSON()?.action === "reference-timeline-start" && response.request().postDataJSON().loop);
  await byButton(playback, "Loop this bar").click();
  assert.equal((await loopReady).status(), 200);
  await playback.getByText(/Loop Bar 1/).waitFor();
  const loopRequest = commands.filter(command => command.action === "reference-timeline-start").at(-1);
  assert.equal(loopRequest.loop, true);
  assert.equal(loopRequest.start_seconds, 0);
  assert.equal(loopRequest.end_seconds, 2);
  assert.ok(await mixerWaveform.evaluate(node => node.isConnected));
  const auditionReady = reviewPage.waitForResponse(response => response.request().method() === "POST" &&
    response.request().postDataJSON()?.action === "reference-timeline-start" &&
    !response.request().postDataJSON().loop);
  await wave.locator('.tw-chord[data-marker="chord-0"] .tw-chord-label text').click({ button: "right" });
  assert.equal((await auditionReady).status(), 200);
  const auditionRequest = commands.filter(command => command.action === "reference-timeline-start").at(-1);
  assert.equal(auditionRequest.seconds, 0);
  assert.equal(auditionRequest.end_seconds, 2);
  const closePlayback = reviewPage.waitForResponse(response => response.request().method() === "POST" &&
    response.request().postDataJSON()?.action === "reference-timeline-stop");
  await reviewPage.keyboard.press("Escape");
  assert.equal((await closePlayback).status(), 200);
  assert.equal(timelinePlayback, undefined);
  await chordWarning.press("Enter");
  await wave.waitFor();
  await playback.getByLabel("Listening output").selectOption("browser");
  assert.ok(await playback.getByLabel("Listening speed").isVisible());
  await playback.getByLabel("Listening output").selectOption("mixer");
  const research = await checkResearchCard(review);
  const waveformBeforeResearch = await wave.elementHandle();
  const symbol = review.getByLabel("Chord symbol");
  const singleResearch = byButton(research, "Research this section");
  const combinedResearch = byButton(research, "Research these sections together");
  const reviewSuggestions = byButton(research, "Review suggestions");
  const beforeResearch = structuredClone(library);
  await singleResearch.press("Enter");
  await research.getByRole("status").filter({ hasText: "Listening to the fixture recording." }).waitFor();
  assert.ok(await singleResearch.isDisabled());
  assert.ok(await waveformBeforeResearch.evaluate(node => node.isConnected));
  await byButton(review, "Edit selected chord").click();
  await symbol.fill("F#");
  await symbol.press("Enter");
  await byButton(research, "Cancel research").click();
  await research.getByRole("status").filter({ hasText: "Research cancelled." }).waitFor();
  assert.equal(await symbol.inputValue(), "F#");

  researchStatus = "failed";
  await singleResearch.click();
  await research.getByRole("alert").filter({ hasText: "Fixture research failed." }).waitFor();
  assert.equal(await symbol.inputValue(), "F#");
  assert.ok(await waveformBeforeResearch.evaluate(node => node.isConnected));

  researchStatus = "ready";
  await combinedResearch.click();
  await reviewSuggestions.waitFor();
  assert.ok(await reviewSuggestions.isEnabled());
  assert.equal(await symbol.inputValue(), "F#");
  assert.ok(await waveformBeforeResearch.evaluate(node => node.isConnected));
  assert.equal(await review.locator(".modal-body").evaluate(body => body.scrollWidth > body.clientWidth), false);
  assert.equal(commands.filter(command => command.action === "timing-repair-timeline").length, 0);
  await reviewSuggestions.click();
  await byButton(research, "Cancel preview").waitFor();
  assert.deepEqual(await wave.locator(".tw-chord-label text").allTextContents(), ["Dm"]);
  assert.ok(await byButton(review, "Accept and save chords").isDisabled());
  await byButton(research, "Cancel preview").click();
  assert.equal(await symbol.inputValue(), "F#");
  await reviewSuggestions.click();
  await byButton(research, "Apply preview").click();
  assert.ok(await waveformBeforeResearch.evaluate(node => node.isConnected));
  assert.deepEqual(await wave.locator(".tw-chord-label text").allTextContents(), ["Dm"]);
  await byButton(review, "Undo edit").click();
  assert.deepEqual(await wave.locator(".tw-chord-label text").allTextContents(), ["F#"]);
  await byButton(review, "Undo edit").click();
  assert.deepEqual(await wave.locator(".tw-chord-label text").allTextContents(), ["D"]);
  assert.deepEqual(library, beforeResearch);
  await reviewPage.keyboard.press('Escape');
  assert.ok(await waitForFocus(chordWarning));
  await byButton(reviewPage, 'Review chord timing for section 3, Chorus').click();
  const resumed = reviewPage.getByRole('dialog', { name: /^Timeline · / });
  await resumed.locator('.tw-wave').waitFor();
  await resumed.getByLabel('Timeline section').selectOption('edited');
  await resumed.getByRole("heading", { name: /section 2, Edited verse/ }).waitFor();
  await resumed.locator(".tw-wave").waitFor();
  const resumedResearch = resumed.getByRole("region", { name: "Research new suggestions" });
  await byButton(resumedResearch, "Review suggestions").click();
  await byButton(resumedResearch, "Apply preview").click();
  const waveformBeforeSave = await resumed.locator('.tw-wave').elementHandle();
  const resumedPlayback = resumed.getByRole("region", { name: "Playback and navigation" });
  await byButton(resumedPlayback, "Play").click();
  await byButton(resumedPlayback, "Pause").waitFor();
  let finishReferenceRefresh;
  pendingReferenceRefresh = new Promise(resolve => { finishReferenceRefresh = resolve; });
  const refresh = reviewPage.waitForRequest(req => req.method() === 'POST' && req.url().endsWith('/api/songs') &&
    req.postDataJSON().action === 'reference-status' &&
    req.postDataJSON().song.arrangement.sections.find(s => s.id === 'edited').chords?.[0]?.timing_basis === 'transcription');
  await resumed.getByRole('button', { name: 'Accept and save chords', exact: true }).click();
  await refresh;
  assert.equal(timelinePlayback, undefined);
  assert.ok(await waveformBeforeSave.evaluate(node => node.isConnected), 'Reference refresh must keep the waveform mounted');
  finishReferenceRefresh();
  pendingReferenceRefresh = undefined;
  await byButton(reviewPage, 'Edit chord timing for section 2, Edited verse').waitFor({ state: 'attached' });
  await reviewPage.keyboard.press('Escape');
  assert.deepEqual(commands.filter(command => command.action === 'timing-repair-start').map(command => command.section_ids),
    [['edited'], ['edited'], ['previous', 'edited', 'next']]);
  const corrected = library.songs.find(item => item.id === timingSong.id);
  assert.deepEqual(corrected.arrangement.sections.map(section => [section.id, section.bars, section.lyrics]), timingSong.arrangement.sections.map(section => [section.id, section.bars, section.lyrics]));
  await byButton(reviewPage, 'Edit chord timing for section 4, Outro').click();
  const clean = reviewPage.getByRole('dialog', { name: /^Timeline · / });
  await clean.locator('.tw-wave').waitFor();
  assert.equal(await clean.getByLabel('Chord symbol').inputValue(), 'G');
  assert.equal(commands.filter(command => command.action === 'timing-repair-start').length, 3);
  await reviewPage.keyboard.press('Escape');
  await byButton(reviewPage, 'Back to songs').click();
  const closeReview = closePrompt(reviewPage);
  await closeReview.waitFor();
  await byButton(closeReview, 'Keep editing').click();
  await closeReview.waitFor({state: 'hidden'});
  await byButton(reviewPage, 'Song details').click();
  await reviewPage.getByRole('textbox', {name: 'Song title'}).fill('Edited after minor');
  await reviewPage.keyboard.press('Escape');
  await reviewPage.getByRole('link', {name: 'Shows', exact: true}).click();
  await closeReview.waitFor();
  reviewPage.once('dialog', dialog => dialog.dismiss());
  await byButton(closeReview, 'Close without a major revision').click();
  assert.ok(await closeReview.isVisible());
  rejectMajor = true;
  await byButton(closeReview, 'Save major revision').click();
  const reviewToast = closeReview.locator('.feedback-toast').filter({hasText: 'The song edits were saved, but the major revision'});
  await reviewToast.getByRole('alert').waitFor();
  await reviewToast.getByRole('button', { name: 'Dismiss notification' }).click();
  await reviewToast.waitFor({state: 'hidden'});
  assert.equal(library.songs.find(song => song.id === timingSong.id).title, 'Edited after minor');
  await byButton(closeReview, 'Save major revision').click();
  await closeReview.waitFor({state: 'hidden'});
  await reviewPage.waitForURL('**/#/shows');
  await reviewPage.close();

  const reviewPhone = await newClient({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  await reviewPhone.goto(url);
  await byButton(reviewPhone, 'Edited after minor').tap();
  await byButton(reviewPhone, 'Edit chord timing for section 4, Outro').tap();
  const phoneTimeline = reviewPhone.getByRole('dialog', { name: /^Timeline · / });
  await phoneTimeline.locator('.tw-wave').waitFor();
  await checkResearchCard(phoneTimeline);
  await noOverflow(reviewPhone);
  await reviewPhone.screenshot({ path: fileURLToPath(new URL('default-timeline-phone.png', output)) });
  await reviewPhone.keyboard.press('Escape');
  await byButton(reviewPhone, 'Review lyric timing for section 2, Edited verse').tap();
  const lyricReview = reviewPhone.getByRole('dialog', { name: /^Timeline · / });
  await lyricReview.locator('.tw-wave').waitFor();
  assert.equal(await lyricReview.getByLabel('Selected marker').inputValue(), 'lyric-0');
  await noOverflow(reviewPhone);
  const beforeAIRepair = structuredClone(library);
  const sectionRepairButton = byButton(lyricReview, 'Ask AI to fix this section');
  await sectionRepairButton.tap();
  const sectionRepairDialog = reviewPhone.getByRole('dialog', { name: 'AI repair · Edited verse' });
  await sectionRepairDialog.getByRole('textbox', { name: 'What would you like fixed?' }).fill('Check the lyric in this section');
  await byButton(sectionRepairDialog, 'Research fix').tap();
  await sectionRepairDialog.getByText('The recording grid places the lyric later.').waitFor();
  await sectionRepairDialog.getByRole('heading', { name: 'Proposed changes (1)' }).waitFor();
  assert.deepEqual(library, beforeAIRepair);
  await noOverflow(reviewPhone);
  await byButton(sectionRepairDialog, 'Dismiss proposal').tap();
  await sectionRepairDialog.getByRole('region', { name: 'Repair findings' }).waitFor({ state: 'hidden' });
  assert.deepEqual(library, beforeAIRepair);
  await reviewPhone.keyboard.press('Escape');
  await sectionRepairDialog.waitFor({ state: 'hidden' });
  await lyricReview.locator('.tw-wave').waitFor();
  await reviewPhone.keyboard.press('Escape');
  await lyricReview.waitFor({ state: 'hidden' });

  const songRepairButton = byButton(reviewPhone, 'Ask AI to fix song');
  await songRepairButton.tap();
  const songRepairDialog = reviewPhone.getByRole('dialog', { name: 'AI song repair' });
  await songRepairDialog.getByRole('textbox', { name: 'What would you like fixed?' })
    .fill('Keep the structure and remap the lyrics');
  await byButton(songRepairDialog, 'Research fix').tap();
  await songRepairDialog.getByText('Edited verse · bar 1, beat 3 · 1 s', { exact: true }).waitFor();
  assert.deepEqual(library, beforeAIRepair);
  await reviewPhone.screenshot({ path: fileURLToPath(new URL('ai-repair-review-phone.png', output)) });
  await byButton(songRepairDialog, 'Close').tap();
  await songRepairButton.tap();
  await byButton(songRepairDialog, 'Apply changes').tap();
  await songRepairDialog.waitFor({ state: 'hidden' });
  await reviewPhone.getByText('AI repair applied. You can recover the previous song from Version history.').waitFor();
  const repaired = library.songs.find(song => song.id === timingSong.id);
  assert.equal(repaired.arrangement.sections.find(section => section.id === 'edited').lyrics[0].start_seconds, 1);
  const gapPhone = await newClient({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  for (const [index, page] of [reviewPhone, await newClient(), await newClient(), await newClient(), gapPhone].entries()) {
    recoveryFitsTail = index === 2;
    measuredRecovery = index >= 3;
    conflictOnRecoveryApply = index === 1;
    recoveryReferenceRevision = "fixture-saved-grid";
    recoveryPreviewStart = index === 1 ? null : 22.25;
    reference.review = { edited_grid: { state: "pending", section_id: "edited",
      boundary_seconds: null, calibration: { offset_seconds: .621, bpm: 117 } } };
    if (measuredRecovery) {
      reference.review.edited_grid.state = "provisional";
      reference.section_gaps = [{previous: "edited", following: "next"}];
    }
    reference.status_revision = "fixture-edited-grid";
    reference.audio_sha256 = "fixture-waveform";
    await page.goto(url);
    await byButton(page, repaired.title).click();
    await byButton(page, "Review lyric timing for section 2, Edited verse").click();
    const timeline = page.getByRole("dialog", { name: /^Timeline · / });
    if (measuredRecovery) {
      await byButton(timeline, "Review gap between sections").click();
    } else {
      await timeline.getByRole("alert").filter({ hasText: /beat map rebuilt/ }).waitFor();
      await byButton(timeline, "Recover section timing").click();
    }
    const editGrid = page.getByRole("dialog", { name: "Edit alignment" });
    assert.match(await editGrid.getByLabel("Section to recover").locator("option:checked").textContent(), /Edited verse · bars/);
    const beforePreview = structuredClone(library);
    await byButton(editGrid, "Preview recovery").click();
    if (measuredRecovery) {
      await editGrid.getByText(/Use beats measured by the audio model/).waitFor();
      await editGrid.getByText(/Edited verse.*starts at 22\.25 s/).waitFor();
      await editGrid.getByText(/Extend Edited verse from 4 to 5 bars/).waitFor();
      await editGrid.getByLabel("Listen across the proposed section boundary").waitFor();
      assert.equal(await editGrid.locator('line.reference-wave-downbeat[data-preview="true"]').count(), 1);
      await editGrid.getByRole("combobox", {name: /Downbeat for /}).selectOption("0");
      await editGrid.getByText(/Extend .* from 2 to 3 bars/).waitFor();
    } else if (recoveryFitsTail) {
      await editGrid.getByText(/The remaining bars are fitted to the available recording time/).waitFor();
      assert.ok(await byButton(editGrid, "Apply recovery").isEnabled());
      assert.equal(await byButton(editGrid, "Pick downbeat on waveform").isVisible(), false);
      const adjust = editGrid.getByText("Adjust downbeat", { exact: true });
      await adjust.click();
      assert.ok(await byButton(editGrid, "Pick downbeat on waveform").isVisible());
      await adjust.click();
    } else {
      await editGrid.getByText(/Choose the first downbeat to continue/).waitFor();
      assert.equal(await byButton(editGrid, "Apply recovery").count(), 0);
      const pick = byButton(editGrid, "Pick downbeat on waveform");
      await pick.click();
      const waveform = editGrid.getByRole("group", { name: "Reference waveform with bar and beat grid" });
      await editGrid.getByText(/Click or tap the waveform at beat 1 of Edited verse/).waitFor();
      assert.equal(await waveform.getAttribute("data-picking"), "true");
      assert.equal(await waveform.evaluate(svg => getComputedStyle(svg).cursor), "crosshair");
      const guide = waveform.locator(".reference-wave-downbeat[data-preview=true]");
      if (recoveryPreviewStart !== null) {
        await guide.waitFor({ state: "attached" });
        await editGrid.getByText(/Guide at 22\.250 s/).waitFor();
        assert.equal(await editGrid.getByLabel("Zoom level", { exact: true }).textContent(), "4×");
        await byButton(editGrid, "Cancel picking").click();
        assert.equal(await waveform.getAttribute("data-picking"), "false");
        await pick.click();
      } else {
        assert.equal(await guide.count(), 0);
        assert.equal(await editGrid.getByLabel("Zoom level", { exact: true }).textContent(), "1×");
      }
      const point = await waveform.evaluate(svg => {
        const guide = svg.querySelector(".reference-wave-downbeat");
        const view = svg.viewBox.baseVal;
        const position = new DOMPoint(guide?.x1.baseVal.value ?? view.width / 2, view.height / 2)
          .matrixTransform(svg.getScreenCTM());
        return { x: position.x, y: position.y, visible: svg.contains(document.elementFromPoint(position.x, position.y)) };
      });
      assert.ok(point.visible, "Picking must scroll the waveform into view before the pointer click");
      if (page === reviewPhone) await page.touchscreen.tap(point.x, point.y);
      else await page.mouse.click(point.x, point.y);
      const selectedBoundary = await editGrid.getByLabel(/First downbeat of Edited verse/).inputValue();
      assert.ok(Number(selectedBoundary) > 0);
      if (recoveryPreviewStart !== null) assert.ok(Math.abs(Number(selectedBoundary) - recoveryPreviewStart) < 0.08);
      await editGrid.getByText(/Downbeat selected at .* Preview recovery below/).waitFor();
      assert.equal(await waveform.getAttribute("data-picking"), "false");
      await byButton(editGrid, "Preview recovery").click();
    }
    await editGrid.getByText(/0 → 12 mapped beats/).waitFor();
    assert.deepEqual(library, beforePreview);
    await noOverflow(page);
    if (conflictOnRecoveryApply) {
      const downbeats = commands.findLast(command => command.action === "reference-recovery-preview").downbeats;
      await byButton(editGrid, "Apply recovery").click();
      await editGrid.getByRole("alert").filter({ hasText: "The reference changed. Preview recovery again." }).waitFor();
      assert.equal(await byButton(editGrid, "Apply recovery").count(), 0);
      assert.deepEqual(library, beforePreview);
      await byButton(editGrid, "Preview recovery").click();
      await byButton(editGrid, "Apply recovery").waitFor();
      assert.deepEqual(commands.findLast(command => command.action === "reference-recovery-preview").downbeats, downbeats);
    }
    await byButton(editGrid, measuredRecovery ? "Apply bar counts and timing" : "Apply recovery").click();
    await timeline.locator(".tw-wave").waitFor();
    assert.equal(await timeline.getByLabel("Selected marker").inputValue(), "lyric-0");
    await byButton(timeline, "Accept and save lyrics").click();
    await timeline.getByText(/Lyrics accepted and saved/).waitFor();
    const laneSave = commands.findLast(command => command.action === "timing-repair-timeline-apply");
    assert.ok(laneSave.lyrics && !laneSave.chords);
    await noOverflow(page);
    await page.close();
  }
  delete reference.review;
  delete reference.status_revision;
  delete reference.audio_sha256;

  songLookupReady = false;
  const lookup = await newClient();
  await lookup.goto(new URL("#/setup?section=openai", url).href);
  const settings = lookup.getByRole("region", { name: "OpenAI song lookup settings" });
  await settings.getByLabel("Existing passphrase").fill("Fixture passphrase for migration");
  await byButton(settings, "Migrate saved key").click();
  await settings.getByLabel("Existing passphrase").waitFor({ state: "hidden" });
  assert.equal(await byButton(settings, "Lock").count(), 0);
  await settings.getByRole("link", { name: "Open Songs · research and arrange" }).click();
  await byButton(lookup, "Research song").click();
  await lookup.getByText("Provider charges can apply.", { exact: false }).waitFor();
  assert.equal(await lookup.getByText("shared trial limit", { exact: false }).count(), 0);
  await lookup.close();

  const assignmentPage = await newClient();
  await assignmentPage.goto(url);
  await assignmentPage.getByRole("row").filter({has: byButton(assignmentPage,"Fixture copy 3")})
    .getByRole("button",{name:/Song has unplaced lyrics/}).click();
  const bookReview=assignmentPage.getByRole("dialog",{name:"Song book · Fixture copy 3"});
  await bookReview.getByText("All lyrics already assigned to sections have playable starts.").waitFor();
  await bookReview.getByText("1 timed occurrence has the same words").click();
  await bookReview.getByText(/2\. Verse · line 1 · song bar/).waitFor();
  await byButton(bookReview,"Mark as duplicate").click();
  await bookReview.getByText(/Remove source line 45 from the saved chart/).waitFor();
  await byButton(bookReview,"Cancel").click();
  await bookReview.getByRole("combobox",{name:/source line 45/}).selectOption("intro");
  await byButton(bookReview,"Assign to draft").click();
  await bookReview.getByText("Source line 45 assigned to Percussion intro in the draft.").waitFor();
  await bookReview.getByText("No start time or beat is saved.",{exact:true}).waitFor();
  assert.equal(await bookReview.getByRole("combobox", {name:/source line 45/}).count(),0);
  await byButton(bookReview,"Save song").click();
  await assignmentPage.locator(".song-save-state").getByText("Saved",{exact:true}).waitFor();
  const assignedSong=library.songs.find(s=>s.id==="copy-3");
  const placedLyrics=structuredClone(assignedSong.arrangement.sections[1].lyrics);
  assert.equal(assignedSong.unplaced_lyrics,undefined);
  assert.deepEqual(assignedSong.arrangement.sections[0].lyrics,[{text:"A fixture line",line_number:45}]);
  assert.equal(assignedSong.arrangement.sections[1].lyrics[0].start_bar,1);
  await assignmentPage.reload();
  await byButton(assignmentPage,"Review song book warnings").click();
  await bookReview.getByRole("heading",{name:"1. Percussion intro"}).waitFor();
  assert.equal(await bookReview.getByText(/Awaiting a section/).count(),0);
  await byButton(bookReview,"Mark as duplicate").click();
  await byButton(bookReview,"Cancel").click();
  assert.equal(commands.some(c => c.action === "version-lyric-duplicate"),false);
  await byButton(bookReview,"Mark as duplicate").click();
  await byButton(bookReview,"Confirm duplicate").click();
  await bookReview.getByText("No outstanding song book warnings.").waitFor();
  assert.deepEqual(library.songs.find(s=>s.id==="copy-3").arrangement.sections[1].lyrics,placedLyrics);
  await assignmentPage.close();

  const cleanPage = await newClient({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
  await cleanPage.goto(new URL("#/songs/copy-1",url).href);
  await byButton(cleanPage,"Version history").click();
  await byButton(cleanPage,"Save major revision…").click();
  const checkpoint = cleanPage.getByRole("dialog",{name:"Save major revision?"});
  assert.equal(await checkpoint.getByRole("checkbox").isChecked(),false);
  await checkpoint.getByText(/0 unplaced lyrics and 1 unplaced chord/).waitFor();
  await checkpoint.getByRole("checkbox").check();
  await noOverflow(cleanPage);
  await byButton(checkpoint,"Save major revision").click();
  await checkpoint.waitFor({state:"hidden"});
  const reviewedMajor = commands.findLast(c=>c.action==="version-major");
  assert.equal(reviewedMajor.full_audio_review,true);
  assert.deepEqual(reviewedMajor.expected_unplaced,[["verse","chords",0]]);
  assert.equal(await byButton(cleanPage,"Review song book warnings").count(),0);
  await cleanPage.close();

  const exitPage = await newClient({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
  await exitPage.goto(new URL("#/songs/copy-1",url).href);
  const exitButton = byButton(exitPage,"Save and exit");
  const exitDialog = closePrompt(exitPage);
  const songWrites = () => commands.filter(c => c.action === "save" || c.action === "version-major");
  const beforeExit = songWrites().length;
  await exitButton.tap();
  assert.equal(await exitDialog.getByRole("checkbox").isChecked(),false);
  await exitDialog.getByRole("checkbox").check();
  await byButton(exitDialog,"Keep editing").tap();
  await exitDialog.waitFor({state:"hidden"});
  assert.ok(exitPage.url().endsWith("#/songs/copy-1"));
  await byButton(exitPage,"Back to songs").tap();
  await exitPage.waitForURL(url);
  assert.equal(songWrites().length,beforeExit);
  await byButton(exitPage,"Fixture copy 1").tap();
  await noOverflow(exitPage);
  await exitButton.tap();
  assert.equal(await exitDialog.getByRole("checkbox").isChecked(),false);
  await byButton(exitDialog,"Save major revision").tap();
  await exitPage.getByRole("textbox",{name:"Search song library"}).waitFor();
  assert.deepEqual(songWrites().slice(beforeExit).map(c=>[c.action,c.song_id]),[["version-major","copy-1"]]);

  await byButton(exitPage,"New song").tap();
  await byButton(exitPage,"Song details").tap();
  const exitDetails = exitPage.getByRole("dialog",{name:"Song details",exact:true});
  await exitDetails.getByRole("textbox",{name:"Song title"}).fill("Save and exit fixture");
  await byButton(exitDetails,"Done").tap();
  await exitButton.tap();
  rejectMajor = true;
  await byButton(exitDialog,"Save major revision").tap();
  await exitDialog.getByRole("alert").filter({hasText:"major revision could not be confirmed"}).waitFor();
  const exitSong = library.songs.find(s=>s.title==="Save and exit fixture");
  assert.ok(exitSong);
  await byButton(exitDialog,"Save major revision").tap();
  await byButton(exitPage,"Save and exit fixture").waitFor();
  const exitWrites = songWrites().slice(beforeExit + 1);
  assert.deepEqual(exitWrites.map(c=>c.action),["save","version-major","version-major"]);
  assert.ok(exitWrites.slice(1).every(c=>c.song_id===exitSong.id && c.revision===library.revision));
  await exitPage.close();

  assert.deepEqual(errors, []);
  assert.deepEqual(unexpected, []);
  console.log(
    "Songs browser acceptance passed, including reference controls and section timing review on desktop and mobile.",
  );
  }
} finally {
  await browser?.close();
  await server.close();
}
