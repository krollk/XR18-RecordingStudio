import type { LyricLine, Song } from "./song-types";

/** Move one occurrence, keeping source line order when the destination has numbered lyrics. */
export function assignLyricToSection(song: Song, index: number, line: LyricLine, sectionId: string, fromSection?: string): Song {
  const arrangement = song.arrangement;
  const target = arrangement?.sections.find(section => section.id === sectionId);
  const origin = fromSection === undefined ? song.unplaced_lyrics : arrangement?.sections.find(section => section.id === fromSection)?.lyrics;
  if (!arrangement || !target || fromSection === sectionId || !Array.isArray(origin) || origin[index] !== line)
    return song;
  const rows = [...target.lyrics];
  const sourceNumber = line.line_number;
  const next = sourceNumber == null ? -1 : rows.findIndex(row => row.line_number != null && row.line_number > sourceNumber);
  // A repaired offset belongs to the original section. Keep absolute recording coordinates.
  const moved = { ...line };
  if (moved.repair_position?.start != null) delete moved.repair_position;
  if (moved.word_timings?.some(word => word.start != null || word.end != null)) {
    moved.word_timings = moved.word_timings.map(({ start: _start, end: _end, ...recordingWord }) => recordingWord);
  }
  rows.splice(next < 0 ? rows.length : next, 0, moved);
  const remaining = origin.filter((_, i) => i !== index);
  const updated = { ...song, arrangement: { ...arrangement,
    sections: arrangement.sections.map(section => {
      if (section === target) return { ...section, lyrics: rows };
      if (section.id === fromSection) return { ...section, lyrics: remaining };
      return section;
    }) } };
  if (fromSection === undefined) {
    if (remaining.length) updated.unplaced_lyrics = remaining;
    else delete updated.unplaced_lyrics;
  }
  return updated;
}

export function equalSongValue(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (
    a === null ||
    b === null ||
    typeof a !== "object" ||
    typeof b !== "object"
  )
    return false;
  if (Array.isArray(a) !== Array.isArray(b)) return false;
  const keys = Object.keys(a);
  return (
    keys.length === Object.keys(b).length &&
    keys.every(
      (key) =>
        Object.hasOwn(b, key) &&
        equalSongValue(a[key as keyof typeof a], b[key as keyof typeof b]),
    )
  );
}

type Difference = { field: string; saved: string; draft: string };
const songFields = {
  title: "Song title",
  artist: "Artist",
  recording: "Recording version",
  bpm: "Base BPM",
  key: "Key",
  meter: "Base meter",
  pulse: "Compound pulse",
} as const;
const sectionFields = {
  name: "Name",
  bars: "Whole bars",
  bpm: "BPM override",
  meter: "Meter override",
  spoken_label: "Spoken label",
} as const;

export function songDifferences(saved: Song, draft: Song): Difference[] {
  const differences: Difference[] = [];
  const add = (field: string, left: unknown, right: unknown) => {
    if (!equalSongValue(left, right))
      differences.push({
        field,
        saved: String(left ?? "—"),
        draft: String(right ?? "—"),
      });
  };
  for (const key of Object.keys(songFields) as (keyof typeof songFields)[])
    add(songFields[key], saved[key], draft[key]);
  const savedSections = saved.arrangement?.sections ?? [];
  const draftSections = draft.arrangement?.sections ?? [];
  if (
    !equalSongValue(
      savedSections.map((section) => section.id),
      draftSections.map((section) => section.id),
    )
  ) {
    const names = (sections: typeof savedSections) =>
      sections.map((section) => section.name).join(", ");
    differences.push({
      field: "Section order",
      saved: names(savedSections) || "No sections",
      draft:
        names(draftSections) === names(savedSections)
          ? "Reordered in draft"
          : names(draftSections) || "No sections",
    });
  }
  for (const id of new Set(
    [...savedSections, ...draftSections].map((section) => section.id),
  )) {
    const left = savedSections.find((section) => section.id === id);
    const right = draftSections.find((section) => section.id === id);
    const name = left?.name || right?.name || "Unnamed section";
    if (!left || !right) {
      add(
        `Section · ${name}`,
        left ? "Present" : "Absent",
        right ? "Present" : "Absent",
      );
      continue;
    }
    for (const key of Object.keys(
      sectionFields,
    ) as (keyof typeof sectionFields)[])
      add(`${name} · ${sectionFields[key]}`, left[key], right[key]);
    const {
      name: _ln,
      bars: _lb,
      bpm: _lp,
      meter: _lm,
      spoken_label: _ll,
      ...leftDetails
    } = left;
    const {
      name: _rn,
      bars: _rb,
      bpm: _rp,
      meter: _rm,
      spoken_label: _rl,
      ...rightDetails
    } = right;
    if (!equalSongValue(leftDetails, rightDetails))
      add(
        `${name} · lyrics, chords or source timing`,
        "Saved details",
        "Different in draft",
      );
  }
  if (!equalSongValue(saved.arrangement?.cues, draft.arrangement?.cues))
    add("Custom cues", "Saved cues", "Different in draft");
  const otherFields = new Set([...Object.keys(saved), ...Object.keys(draft)]);
  if (
    [...otherFields].some(
      (key) =>
        key !== "arrangement" &&
        !(key in songFields) &&
        !equalSongValue(saved[key as keyof Song], draft[key as keyof Song]),
    )
  )
    add("Source and timing metadata", "Saved details", "Different in draft");
  return differences;
}

export function invalidSongTempo(value?: number | null) {
  return value == null || !Number.isFinite(value) || value < 30 || value > 300;
}

export function invalidWholeBars(value?: number | null) {
  return (
    value == null || !Number.isInteger(value) || value < 1 || value > 10000
  );
}
