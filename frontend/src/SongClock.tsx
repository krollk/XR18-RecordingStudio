import { useEffect, useRef, useState } from "react";
import type { SongPosition } from "./song-types";
import type { DisplayPosition, SongClockFeed } from "./song-clock";

export function useSongPosition(
  feed: SongClockFeed,
  runId: string | undefined,
) {
  const [sample, setSample] = useState<{
    runId?: string;
    key: string;
    position: DisplayPosition | null;
  }>({ key: "", position: null });
  useEffect(() => {
    if (!runId) return;
    let animation = 0;
    const refresh = () => {
      const position = feed.read(runId);
      const key = position
        ? JSON.stringify([
            position.phase,
            position.song_bar,
            position.section_bar,
            position.beat,
            position.bpm,
            position.meter,
            position.offset,
            position.section_id,
            position.section_name,
            position.section_bars,
            position.upcoming,
            position.total_bars,
            position.count_in_bar,
            position.count_in_bars,
            position.omitted_cues,
            position.cue,
          ])
        : "";
      // Re-render the workspace only when a displayed beat/section value changes.
      setSample((previous) =>
        previous.runId === runId && (!position || previous.key === key)
          ? previous
          : { runId, key, position },
      );
      animation = requestAnimationFrame(refresh);
    };
    refresh();
    return () => cancelAnimationFrame(animation);
  }, [feed, runId]);
  return sample.runId === runId ? sample.position : null;
}

export function SongProgress({
  feed,
  runId,
  position,
  bars,
}: {
  feed: SongClockFeed;
  runId?: string;
  position?: SongPosition | null;
  bars: number;
}) {
  const element = useRef<HTMLProgressElement>(null);
  const fallback = useRef(position);
  fallback.current = position;
  useEffect(() => {
    let animation = 0;
    let hasClock = false;
    const refresh = () => {
      const clock = feed.read(runId);
      if (clock) hasClock = true;
      const p = clock || (!hasClock ? fallback.current : null);
      // Freeze on a lost connection instead of jumping back to an old status.
      if (element.current && (p || !runId)) {
        element.current.max = p?.section_bars || bars || 1;
        element.current.value =
          p?.phase === "song"
            ? p.section_bar -
              1 +
              (p.beat -
                1 +
                ("beat_fraction" in p ? Number(p.beat_fraction) : 0)) /
                p.beats
            : 0;
      }
      if (runId) animation = requestAnimationFrame(refresh);
    };
    refresh();
    return () => cancelAnimationFrame(animation);
  }, [feed, runId, bars]);
  return (
    <progress ref={element} max={bars || 1} aria-label="Section progress" />
  );
}
