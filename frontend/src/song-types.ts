export type LyricLine = {
  word_timings?: {
    text: string;
    start_seconds: number;
    end_seconds: number;
    start?: number;
    end?: number;
  }[];
  repair_position?: {start: number | null; end: number | null};
  timing_review?: {status:string; reasons:string[]; job_id:string};
  text: string | null;
  line_number?: number;
  cue_bar?: number | null;
  start_seconds?: number | null;
  end_seconds?: number | null;
  start_bar?: number | null;
  start_beat?: number | null;
};
export type ChordEvent = {
  boundary_group?: string;
  repair_position?: {start: number | null; end: number | null};
  timing_review?: {status:string; reasons:string[]; job_id?:string};
  chord: string;
  bar: number | null;
  beat: number | null;
  start_seconds: number | null;
  timing_basis: "transcription" | "estimated";
  source_url: string | null;
  duration_beats?: number | null;
};
export type SongSection = {
  _timing_accepted?: ("chords" | "lyrics")[];
  timing_acceptance?: Partial<Record<"chords" | "lyrics", { basis: string; job_id: string; snapshot: unknown }>>;
  id: string;
  name: string;
  spoken_label: string;
  bars: number | null;
  bpm: number | null;
  meter: string | null;
  lyrics: LyricLine[];
  chords?: ChordEvent[];
  // Original recording coordinates survive arrangement edits and reordering.
  start_bar?: number | null;
  bar_count?: number | null;
  start_seconds?: number | null;
  end_seconds?: number | null;
};
export type SongCue = {
  id: string;
  section_id: string;
  bar: number | null;
  text: string;
};
export type Arrangement = { sections: SongSection[]; cues: SongCue[] };
export type Song = {
  _reference_stems?: { audio_sha256: string; generation: string };
  _catalog?: boolean;
  _has_unassigned_lyrics?: boolean;
  id: string;
  title: string;
  artist: string;
  recording: string;
  bpm: number | null;
  key: string | null;
  meter: string | null;
  pulse: "dotted" | "written";
  arrangement: Arrangement | null;
  duration_seconds?: number | null;
  first_downbeat_seconds?: number | null;
  sources?: { description: string; url: string }[];
  verification_notes?: string[];
  source_map?: unknown;
  unplaced_lyrics?: LyricLine[];
  audio_baseline_job_id?: string;
  audio_quality?: {
    source_manifest?: {audio_sha256?:string};
    status: string;
    all_timings_verified: boolean;
    lyric_measurements?: { index: number; status: string }[];
    chord_measurements?: { index: number; status: string }[];
    lyrics?: {line_number:number;status:string}[];
  };
  unresolved_timing_changes?: unknown[];
  unresolved_structure?: string[];
};
export type SongAudioAvailability = "missing" | "reference" | "stems";
export type SongLibrary = {
  version: number;
  reference_audio?: Record<string, SongAudioAvailability>;
  songs: Song[];
  revision: string;
  can_undo: boolean;
  can_redo: boolean;
  issues: Record<string, string[]>;
};
export type SavedSongDetail = {song: Song; revision: string; catalog?: SongLibrary};
export type SongPosition = {
  phase: "count-in" | "song" | "completed";
  song_bar: number;
  section_bar: number;
  beat: number;
  beats: number;
  bpm: number;
  meter: string;
  offset: number;
  section_id: string;
  section_name: string;
  section_bars: number;
  upcoming: string;
  total_bars: number;
  count_in_bar: number;
  count_in_bars: number;
  cue: string;
  audible_frame?: number;
  bar_frame?: number;
  beat_frame?: number;
  beat_frames?: number;
  omitted_cues?: number;
};
export type SongSession = {
  draft?: boolean;
  bypass_section_bpm?: boolean;
  reference?: boolean;
  run_id: string;
  song: Song;
  capture: boolean;
  warnings: string[];
  capture_key?: string;
};
export type SongOptions = {
  reference_source?: "master" | "stems";
  stems?: import("./stem-mix").StemLevels;
  bypass_section_bpm: boolean;
  reference: boolean;
  reference_volume: number;
  stop_at_end: boolean;
  record_tail_seconds: number;
  announcement_style: "one-bar";
  count_in: string;
  voice: boolean;
  voice_volume: number;
  click: boolean;
  click_volume: number;
  route: "mono" | "left" | "right";
};
export const meters = [
  "2/4",
  "3/4",
  "4/4",
  "5/4",
  "7/4",
  "6/8",
  "7/8",
  "9/8",
  "12/8",
];
export const id = () => crypto.randomUUID();
export const newSection = (): SongSection => ({
  id: id(),
  name: "Intro",
  spoken_label: "",
  bars: 8,
  bpm: null,
  meter: null,
  lyrics: [],
});
export const newSong = (): Song => ({
  id: id(),
  title: "Untitled song",
  artist: "",
  recording: "",
  bpm: 120,
  key: "",
  meter: "4/4",
  pulse: "dotted",
  arrangement: null,
});
export function ranges(song: Song) {
  let next: number | null = 1;
  return (song.arrangement?.sections || []).map((section) => {
    const start: number | null = next;
    const valid =
      section.bars !== null &&
      Number.isInteger(section.bars) &&
      section.bars > 0;
    const end: number | null =
      valid && start !== null ? start + section.bars! - 1 : null;
    next = end === null ? null : end + 1;
    return { section, start, end };
  });
}
export function safeSource(url: string) {
  try {
    const parsed = new URL(url);
    return (
      ["https:", "http:"].includes(parsed.protocol) &&
      !parsed.username &&
      !parsed.password
    );
  } catch {
    return false;
  }
}
