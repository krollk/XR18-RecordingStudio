import type {
  Song,
  SongPosition,
  SongSection,
  LyricLine,
  ChordEvent,
} from "./song-types";

type Span = {
  section: SongSection;
  start: number;
  end: number;
  pulses: number;
  bpm: number;
};
export type LyricEntry = {
  id: string;
  index: number;
  sectionId: string;
  line: LyricLine;
  start: number | null;
  end: number | null;
};
export type LyricTimeline = {
  sections: Span[];
  lines: LyricEntry[];
  timed: LyricEntry[];
  chords: ChordEntry[];
  timedChords: ChordEntry[];
};
export type ChordEntry = {
  id: string;
  index: number;
  sectionId: string;
  chord: ChordEvent;
  sustain?: { start: number; end: number };
  start: number | null;
  end: number | null;
};
const finite = (n: unknown): n is number =>
  typeof n === "number" && Number.isFinite(n);
const whole = (n: unknown): n is number =>
  finite(n) && Number.isInteger(n) && n > 0;
export function sectionPulses(song: Song, section: SongSection) {
  const [top, bottom] = (section.meter || song.meter || "")
    .split("/")
    .map(Number);
  return bottom === 8 && [6, 9, 12].includes(top) && song.pulse === "dotted"
    ? top / 3
    : top;
}

export function lyricTimeline(song: Song, bypassSectionBpm = false): LyricTimeline {
  const sections: Span[] = [];
  let bar = 0;
  let known = true;
  for (const section of song.arrangement?.sections || []) {
    const count = sectionPulses(song, section);
    if (!whole(section.bars) || !whole(count)) known = false;
    if (!known) continue;
    sections.push({
      section,
      start: bar,
      end: bar + section.bars!,
      pulses: count,
      bpm: (bypassSectionBpm ? song.bpm : section.bpm ?? song.bpm) ?? 120,
    });
    bar += section.bars!;
  }
  // Recorded-time spans stay in source order, even when the arrangement moves.
  const sources = sections
    .filter(
      ({ section: s }) =>
        whole(s.start_bar) &&
        whole(s.bar_count ?? s.bars) &&
        finite(s.start_seconds) &&
        finite(s.end_seconds) &&
        s.end_seconds > s.start_seconds,
    )
    .sort((a, b) => a.section.start_seconds! - b.section.start_seconds!);
  function sourceBar(seconds: number) {
    const span = sources.find(
      ({ section: s }) =>
        seconds >= s.start_seconds! && seconds <= s.end_seconds!,
    );
    if (!span) return null;
    const s = span.section;
    return (
      s.start_bar! -
      1 +
      ((seconds - s.start_seconds!) / (s.end_seconds! - s.start_seconds!)) *
        (s.bar_count ?? s.bars)!
    );
  }
  function secondsPosition(seconds: unknown, span: Span) {
    if (!finite(seconds) || seconds < 0) return null;
    const source = sourceBar(seconds),
      origin = span.section.start_bar;
    if (source !== null && whole(origin))
      return span.start + source - (origin - 1);
    // A manual map may have only timestamps and a known first downbeat.
    // Integrate the saved tempos/meters, never the current temporary offset.
    if (sources.length || !finite(song.first_downbeat_seconds)) return null;
    let time = song.first_downbeat_seconds;
    for (const s of sections) {
      const bpm = s.section.bpm ?? song.bpm;
      if (!finite(bpm) || bpm <= 0) return null;
      const secondsPerBar = (s.pulses * 60) / bpm,
        end = time + (s.end - s.start) * secondsPerBar;
      if (seconds >= time && seconds <= end)
        return s.start + (seconds - time) / secondsPerBar;
      time = end;
    }
    return null;
  }
  const lines: LyricEntry[] = (song.arrangement?.sections || []).flatMap(
    (section) =>
      section.lyrics.map((line, index) => {
        const span = sections.find((s) => s.section.id === section.id);
        if (!span)
          return {
            id: `${section.id}:${index}`,
            index,
            sectionId: section.id,
            line,
            start: null,
            end: null,
          };
        let start = secondsPosition(line.start_seconds, span);
        if (
          whole(line.start_bar) &&
          finite(line.start_beat) &&
          line.start_beat >= 1
        ) {
          const origin = whole(span.section.start_bar)
            ? span.section.start_bar - 1
            : span.start;
          const offsetBar = line.start_bar - 1 - origin;
          const destination = span.start + offsetBar;
          const onsetSpan = sections.find(
            (s) => destination >= s.start && destination < s.end,
          );
          if (onsetSpan && line.start_beat < onsetSpan.pulses + 1)
            start = destination + (line.start_beat - 1) / onsetSpan.pulses;
        }
        if (start !== null && (start < 0 || start >= span.end)) start = null;
        let end = secondsPosition(line.end_seconds, span);
        if (line.repair_position) {
          start = finite(line.repair_position.start) ? span.start + line.repair_position.start : null;
          end = finite(line.repair_position.end) ? span.start + line.repair_position.end : null;
          if (start !== null && (start < 0 || start >= span.end)) start = null;
        }
        if (end !== null && (start === null || end <= start)) end = null;
        return {
          id: `${span.section.id}:${index}`,
          index,
          sectionId: span.section.id,
          line,
          start,
          end,
        };
      }),
  );
  const timed = lines
    .filter((line) => line.start !== null && !!line.line.text?.trim())
    .sort((a, b) => a.start! - b.start!);
  for (let i = 0; i < timed.length; i++) {
    const line = timed[i],
      span = sections.find((s) => s.section.id === line.sectionId)!;
    // A missing ending lasts to the next timed line or the section boundary.
    // Cap overlaps so exactly one line is highlighted, including repeated text.
    line.end = Math.min(line.end ?? span.end, timed[i + 1]?.start ?? bar, bar);
  }
  const chords: ChordEntry[] = (song.arrangement?.sections || []).flatMap(
    (section) =>
      (section.chords || []).map((chord, index) => {
        const span = sections.find((s) => s.section.id === section.id);
        let start: number | null = null;
        if (span) {
          start = secondsPosition(chord.start_seconds, span);
          if (
            whole(chord.bar) &&
            finite(chord.beat) &&
            chord.beat >= 1 &&
            chord.beat < span.pulses + 1
          )
            start = span.start + chord.bar - 1 + (chord.beat - 1) / span.pulses;
          if (start !== null && (start < span.start || start >= span.end))
            start = null;
          if (chord.repair_position) {
            start = finite(chord.repair_position.start) ? span.start + chord.repair_position.start : null;
            if (start !== null && (start < span.start || start >= span.end)) start = null;
          }
        }
        return {
          id: `${section.id}:chord:${index}`,
          index,
          sectionId: section.id,
          chord,
          start,
          end:
            span && start !== null && finite(chord.repair_position?.end)
              ? Math.min(span.end, span.start + chord.repair_position!.end!)
              :
            span &&
            start !== null &&
            finite(chord.duration_beats) &&
            chord.duration_beats > 0
              ? Math.min(span.end, start + chord.duration_beats / span.pulses)
              : (span?.end ?? null),
        };
      }),
  );
  const timedChords = chords
    .filter((c) => c.start !== null)
    .sort((a, b) => a.start! - b.start!);
  timedChords.forEach((c, i) => {
    c.end = Math.min(c.end!, timedChords[i + 1]?.start ?? bar);
    const prior = timedChords[i - 1];
    if (c.chord.boundary_group && prior?.chord.boundary_group === c.chord.boundary_group &&
        prior.chord.chord === c.chord.chord && prior.end === c.start) {
      const sustain = prior.sustain ?? { start: prior.start!, end: prior.end! };
      sustain.end = c.end;
      prior.sustain = c.sustain = sustain;
    }
  });
  return { sections, lines, timed, chords, timedChords };
}

export function chordAt(
  timeline: LyricTimeline,
  position: SongPosition & { beat_fraction?: number },
) {
  return chordCueAt(timeline, position)?.id ?? null;
}

export function chordCueAt(
  timeline: LyricTimeline,
  position: SongPosition & { beat_fraction?: number },
) {
  if (position.phase !== "song") return null;
  const bar =
    position.song_bar -
    1 +
    (position.beat - 1 + (position.beat_fraction ?? 0)) / position.beats;
  let lo = 0,
    hi = timeline.timedChords.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (timeline.timedChords[mid].start! <= bar) lo = mid + 1;
    else hi = mid;
  }
  const chord = timeline.timedChords[lo - 1];
  if (!chord || !(bar < chord.end!)) return null;
  return {
    id: chord.id,
    sectionId: chord.sectionId,
    remaining: ((chord.sustain?.end ?? chord.end!) - bar) /
      ((chord.sustain?.end ?? chord.end!) - (chord.sustain?.start ?? chord.start!)),
  };
}

// Show the sounding chord plus changes within the line's playback interval.
// Placement is time-based; it never guesses a chord's position over a word.
export function chordsForLine(timeline: LyricTimeline, line: LyricEntry) {
  if (line.start === null || line.end === null) return [];
  return timeline.timedChords.filter(
    (c) => c.start! < line.end! && c.end! > line.start!,
  );
}

type ChartWord = {
  text: string;
  space: string;
  start: number;
  end: number;
  before: ChordEntry[];
  chords: ChordEntry[];
};

export type LyricChartRow = {
  line: LyricEntry;
  words: ChartWord[];
  before: ChordEntry[];
  changes: { entry: ChordEntry; fraction: number }[];
};

function chartWords(line: LyricLine, sectionStart: number): ChartWord[] {
  const text = line.text ?? "";
  const timings = line.word_timings;
  if (!timings?.length) return [];
  const tokens = [...text.matchAll(/[\p{L}\p{N}]+(?:['’][\p{L}\p{N}]+)*/gu)];
  if (tokens.length !== timings.length) return [];
  const normalize = (value: string) => value.toLowerCase().replaceAll("’", "'");
  const words: ChartWord[] = [];
  let previousEnd = 0;
  let previousBeatEnd = -Infinity;
  for (const [i, token] of tokens.entries()) {
    const timing = timings[i];
    if (
      !timing ||
      typeof timing.text !== "string" ||
      normalize(timing.text) !== normalize(token[0]) ||
      !finite(timing.start) ||
      !finite(timing.end) ||
      timing.end <= timing.start ||
      timing.start < previousBeatEnd
    )
      return [];
    // Keep opening punctuation with the following word and closing punctuation with the preceding one.
    const separator = text.slice(previousEnd, token.index);
    const [, closing, space, opening] = /^(\S*)(\s*)([\s\S]*)$/.exec(
      separator,
    )!;
    if (i > 0) words[i - 1].text += closing;
    words.push({
      text: (i === 0 ? separator : opening) + token[0],
      space: i === 0 ? "" : space,
      start: sectionStart + timing.start,
      end: sectionStart + timing.end,
      before: [],
      chords: [],
    });
    previousEnd = token.index + token[0].length;
    previousBeatEnd = timing.end;
  }
  words[words.length - 1].text += text.slice(previousEnd);
  return words;
}

export function sectionLyricChart(
  timeline: LyricTimeline,
  sectionId: string | null,
  repeatHeld = false,
) {
  const span = timeline.sections.find((s) => s.section.id === sectionId);
  const rows: LyricChartRow[] = timeline.lines
    .filter((line) => line.sectionId === sectionId)
    .map((line) => ({
      line,
      words: span ? chartWords(line.line, span.start) : [],
      before: [],
      changes: [],
    }));
  const tail: ChordEntry[] = [];
  function addLineChange(row: LyricChartRow, entry: ChordEntry) {
    const { start, end } = row.line;
    if (start === null || end === null || end <= start) return;
    row.changes.push({
      entry,
      fraction: Math.max(
        0,
        Math.min(1, (entry.start! - start) / (end - start)),
      ),
    });
  }
  if (!rows.some((row) => row.words.length)) {
    const seen = new Set<string>();
    for (const row of rows) {
      for (const chord of chordsForLine(timeline, row.line)) {
        if (!repeatHeld && seen.has(chord.id)) continue;
        addLineChange(row, chord);
        if (row.line.line.text?.trim()) seen.add(chord.id);
      }
    }
    return { rows, tail };
  }

  const intervals = rows
    .flatMap((row) => {
      const start = row.words[0]?.start ?? row.line.start;
      const end = row.words.at(-1)?.end ?? row.line.end;
      return start !== null && end !== null && row.line.line.text?.trim()
        ? [{ row, start, end }]
        : [];
    })
    .sort((a, b) => a.start - b.start);
  // A line-level cue can change before the previous sung word ends.
  // Give word evidence priority while leaving the whole-line playback cue alone.
  const byEvidence = [...intervals].sort((a, b) =>
    Number(!!b.row.words.length) - Number(!!a.row.words.length) || b.start - a.start,
  );
  for (const chord of timeline.timedChords) {
    const start = chord.start!;
    const interval = byEvidence.find(
      (item) => item.start <= start && start < item.end,
    );
    if (interval) {
      const { row } = interval;
      if (!row.words.length) {
        addLineChange(row, chord);
        continue;
      }
      const word = row.words.find((item) => start < item.end)!;
      (start < word.start ? word.before : word.chords).push(chord);
    } else if (chord.sectionId === sectionId) {
      const next = intervals.find((item) => start < item.start);
      (next?.row.before ?? tail).push(chord);
    }
  }
  if (repeatHeld) {
    for (const { row, start, end } of intervals) {
      if (row.words.length || end <= start) continue;
      const held = chordsForLine(timeline, row.line).find(chord => chord.start! < start);
      // The gap before this lyric already shows any chord that began there.
      if (held && !row.before.includes(held))
        row.changes.unshift({ entry: held, fraction: 0 });
    }
  }
  return { rows, tail };
}

export function lyricCueAt(
  timeline: LyricTimeline,
  position: SongPosition & { beat_fraction?: number },
) {
  if (position.phase !== "song") return null;
  const bar =
    position.song_bar -
    1 +
    (position.beat - 1 + (position.beat_fraction ?? 0)) / position.beats;
  // Binary search makes long lyric sheets cheap at animation-frame frequency.
  let lo = 0,
    hi = timeline.timed.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (timeline.timed[mid].start! <= bar) lo = mid + 1;
    else hi = mid;
  }
  const line = timeline.timed[lo - 1];
  return line ? { id: line.id, active: bar < line.end! } : null;
}

export function lyricAt(
  timeline: LyricTimeline,
  position: SongPosition & { beat_fraction?: number },
) {
  const cue = lyricCueAt(timeline, position);
  return cue?.active ? cue.id : null;
}
