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
  text: string;
  start: number | null;
  note: string;
};
export type TimelineDraft = {
  chords: TimelineChord[];
  lyrics: TimelineLyric[];
};
export type ChordPattern = {
  name: string; bars: number; meter: string; pulses: number;
  chords: { chord: string; from: number; to: number }[];
};
export type ChordCopySource = ChordPattern & { id: string; skipped: number };
export type ChordClipboard = { pattern: ChordPattern | null; onCopy: (pattern: ChordPattern) => void };
export type ChordCopyPreview = { chords: TimelineChord[]; start: number; end: number; error?: string };
export type TimelineData = TimelineDraft & {
  copy_sources?: ChordCopySource[];
  accepted?: { chords: boolean; lyrics: boolean };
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
  suggestions: { chord: string; reason: string }[];
};
export function musicalPosition(
  time: number,
  segments: Segment[],
): number | null {
  const s = segments.find(
    (s) => time >= s.start - 1e-8 && time <= s.end + 1e-8,
  );
  return s
    ? s.from + ((time - s.start) / (s.end - s.start)) * (s.to - s.from)
    : null;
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
): TimelineDraft {
  const chord = draft.chords.find((c) => c.id === id);
  if (!chord)
    return {
      ...draft,
      lyrics: draft.lyrics.map((l) =>
        l.id === id ? { ...l, start: time } : l,
      ),
    };
  const previous = draft.chords.find(
    (c) =>
      c.id !== id &&
      c.end !== null &&
      chord.start !== null &&
      Math.abs(c.end - chord.start) < 0.001,
  );
  const following = draft.chords.find(
    (c) =>
      c.id !== id &&
      c.start !== null &&
      chord.end !== null &&
      Math.abs(c.start - chord.end) < 0.001,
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
  const end =
    containing?.end ??
    (Number.isFinite(next) ? next : recordingTime(data.bars, data.segments));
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
export function removeChord(draft: TimelineDraft, id: string): TimelineDraft {
  const item = draft.chords.find((c) => c.id === id);
  return {
    ...draft,
    chords: draft.chords
      .filter((c) => c.id !== id)
      .map((c) =>
        item?.start !== null &&
        item?.end !== null &&
        c.end !== null &&
        Math.abs(c.end - item!.start!) < 0.001
          ? { ...c, end: item!.end }
          : c,
      ),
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
    let cursor = a;
    for (const segment of data.segments) {
      if (segment.end <= cursor) continue;
      if (segment.start > cursor + 1e-7) break;
      cursor = segment.end;
      if (cursor >= b - 1e-7) break;
    }
    if (cursor < b - 1e-7) return fail("A copied chord crosses a gap in the reference beats.");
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
