import { referenceSongPosition, type Anchor, type ReferenceInfo } from "./useReferencePlayback";
import { beatFor, beatLookaheadMs, type BeatAnchor, type BeatSchedule } from "./song-clock";
import type { Song } from "./song-types";

export function referenceBeatSchedule(song: Song, map: ReferenceInfo, cursor: NonNullable<ReferenceInfo["position"]>,
  now: number, sampledAt: number): BeatSchedule | null {
  const current = beatFor(referenceSongPosition(song, map));
  const projected = cursor.seconds + Math.max(0, now - sampledAt) / 1000;
  const at = (seconds: number) => sampledAt + (seconds - cursor.seconds) * 1000;
  const inRange = (atMs: number) => atMs > now && atMs <= now + beatLookaheadMs;
  const anchors: BeatAnchor[] = [];
  const count = cursor.count_in;
  if (current && count?.start !== undefined && count.end !== undefined && count.interval && count.beats > 0) {
    const tick = Math.max(0, Math.floor((projected - count.start) / count.interval) + 1);
    for (let i = tick, seconds = count.start + i * count.interval;
      seconds < count.end - 0.00005 && at(seconds) <= now + beatLookaheadMs;
      seconds = count.start + ++i * count.interval) {
      if (inRange(at(seconds))) anchors.push({ ...current, id: "count:" + count.start + ":" + i,
        beat: i % count.beats + 1, at_ms: at(seconds) });
    }
  }
  const anchorPosition = (anchor: Anchor) => referenceSongPosition(song, {
    ...map, position: { ...cursor, count_in: null, anchor },
  });
  // An unmapped region is a discontinuity. Wait for a fresh cursor on its other side.
  const gap = map.review?.unmapped_ranges?.find(range => range.end > projected);
  let first = 0, end = map.anchors.length;
  while (first < end) {
    const mid = (first + end) >>> 1;
    if (at(map.anchors[mid].seconds) <= now) first = mid + 1;
    else end = mid;
  }
  for (let i = first; i + 1 < map.anchors.length; i++) {
    const anchor = map.anchors[i], ms = at(anchor.seconds);
    if (ms > now + beatLookaheadMs || (gap && anchor.seconds >= gap.start)) break;
    if (!inRange(ms) || (count?.end !== undefined && anchor.seconds < count.end - 0.00005)) continue;
    const beat = beatFor(anchorPosition(anchor));
    if (beat) anchors.push({ ...beat, id: "reference:" + anchor.seconds + ":" + i, at_ms: ms });
  }
  // In mapped lead-in time the next confirmed downbeat can be queued with no current highlight.
  const firstBeat = anchors[0];
  const next = current ?? (firstBeat && { beat: 0, beats: firstBeat.beats, meter: firstBeat.meter });
  return next ? { current: next, anchors } : null;
}
