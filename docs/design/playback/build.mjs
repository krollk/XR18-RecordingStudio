import { mkdir, readFile, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import esbuild from "../../../frontend/node_modules/esbuild/lib/main.js";

const [input, output] = process.argv.slice(2);
if (
  !input ||
  !output ||
  !output.endsWith(".html") ||
  resolve(input) === resolve(output)
) {
  throw new Error(
    "Usage: node docs/design/playback/build.mjs <saved-playback-song.json> <preview.html>",
  );
}
const source = new URL("../../../frontend/src/", import.meta.url);
const module = await esbuild.build({
  entryPoints: [fileURLToPath(new URL("lyric-timeline.ts", source))],
  format: "esm",
  bundle: true,
  write: false,
});
const { lyricTimeline, sectionLyricChart } = await import(
  "data:text/javascript;base64," +
    Buffer.from(module.outputFiles[0].contents).toString("base64")
);
const song = JSON.parse(await readFile(input, "utf8"));
const timeline = lyricTimeline(song);
const indices = new Map(timeline.timedChords.map((entry, i) => [entry.id, i]));
const model = {
  title: song.title,
  chords: timeline.timedChords.map((c) => ({
    name: c.chord.chord,
    start: c.start,
    end: c.end,
  })),
  sections: timeline.sections.map((span) => {
    const section = span.section;
    const chart = sectionLyricChart(timeline, section.id);
    const lines = chart.rows
      .filter((row) => row.line.line.text?.trim())
      .map((row) => {
        const anchors = [];
        const add = (entries, word, anchor, fraction = 0) => {
          for (const entry of entries)
            anchors.push({
              chord: indices.get(entry.id),
              word,
              anchor,
              fraction,
            });
        };
        add(row.before, 0, "before");
        row.words.forEach((word, i) => {
          add(word.before, i, "before");
          add(word.chords, i, "word");
        });
        for (const change of row.changes)
          add([change.entry], 0, "line", change.fraction);
        const words = row.words.length
          ? row.words.map((w) => [w.space, w.text])
          : Array.from(row.line.line.text.matchAll(/(\s*)(\S+)/gu), (m) => [
              m[1],
              m[2],
            ]);
        return { start: row.line.start, end: row.line.end, words, anchors };
      });
    return {
      name: section.name,
      start: span.start,
      end: span.end,
      bpm: span.bpm,
      beats: span.pulses,
      meter: section.meter || song.meter,
      lines,
      tail: chart.tail.map((c) => indices.get(c.id)),
    };
  }),
};
if (!model.sections.length)
  throw new Error("This preview requires a mapped song arrangement.");
const [html, font, license, script] = await Promise.all([
  readFile(new URL("player.html.in", import.meta.url), "utf8"),
  readFile(new URL("assets/InterVariable.woff2", source)),
  readFile(new URL("../public/Inter-LICENSE.txt", source), "utf8"),
  readFile(new URL("player.js", import.meta.url), "utf8"),
]);
const page = html
  .replace("/*FONT_DATA*/", () => font.toString("base64"))
  .replace("/*PLAYER*/", () => script)
  .replace("/*FONT_LICENSE*/", () => license)
  .replace("/*CHART_DATA*/", () =>
    JSON.stringify(model).replaceAll("<", "\\u003c"),
  );
await mkdir(dirname(resolve(output)), { recursive: true });
await writeFile(output, page);
console.log(
  `Built ${output} · ${model.sections.length} sections · ${model.sections.at(-1).end} bars`,
);
