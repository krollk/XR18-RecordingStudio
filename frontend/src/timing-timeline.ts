export type Segment = { start: number; end: number; from: number; to: number };
export type TimelineChord = {
  id: string;
  chord: string;
  start: number | null;
  end: number | null;
  note: string;
  preserved?: boolean;
};
export type TimelineLyric = {
  id: string;
  index: number;
  source_index?: number | null;
  text: string;
  start: number | null;
  note: string;
  word_timings?: {text: string; start_seconds: number; end_seconds: number}[];
};
type ChordSuggestion = { chord: string; reason: string };
export type TimelineDraft = {
  chords: TimelineChord[];
  lyrics: TimelineLyric[];
  researchJobId?: string;
  suggestions?: ChordSuggestion[];
};
export type TimelineResearch = {
  chords: TimelineChord[] | null;
  lyrics: (Pick<TimelineLyric, "index" | "text" | "note" | "word_timings"> & { start: number })[];
  suggestions: ChordSuggestion[];
};
export type ChordPattern = {
  name: string; bars: number; meter: string; pulses: number;
  chords: { chord: string; from: number; to: number }[];
};
export type ChordCopySource = ChordPattern & { id: string; skipped: number };
export type ChordCopyPreview = { chords: TimelineChord[]; start: number; end: number; error?: string };
export type TimelineData = Pick<TimelineDraft, "chords" | "lyrics"> & {
  copy_sources?: ChordCopySource[];
  accepted?: { chords: boolean; lyrics: boolean };
  preserve_other_lane?: boolean;
  section_id: string;
  name: string;
  bars: number;
  pulses: number;
  bpm: number;
  meter: string;
  segments: Segment[];
  audio: string;
  start_seconds: number;
  end_seconds: number;
  peaks: number[];
  suggestions: ChordSuggestion[];
};
type TimingGrid = Pick<TimelineData, "segments" | "bars">;
const sharedEdgeTolerance = 0.001;
export type UnplacedMarker = { id: string; lane: "chords" | "lyrics" };

export function addLyric(draft: TimelineDraft, id: string, text: string, start: number): TimelineDraft {
  const lyrics = draft.lyrics.map(line => ({ ...line, source_index: lyricSource(line) }));
  const following = lyrics.findIndex(line => line.start !== null && line.start > start);
  lyrics.splice(following === -1 ? lyrics.length : following, 0,
    { id, index: 0, source_index: null, text, start, note: "Added in listening review" });
  return { ...draft, lyrics: lyrics.map((line, index) => ({ ...line, index })) };
}

export function lyricSource(line: TimelineLyric) {
  return line.source_index === undefined ? line.index : line.source_index;
}

export function unplaceMarkers(draft: TimelineDraft, ids: ReadonlySet<string>, grid: TimingGrid): TimelineDraft {
  const ends = new Map<string, number>();
  if (draft.chords.some(c => ids.has(c.id))) {
    const placed = draft.chords.filter(c => chordSpan(c, grid)).sort((a, b) => a.start! - b.start!);
    let previousKept: TimelineChord | undefined;
    for (const [i, chord] of placed.entries()) {
      const previous = placed[i - 1];
      if (previous && Math.abs(previous.end! - chord.start!) >= sharedEdgeTolerance) previousKept = undefined;
      if (ids.has(chord.id)) continue;
      if (previousKept && previous !== previousKept && chordSpan({start: previousKept.start, end: chord.start}, grid)) {
        ends.set(previousKept.id, chord.start!);
      }
      previousKept = chord;
    }
  }
  return {
    ...draft,
    chords: draft.chords.map(chord => {
      if (ids.has(chord.id)) return { ...chord, start: null, end: null };
      const end = ends.get(chord.id);
      return end === undefined ? chord : { ...chord, end };
    }),
    lyrics: draft.lyrics.map(line => ids.has(line.id) ? { ...line, start: null } : line),
  };
}

export function draftWithResearch(draft: TimelineDraft, research: TimelineResearch, jobId: string): TimelineDraft {
  const byIndex = new Map(research.lyrics.map(line => [line.index, line]));
  const lyrics = draft.lyrics.map(line => {
    const source = lyricSource(line);
    const proposal = source === null ? undefined : byIndex.get(source);
    if (!proposal || proposal.text !== line.text) return line;
    if (line.start === proposal.start && JSON.stringify(line.word_timings) === JSON.stringify(proposal.word_timings)) return line;
    return { ...line, start: proposal.start, note: proposal.note, word_timings: proposal.word_timings };
  });
  if (!research.chords?.length && lyrics.every((line, index) => line === draft.lyrics[index])) return draft;
  return { chords: research.chords ?? draft.chords, lyrics, researchJobId: jobId, suggestions: research.suggestions };
}

function positionInSegment(time: number, segment: Segment) {
  return segment.from + ((time - segment.start) / (segment.end - segment.start)) * (segment.to - segment.from);
}
export function musicalPosition(
  time: number,
  segments: Segment[],
): number | null {
  const s = segments.find(
    (s) => time >= s.start - 1e-8 && time <= s.end + 1e-8,
  );
  return s ? positionInSegment(time, s) : null;
}

// Saved onsets can start at a segment boundary only if mapped audio follows it.
function markerPosition(time: number, segments: Segment[], ending = false) {
  const segment = segments.find(s => s.start <= time && (time < s.end || (ending && time === s.end)));
  return segment ? positionInSegment(time, segment) : null;
}

function continuousEnd(start: number, segments: Segment[], limit = Infinity) {
  let cursor = start;
  for (const segment of segments) {
    if (segment.end <= cursor) continue;
    if (segment.start > cursor + 1e-7) break;
    cursor = segment.end;
    if (cursor >= limit - 1e-7) break;
  }
  return cursor;
}

export function chordSpan(chord: Pick<TimelineChord, "start" | "end">, grid: TimingGrid) {
  if (chord.start === null || chord.end === null || chord.end <= chord.start) return null;
  const from = markerPosition(chord.start, grid.segments);
  const to = markerPosition(chord.end, grid.segments, true);
  if (from === null || to === null || from < 0 || to <= from || to > grid.bars + 1e-8) return null;
  return continuousEnd(chord.start, grid.segments, chord.end) >= chord.end - 1e-7 ? { from, to } : null;
}

export function placementIssue(before: TimelineDraft, after: TimelineDraft, grid: TimingGrid) {
  const originals = new Map(before.chords.map(c => [c.id, c]));
  const placed: { chord: TimelineChord; from: number; to: number; changed: boolean }[] = [];
  for (const chord of after.chords) {
    const old = originals.get(chord.id);
    const changed = !old || old.start !== chord.start || old.end !== chord.end || old.chord !== chord.chord;
    const span = chordSpan(chord, grid);
    if (!span && changed) return `Choose a start and end for ${chord.chord || "this chord"} inside continuous mapped beats in the section.`;
    if (span) placed.push({ chord, changed, ...span });
  }
  placed.sort((a, b) => a.from - b.from);
  for (const [i, first] of placed.entries()) {
    for (let j = i + 1; j < placed.length && placed[j].from < first.to - 1e-8; j++) {
      const second = placed[j];
      if (first.changed || second.changed) return `${first.chord.chord} and ${second.chord.chord} would overlap. Choose a free beat or adjust their shared edge.`;
    }
  }
  const lyricStarts = new Map(before.lyrics.map(l => [l.id, l.start]));
  for (const lyric of after.lyrics) {
    if (lyric.start === null || lyric.start === lyricStarts.get(lyric.id)) continue;
    const pos = markerPosition(lyric.start, grid.segments);
    if (pos === null || pos < -1 || pos >= grid.bars) return "Place the lyric on a mapped beat in the section or its pickup bar.";
  }
  return "";
}
export function recordingTime(
  position: number,
  segments: Segment[],
): number | null {
  const s = segments.find(
    (s) => position >= s.from - 1e-8 && position <= s.to + 1e-8,
  );
  return s
    ? s.start + ((position - s.from) / (s.to - s.from)) * (s.end - s.start)
    : null;
}
export function snapTime(
  time: number,
  segments: Segment[],
  pulses: number,
  snap: string,
): number {
  const pos = musicalPosition(time, segments);
  if (snap === "free" || pos === null) return time;
  const units = pulses * (snap === "half" ? 2 : 1);
  return recordingTime(Math.round(pos * units) / units, segments) ?? time;
}
export function musicalLabel(
  time: number | null,
  data: Pick<TimelineData, "segments" | "pulses">,
): string {
  if (time === null) return "Unplaced";
  const pos = musicalPosition(time, data.segments);
  if (pos === null) return "Outside mapped beats";
  const bar = Math.floor(pos + 1e-8),
    beat = 1 + (pos - bar) * data.pulses;
  return `${bar < 0 ? "Pickup" : `Bar ${bar + 1}`} · beat ${Number(beat.toFixed(2))}`;
}
export function moveMarker(
  draft: TimelineDraft,
  id: string,
  edge: "start" | "end",
  time: number,
  grid?: TimingGrid,
): TimelineDraft {
  const chord = draft.chords.find((c) => c.id === id);
  if (!chord)
    return {
      ...draft,
      lyrics: draft.lyrics.map((l) =>
        l.id === id ? { ...l, start: time } : l,
      ),
    };
  const placed = !grid || chordSpan(chord, grid);
  if (grid && edge === "start" && !placed) {
    const mappedEnd = chordSpan({ start: time, end: chord.end }, grid) ? chord.end :
      grid.segments.find(s => s.start <= time && time < s.end)?.end ?? null;
    const next = Math.min(...draft.chords.flatMap(c =>
      c.id !== id && c.start !== null && c.start > time && chordSpan(c, grid) ? [c.start] : []));
    const end = mappedEnd === null ? null : Math.min(mappedEnd, next);
    const moved = { ...chord, start: time, end };
    return { ...draft, chords: draft.chords.map(c => c.id === id ? moved : c) };
  }
  const previous = draft.chords.find(
    (c) =>
      c.id !== id &&
      c.end !== null &&
      chord.start !== null &&
      Math.abs(c.end - chord.start) < sharedEdgeTolerance && (!grid || chordSpan(c, grid)),
  );
  const following = placed && draft.chords.find(
    (c) =>
      c.id !== id &&
      c.start !== null &&
      chord.end !== null &&
      Math.abs(c.start - chord.end) < sharedEdgeTolerance && (!grid || chordSpan(c, grid)),
  );
  return {
    ...draft,
    chords: draft.chords.map((c) => {
      if (c.id === id) return { ...c, [edge]: time };
      if (edge === "start" && previous?.id === c.id) return { ...c, end: time };
      if (edge === "end" && following?.id === c.id)
        return { ...c, start: time };
      return c;
    }),
  };
}
export function previewUnplacedMarker(draft: TimelineDraft, marker: UnplacedMarker, time: number, grid: TimingGrid) {
  const reject = (error: string) => ({ draft: null, error });
  let next: TimelineDraft;
  if (marker.lane === "lyrics") {
    if (!draft.lyrics.some(line => line.id === marker.id && line.start === null)) {
      return reject("This lyric is already placed.");
    }
    next = moveMarker(draft, marker.id, "start", time, grid);
  } else {
    const chord = draft.chords.find(item => item.id === marker.id);
    if (!chord || chordSpan(chord, grid)) return reject("This chord is already placed.");
    const placed = draft.chords.filter(item => chordSpan(item, grid));
    if (placed.some(item => Math.abs(time - item.start!) <= 1e-8)) {
      return reject("A chord already starts here. Drop inside it to split it.");
    }
    const containing = placed.find(item => item.start! < time && time < item.end!);
    next = containing ? {
      ...draft,
      chords: draft.chords.map(item => {
        if (item.id === chord.id) return { ...item, start: time, end: containing.end };
        if (item.id === containing.id) return { ...item, end: time };
        return item;
      }),
    } : moveMarker(draft, marker.id, "start", time, grid);
    const candidate = next.chords.find(item => item.id === marker.id)!;
    if (!chordSpan(candidate, grid)) {
      return reject(`Choose a start and end for ${chord.chord || "this chord"} inside continuous mapped beats in the section.`);
    }
  }
  const error = placementIssue(draft, next, grid);
  return error ? reject(error) : { draft: next, error: "" };
}

export function addChord(
  draft: TimelineDraft,
  id: string,
  chord: string,
  time: number,
  data: TimelineData,
): TimelineDraft {
  const containing = draft.chords.find(
    (c) =>
      c.start !== null && c.end !== null && c.start <= time && time < c.end,
  );
  const next = Math.min(
    ...draft.chords.flatMap((c) =>
      c.start !== null && c.start > time ? [c.start] : [],
    ),
  );
  const limit = containing?.end ?? Math.min(next, recordingTime(data.bars, data.segments) ?? Infinity);
  const end = Math.min(limit, continuousEnd(time, data.segments, limit));
  const chords = draft.chords
    .filter((c) => c.start === null || Math.abs(c.start - time) > 0.001)
    .map((c) => (c.id === containing?.id ? { ...c, end: time } : c));
  return {
    ...draft,
    chords: [
      ...chords,
      { id, chord, start: time, end, note: "Added in listening review" },
    ],
  };
}
export function previewChordCopy(source: ChordCopySource, data: TimelineData, bar: number): ChordCopyPreview {
  if (!Number.isInteger(bar) || bar < 1 || bar - 1 + source.bars > data.bars)
    return { chords: [], start: 0, end: 0, error: `The ${source.bars}-bar pattern does not fit from bar ${bar}. Choose an earlier bar or a shorter section.` };
  return previewChordPattern(source, data, bar - 1);
}

export function previewChordPattern(source: ChordPattern, data: TimelineData, offset: number): ChordCopyPreview {
  const fail = (error: string) => ({ chords: [], start: 0, end: 0, error });
  if (!source.chords.length) return fail("This section has no placed chords to copy.");
  if (source.meter !== data.meter || source.pulses !== data.pulses)
    return fail("Choose a section with the same time signature and beat unit.");
  if (offset < 0 || offset + source.bars > data.bars + 1e-8)
    return fail("The progression does not fit from this beat. Choose an earlier playhead position.");
  const start = recordingTime(offset, data.segments), end = recordingTime(offset + source.bars, data.segments);
  if (start === null || end === null) return fail("The destination range needs mapped reference beats.");
  const chords: TimelineChord[] = [];
  for (const [i, chord] of source.chords.entries()) {
    if (i && source.chords[i - 1].to > chord.from + 1e-8) return fail("The source chord regions overlap. Correct that section before copying it.");
    const a = recordingTime(offset + chord.from, data.segments), b = recordingTime(offset + chord.to, data.segments);
    if (a === null || b === null) return fail("A copied chord falls outside mapped reference beats.");
    if (continuousEnd(a, data.segments, b) < b - 1e-7) return fail("A copied chord crosses a gap in the reference beats.");
    chords.push({ id: `ghost-${i}`, chord: chord.chord, start: a, end: b, note: `Copied from ${source.name}` });
  }
  return { chords, start, end };
}

export function selectChordRange(chords: TimelineChord[], firstId: string, lastId: string) {
  const placed = chords.filter(c => c.start !== null).sort((a, b) => a.start! - b.start!);
  const first = placed.findIndex(c => c.id === firstId), last = placed.findIndex(c => c.id === lastId);
  return first < 0 || last < 0 ? [] : placed.slice(Math.min(first, last), Math.max(first, last) + 1);
}

export function captureChordPattern(chords: TimelineChord[], data: TimelineData): ChordPattern | null {
  const origin = chords[0]?.start;
  const offset = origin == null ? null : musicalPosition(origin, data.segments);
  if (offset === null || offset < 0) return null;
  const parts: ChordPattern["chords"] = [];
  for (const chord of chords) {
    if (chord.start === null || chord.end === null) return null;
    const a = musicalPosition(chord.start, data.segments), b = musicalPosition(chord.end, data.segments);
    if (a === null || b === null || a < offset - 1e-8 || b <= a || a < (parts.at(-1)?.to ?? 0) + offset - 1e-8) return null;
    parts.push({ chord: chord.chord, from: a - offset, to: b - offset });
  }
  const bars = parts.at(-1)!.to;
  const pattern = { name: data.name, meter: data.meter, pulses: data.pulses, bars, chords: parts };
  return previewChordPattern(pattern, data, offset).error ? null : pattern;
}

const progressionHeader = "XR18 chord progression v1";
const progressionColumns = "Chord\tStart beat\tEnd beat";
const beatNumber = /^(?:\d+(?:\.\d+)?|\.\d+)(?:e[+-]?\d+)?$/i;

export function formatChordProgression(pattern: ChordPattern): string {
  return [
    progressionHeader,
    `Time signature\t${pattern.meter}`,
    `Beats per bar\t${pattern.pulses}`,
    progressionColumns,
    ...pattern.chords.map(({ chord, from, to }) =>
      `${JSON.stringify(chord)}\t${from * pattern.pulses}\t${to * pattern.pulses}`),
  ].join("\n");
}

export function parseChordProgression(text: string): ChordPattern | null {
  if (text.length > 256 * 1024) return null;
  const [header, meterLine, pulseLine, columns, ...rows] = text.trim().split(/\r?\n/);
  if (header !== progressionHeader || columns !== progressionColumns || !rows.length || rows.length > 512) return null;
  const meter = /^Time signature\t([1-9]\d*\/[1-9]\d*)$/.exec(meterLine)?.[1];
  const pulses = Number(/^Beats per bar\t([1-9]\d*)$/.exec(pulseLine)?.[1]);
  if (!meter || !Number.isSafeInteger(pulses)) return null;

  const chords: ChordPattern["chords"] = [];
  let end = 0;
  for (const row of rows) {
    const fields = row.split("\t");
    if (fields.length !== 3 || !beatNumber.test(fields[1]) || !beatNumber.test(fields[2])) return null;
    const from = Number(fields[1]) / pulses, to = Number(fields[2]) / pulses;
    if (!Number.isFinite(from) || !Number.isFinite(to) || from < 0 || to <= from || from < end - 1e-8) return null;
    let symbol: unknown;
    try { symbol = JSON.parse(fields[0]); }
    catch { return null; }
    if (typeof symbol !== "string" || !symbol.trim() || symbol.trim() === "?" || symbol.trim().length > 32) return null;
    chords.push({ chord: symbol, from, to });
    end = to;
  }
  return { name: "clipboard", bars: end, meter, pulses, chords };
}

export function applyChordCopy(draft: TimelineDraft, preview: ChordCopyPreview, id: string): TimelineDraft {
  if (preview.error) return draft;
  const chords = draft.chords.flatMap(c => {
    if (c.start === null || c.end === null || c.end <= preview.start || c.start >= preview.end) return [c];
    return [
      ...(c.start < preview.start ? [{ ...c, end: preview.start }] : []),
      ...(c.end > preview.end ? [{ ...c, id: `${id}-tail-${c.id}`, start: preview.end }] : []),
    ];
  });
  chords.push(...preview.chords.map((c, i) => ({ ...c, id: `${id}-${i}` })));
  return { ...draft, chords: chords.sort((a, b) => (a.start ?? Infinity) - (b.start ?? Infinity)) };
}
