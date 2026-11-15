import type { Song, SongSection } from "./song-types";
import { equalSongValue } from "./song-draft";

// Same saved-content projection as studio.timing_timeline.acceptance_snapshot.
// Research uncertainty stays in the rows; this records the owner's decision.
export function laneAccepted(song: Song, section: SongSection, kind: "chords" | "lyrics") {
  const fields = kind === "chords"
    ? ["chord", "bar", "beat", "start_seconds", "duration_beats"]
    : ["text", "start_seconds", "end_seconds", "start_bar", "start_beat"];
  const snapshot = {
    bars: section.bars ?? null, bpm: section.bpm || song.bpm,
    meter: section.meter || song.meter, pulse: song.pulse || "dotted",
    origin: section.start_bar ?? null,
    items: (section[kind] || []).map(item => {
      const row = item as unknown as Record<string, unknown>;
      return [...fields.map(key => row[key] ?? null), item.repair_position
        ? [item.repair_position.start, item.repair_position.end] : null];
    }),
  };
  return equalSongValue(section.timing_acceptance?.[kind]?.snapshot, snapshot);
}
