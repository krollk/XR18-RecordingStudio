import { lyricTimeline } from "./lyric-timeline";
import { laneAccepted } from "./timing-acceptance";
import type { Song, SongSection } from "./song-types";

export type TimingKind = "lyrics" | "chords";
type TimingIssue = { index: number; label: string; reason: string; unplaced: boolean };
export type TimingWarnings = Record<TimingKind, TimingIssue[]> & { unplacedLyrics: number };

const lyricFields = [
  "text",
  "line_number",
  "start_seconds",
  "end_seconds",
  "start_bar",
  "start_beat",
];
const chordFields = [
  "chord",
  "bar",
  "beat",
  "start_seconds",
  "duration_beats",
  "timing_basis",
];

function record(value: unknown): Record<string, unknown> | undefined {
  return value && typeof value === "object"
    ? (value as Record<string, unknown>)
    : undefined;
}

// Research measurements are indexed in source order. An edit may change the
// meaning of an index even if the song still has the same number of entries.
function matchesSource(song: Song, kind: TimingKind, fields: string[]) {
  const source = record(song.source_map)?.sections;
  const sections = song.arrangement?.sections ?? [];
  if (!Array.isArray(source) || source.length !== sections.length) return false;
  return sections.every((section, index) => {
    const original = record(source[index]);
    if (
      !original ||
      original.name !== section.name ||
      original.bar_count !== section.bars ||
      original.start_bar !== section.start_bar ||
      original.start_seconds !== section.start_seconds
    )
      return false;
    const oldItems = original[kind];
    const items = section[kind] ?? [];
    return (
      Array.isArray(oldItems) &&
      oldItems.length === items.length &&
      items.every((item, i) => {
        const old = record(oldItems[i]);
        const current = record(item)!;
        return (
          old &&
          fields.every(
            (field) => (current[field] ?? null) === (old[field] ?? null),
          )
        );
      })
    );
  });
}

export function sectionTimingWarnings(song: Song, bypassSectionBpm = false) {
  const timeline = lyricTimeline(song, bypassSectionBpm);
  const isAccepted = (section: SongSection, kind: TimingKind) =>
    song._catalog ? section._timing_accepted?.includes(kind) : laneAccepted(song, section, kind);
  const accepted = new Map((song.arrangement?.sections || []).map(section => [section.id, {
    chords: isAccepted(section, "chords"), lyrics: isAccepted(section, "lyrics"),
  }]));
  const quality = song.audio_quality;
  const flagged = (measurements?: { index: number; status: string }[]) =>
    new Set(
      Array.isArray(measurements) ? measurements
        .filter(item => item?.status === "needs_review" || item?.status === "unmeasured")
        .map(item => item.index) : [],
    );
  const lyricFlags = flagged(
    matchesSource(song, "lyrics", lyricFields)
      ? quality?.lyric_measurements
      : undefined,
  );
  const chordFlags = flagged(
    matchesSource(song, "chords", chordFields)
      ? quality?.chord_measurements
      : undefined,
  );
  const warnings = new Map<string, TimingWarnings>();
  const get = (id: string) => {
    let entry = warnings.get(id);
    if (!entry) {
      entry = { lyrics: [], chords: [], unplacedLyrics: 0 };
      warnings.set(id, entry);
    }
    return entry;
  };
  const add = (
    sectionId: string,
    kind: TimingKind,
    index: number,
    label: string,
    start: number | null,
    flaggedByResearch: boolean,
    hasCoordinates: boolean,
    review?: { status: string; reasons: string[] },
  ) => {
    if (kind === "lyrics" && start === null) {
      // Accepting a lane can save a line without an onset.
      get(sectionId).unplacedLyrics++;
    } else if (accepted.get(sectionId)?.[kind]) return;
    const reasons: string[] = [];
    if (start === null) reasons.push(hasCoordinates
      ? "The saved start does not map to a playable beat in the arrangement."
      : "No start time or beat is saved.");
    if (review?.status === "unresolved")
      reasons.push(...(review.reasons?.length ? review.reasons : ["The saved timing review is unresolved."]));
    else if (flaggedByResearch) reasons.push("The research measurement flagged this timing for review.");
    if (reasons.length) get(sectionId)[kind].push({ index, label, reason: reasons.join(" "), unplaced: start === null });
  };
  timeline.lines.forEach(({ sectionId, index: row, line, start }, index) => {
    if (line.text?.trim())
      add(
        sectionId,
        "lyrics",
        row,
        line.text.trim(),
        start,
        !line.repair_position && lyricFlags.has(index),
        line.repair_position ? line.repair_position.start !== null : line.start_seconds != null || line.start_bar != null || line.start_beat != null,
        line.timing_review,
      );
  });
  timeline.chords.forEach(({ sectionId, index: row, chord, start }, index) => {
    if (chord.chord.trim())
      add(
        sectionId,
        "chords",
        row,
        chord.chord.trim(),
        start,
        !chord.repair_position && chordFlags.has(index),
        chord.repair_position ? chord.repair_position.start !== null : chord.start_seconds != null || chord.bar != null || chord.beat != null,
        chord.timing_review,
      );
  });
  return warnings;
}

export function hasUnassignedLyrics(song: Song) {
  return song._catalog ? song._has_unassigned_lyrics :
    Array.isArray(song.unplaced_lyrics) && song.unplaced_lyrics.some(line => typeof line?.text === "string" && line.text.trim());
}

export type UnplacedRow = [sectionId: string | null, lane: TimingKind, index: number];

export function unplacedSongRows(song: Song): UnplacedRow[] {
  const rows: UnplacedRow[] = [];
  if (Array.isArray(song.unplaced_lyrics)) song.unplaced_lyrics.forEach((line, i) => {
    if (typeof line?.text === "string" && line.text.trim()) rows.push([null, "lyrics", i]);
  });
  const timeline = lyricTimeline(song);
  for (const { sectionId, line, start, index } of timeline.lines)
    if (start === null && line.text?.trim()) rows.push([sectionId, "lyrics", index]);
  for (const { sectionId, chord, start, index } of timeline.chords)
    if (start === null && chord.chord.trim()) rows.push([sectionId, "chords", index]);
  return rows;
}

export function songBookStatus(song: Song) {
  if (hasUnassignedLyrics(song)) return "unplaced";
  if (!song.arrangement?.sections.length) return "neutral";
  const sections = sectionTimingWarnings(song);
  for (const warning of sections.values()) {
    if (warning.unplacedLyrics) return "unplaced";
  }
  return sections.size ? "warning" : "clear";
}
