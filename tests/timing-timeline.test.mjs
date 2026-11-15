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
const { snapTime, musicalLabel, moveMarker, addChord, removeChord } =
  await import(
    "data:text/javascript;base64," + Buffer.from(js).toString("base64")
  );
const segments = Array.from({ length: 8 }, (_, i) => ({
  start: 2 + i * 0.5,
  end: 2 + (i + 1) * 0.5,
  from: i / 4,
  to: (i + 1) / 4,
}));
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
test("moving a shared chord change adjusts the adjoining boundary without mutating history", () => {
  const before = draft();
  const after = moveMarker(before, "b", "start", 4.5);
  assert.equal(after.chords[0].end, 4.5);
  assert.equal(after.chords[1].start, 4.5);
  assert.equal(before.chords[0].end, 4);
  assert.equal(after.chords[1].end, 6);
});
test("add splits an interval, remove joins it, lyric drag leaves chord chart unchanged", () => {
  const before = draft(),
    added = addChord(before, "c", "E", 3, { segments, bars: 2 });
  assert.equal(added.chords.find((c) => c.id === "a").end, 3);
  assert.equal(added.chords.find((c) => c.id === "c").end, 4);
  assert.deepEqual(removeChord(added, "c"), before);
  assert.deepEqual(moveMarker(before, "l", "start", 3.5).chords, before.chords);
});
