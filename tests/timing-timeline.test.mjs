import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "../frontend/node_modules/typescript/lib/typescript.js";
const js = ts.transpileModule(
  readFileSync(
    new URL("../frontend/src/timing-timeline.ts", import.meta.url),
    "utf8",
  ),
  {
    compilerOptions: {
      target: ts.ScriptTarget.ES2022,
      module: ts.ModuleKind.ES2022,
    },
  },
).outputText;
const { draftWithResearch, snapTime, musicalLabel, moveMarker, addChord, unplaceMarkers, previewChordCopy, applyChordCopy,
  captureChordPattern, previewChordPattern, previewUnplacedMarker, selectChordRange, chordSpan, placementIssue, formatChordProgression, parseChordProgression } =
  await import(
    "data:text/javascript;base64," + Buffer.from(js).toString("base64")
  );
const segments = Array.from({ length: 8 }, (_, i) => ({
  start: 2 + i * 0.5,
  end: 2 + (i + 1) * 0.5,
  from: i / 4,
  to: (i + 1) / 4,
}));
test("section research can supply word timings without moving any markers", () => {
  const line = { id: "lyric-0", index: 0, text: "Stay", start: 1, note: "Saved lyric" };
  const words = [{ text: "Stay", start_seconds: 1, end_seconds: 2 }];
  const draft = { chords: [], lyrics: [line] };
  const preview = draftWithResearch(draft, { chords: null, suggestions: [],
    lyrics: [{ ...line, word_timings: words }] }, "job");
  assert.deepEqual(preview.lyrics[0].word_timings, words);
  assert.equal(preview.researchJobId, "job");
  assert.equal(draft.lyrics[0].word_timings, undefined);
});
test("versioned clipboard text round-trips compound beat timing and rejects corrupt rows", () => {
  const pattern = {
    name: "Source", meter: "6/8", pulses: 2, bars: 2,
    chords: [{ chord: "B♭/D", from: 0, to: 0.25 }, { chord: "F7", from: 1.125, to: 2 }],
  };
  const text = formatChordProgression(pattern);
  assert.deepEqual(parseChordProgression(text.replaceAll("\n", "\r\n")), { ...pattern, name: "clipboard" });
  for (const invalid of [
    text.replace("v1", "v2"), text.replace('"F7"\t2.25', '"F7"\t0.25'),
    text.replace("2.25", "Infinity"), text.replace('"F7"', '"?"'),
    text.replace("2.25", "0x2"), text.replaceAll("\t", " "),
  ]) assert.equal(parseChordProgression(invalid), null, invalid);
});
test("beat, half-beat and free timing stay relative to the recording downbeat", () => {
  assert.equal(snapTime(2.31, segments, 4, "beat"), 2.5);
  assert.equal(snapTime(2.31, segments, 4, "half"), 2.25);
  assert.equal(snapTime(2.31, segments, 4, "free"), 2.31);
  assert.equal(musicalLabel(2.75, { segments, pulses: 4 }), "Bar 1 · beat 2.5");
});
test("compound meter and variable beat lengths interpolate musical subdivisions", () => {
  const s = [
    { start: 1, end: 1.7, from: 0, to: 0.5 },
    { start: 1.7, end: 2.5, from: 0.5, to: 1 },
  ];
  assert.equal(snapTime(1.4, s, 2, "half"), 1.35);
  assert.equal(snapTime(2.12, s, 2, "half"), 2.1);
  assert.equal(musicalLabel(1.7, { segments: s, pulses: 2 }), "Bar 1 · beat 2");
});
test("snapping never invents time inside a mapping gap", () => {
  const hole = segments.filter((_, i) => i !== 2);
  assert.equal(snapTime(3.2, hole, 4, "beat"), 3.2);
  assert.equal(
    musicalLabel(3.2, { segments: hole, pulses: 4 }),
    "Outside mapped beats",
  );
});
const draft = () => ({
  chords: [
    { id: "a", chord: "A", start: 2, end: 4 },
    { id: "b", chord: "D", start: 4, end: 6 },
  ],
  lyrics: [{ id: "l", index: 0, start: 3, text: "Fixture" }],
});
test("a dropped chord keeps its identity in open space and extends only to the next placed chord", () => {
  const before = draft();
  before.chords[0].end = 3;
  before.chords[1].start = 3.4;
  const card = { id: "unplaced", chord: "G7", start: null, end: null, note: "Saved chord", preserved: true };
  before.chords.push(card);
  const result = previewUnplacedMarker(before, { id: card.id, lane: "chords" }, 3.1, { bars: 2, segments });
  assert.equal(result.error, "");
  assert.deepEqual(result.draft.chords, [...before.chords.slice(0, 2), { ...card, start: 3.1, end: 3.4 }]);
  assert.equal(card.start, null);
  assert.equal(result.draft.lyrics, before.lyrics);
});

test("a chord card splits an occupied region and rejects an occupied start or unmapped time", () => {
  const before = draft();
  before.chords[1].end = 5;
  const card = { id: "unplaced", chord: "G7", start: null, end: null, note: "Saved chord" };
  before.chords.push(card);
  const grid = { bars: 2, segments: segments.filter(segment => segment.start !== 5) };
  const marker = { id: card.id, lane: "chords" };
  const result = previewUnplacedMarker(before, marker, 2.62, grid);
  assert.equal(result.error, "");
  assert.deepEqual(result.draft.chords, [
    { ...before.chords[0], end: 2.62 }, before.chords[1], { ...card, start: 2.62, end: 4 },
  ]);
  assert.equal(before.chords[0].end, 4);
  const occupied = previewUnplacedMarker(before, marker, 4, grid);
  assert.equal(occupied.draft, null);
  assert.match(occupied.error, /already starts here/);
  const unmapped = previewUnplacedMarker(before, marker, 5.25, grid);
  assert.equal(unmapped.draft, null);
  assert.match(unmapped.error, /continuous mapped beats/);
});

test("a lyric card changes only its onset and accepts a mapped pickup", () => {
  const before = draft();
  before.lyrics.push({ id: "unplaced", index: 1, text: "Unplaced line", start: null, note: "Saved lyric" });
  const grid = { bars: 2, segments: [{ start: 0, end: 2, from: -1, to: 0 }, ...segments] };
  const marker = { id: "unplaced", lane: "lyrics" };
  const result = previewUnplacedMarker(before, marker, 1.125, grid);
  assert.equal(result.draft.chords, before.chords);
  assert.deepEqual(result.draft.lyrics, [before.lyrics[0], { ...before.lyrics[1], start: 1.125 }]);
  assert.equal(previewUnplacedMarker(before, marker, 6, grid).draft, null);
});

test("moving a shared chord change adjusts the adjoining boundary without mutating history", () => {
  const before = draft();
  const after = moveMarker(before, "b", "start", 4.5);
  assert.equal(after.chords[0].end, 4.5);
  assert.equal(after.chords[1].start, 4.5);
  assert.equal(before.chords[0].end, 4);
  assert.equal(after.chords[1].end, 6);
});
test("deleting an inserted chord rejoins its neighbors, and unplacing a lyric only clears its onset", () => {
  const before = draft(),
    added = addChord(before, "c", "E", 3, { segments, bars: 2 });
  assert.equal(added.chords.find((c) => c.id === "a").end, 3);
  assert.equal(added.chords.find((c) => c.id === "c").end, 4);
  const unplaced = unplaceMarkers(added, new Set(["c", "l"]), { segments, bars: 2 });
  assert.equal(unplaced.chords.find(c => c.id === "a").end, 4);
  assert.deepEqual(unplaced.chords.find(c => c.id === "c"), {
    ...added.chords.find(c => c.id === "c"), start: null, end: null,
  });
  assert.equal(unplaced.lyrics[0].start, null);
  assert.deepEqual(moveMarker(before, "l", "start", 3.5).chords, before.chords);
});

test("range deletion follows recording order and preserves rests, unmapped beats and section edges", () => {
  const before = { chords: [
    {id:"c", start:3.4, end:4}, {id:"a", start:2, end:2.8},
    {id:"tray", start:null, end:null}, {id:"d", start:4, end:6}, {id:"b", start:2.8, end:3.4},
  ], lyrics:[] };
  const ends = (chords, ids, beats = segments) => Object.fromEntries(
    unplaceMarkers({...before, chords}, new Set(ids), {segments:beats, bars:2}).chords.map(c => [c.id, c.end]));
  assert.deepEqual(ends(before.chords, ["c","b"]), {a:4, b:null, c:null, d:6, tray:null});
  assert.equal(before.chords.find(c => c.id === "a").end, 2.8);
  for (const id of ["b","c","d"]) {
    const withRest = before.chords.map(c => c.id === id ? {...c, start:c.start+.1} : c);
    assert.equal(ends(withRest, ["b","c"]).a, 2.8);
  }
  assert.equal(ends(before.chords, ["b","c"], segments.filter(s => s.start !== 3)).a, 2.8);
  assert.equal(ends(before.chords, ["b","c","d"]).a, 2.8);
  assert.equal(ends(before.chords, ["a","b","c"]).d, 6);
});

const copySource = { id: 'verse-1', name: 'Verse 1', bars: 2, meter: '4/4', pulses: 4, skipped: 1,
  chords: [{ chord: 'G', from: 0, to: .5 }, { chord: 'C', from: .5, to: 1 }, { chord: 'D', from: 1, to: 2 }] };
const destination = { bars: 4, meter: '4/4', pulses: 4,
  segments: Array.from({ length: 16 }, (_, i) => ({ start: 10 + i*.75, end: 10+(i+1)*.75, from: i/4, to: (i+1)/4 })) };
test('ghost copy uses destination beats and chosen bar, not source recording timestamps',()=>{
  const preview=previewChordCopy(copySource,destination,2);
  assert.equal(preview.error,undefined);
  assert.deepEqual(preview.chords.map(c=>[c.chord,c.start,c.end]),[['G',13,14.5],['C',14.5,16],['D',16,19]]);
});
test('ghost copy refuses mismatched meter, overflow, source overlaps and gaps in mapped beats',()=>{
  assert.match(previewChordCopy(copySource,destination,4).error,/does not fit/);
  assert.match(previewChordCopy(copySource,{...destination,pulses:3,meter:'3/4'},1).error,/same time signature/);
  assert.match(previewChordCopy({...copySource,chords:[{chord:'G',from:0,to:2},{chord:'C',from:1,to:2}]},destination,1).error,/overlap/);
  assert.match(previewChordCopy(copySource,{...destination,segments:destination.segments.filter((_,i)=>i!==5)},2).error,/gap/);
});
test('applying ghosts replaces only the preview span and keeps the source, lyrics and unplaced chords intact',()=>{
  const before={chords:[{id:'hold',chord:'A',start:10,end:22},{id:'unplaced',chord:'F',start:null,end:null}],lyrics:[{id:'lyric',index:0,text:'Keep this line',start:14}]};
  const original=structuredClone(before), source=structuredClone(copySource);
  const copied=applyChordCopy(before,previewChordCopy(copySource,destination,2),'copy');
  assert.deepEqual(copied.chords.map(c=>[c.chord,c.start,c.end]),[['A',10,13],['G',13,14.5],['C',14.5,16],['D',16,19],['A',19,22],['F',null,null]]);
  assert.deepEqual(before,original);assert.deepEqual(copySource,source);assert.equal(copied.lyrics,before.lyrics);
  assert.equal(new Set(copied.chords.map(c=>c.id)).size,copied.chords.length);
});

test("a progression keeps fractional beat positions and gaps across tempos", () => {
  const first = { id: "first", chord: "E7", start: 2.25, end: 2.75 };
  const last = { id: "last", chord: "F", start: 3.25, end: 4 };
  const outside = { id: "outside", chord: "G", start: 4, end: 5 };
  const selection = selectChordRange([outside, last, first], "last", "first");
  const pattern = captureChordPattern(selection, { name: "Intro", meter: "4/4", pulses: 4, bars: 2, segments });
  const preview = previewChordPattern(pattern, destination, 0.5);
  assert.deepEqual(preview.chords.map(({ chord, start, end }) => [chord, start, end]), [
    ["E7", 11.5, 12.25],
    ["F", 13, 14.125],
  ]);
  assert.match(previewChordPattern(pattern, destination, 3.75).error, /does not fit/);
  assert.equal(captureChordPattern([first, { ...last, end: null }], { ...destination, segments }), null);
});

test("edits reject an invalid shared boundary and distinguish mapped starts from ends", () => {
  const before = draft();
  const grid = { bars: 2, segments };
  const crossing = moveMarker(before, "b", "start", 1.5, grid);
  assert.match(placementIssue(before, crossing, grid), /continuous mapped beats/);
  const moved = moveMarker(before, "b", "start", 4.5, grid);
  assert.equal(placementIssue(before, moved, grid), "");
  assert.equal(moved.chords[0].end, 4.5);

  const gap = { ...grid, segments: segments.filter((_, i) => i !== 2) };
  assert.deepEqual(chordSpan({ start: 2, end: 3 }, gap), { from: 0, to: 0.5 });
  assert.equal(chordSpan({ start: 3, end: 3.5 }, gap), null);
  assert.equal(chordSpan({ start: 2.5, end: 4 }, gap), null);
});

test("an unresolved chord is placed using a mapped ending without altering other unresolved chords", () => {
  const grid = { bars: 2, segments };
  const unresolved = { id: "unresolved", chord: "E5", start: null, end: null };
  const untouched = { id: "untouched", chord: "F", start: null, end: 4 };
  const before = { chords: [unresolved, untouched, draft().chords[1]], lyrics: [] };
  const placed = moveMarker(before, "unresolved", "start", 3.5, grid);
  assert.deepEqual(placed.chords[0], { ...unresolved, start: 3.5, end: 4 });
  assert.equal(placementIssue(before, placed, grid), "");
  assert.equal(placed.chords[1], untouched);
  const collision = moveMarker(before, "unresolved", "start", 4.5, grid);
  assert.match(placementIssue(before, collision, grid), /would overlap/);
});

test("repairing an unplaced chord ending keeps a placed chord across the gap", () => {
  const grid = { bars: 2, segments: segments.filter((_, i) => i !== 2) };
  const first = { id: "first", chord: "E5", start: 2, end: 3.5 };
  const second = { id: "second", chord: "F", start: 3.5, end: 4 };
  const before = { chords: [first, second], lyrics: [] };
  const after = moveMarker(before, "first", "end", 3, grid);
  assert.deepEqual(after.chords, [{ ...first, end: 3 }, second]);
  assert.equal(placementIssue(before, after, grid), "");
});
