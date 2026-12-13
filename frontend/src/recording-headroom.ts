import type { Status } from "./types";

// Native capture writes 24-bit PCM and queues up to 1024 frames per block.
// These are advisory estimates. Only the engine enforces the reserve.
export function headroom(s: Status, selected: number) {
  const inputs = (s.active || s.armed)?.channels.length ?? selected;
  const rate = inputs * s.sample_rate * 3;
  const seconds = s.storage_error || s.free_bytes == null || s.reserve_bytes == null || !(rate > 0)
    ? null : Math.floor(Math.max(0, s.free_bytes - s.reserve_bytes) / rate);
  const minutes = seconds == null ? null : Math.floor(seconds / 60);
  const engine = s.engine;
  const capacity = engine.capture_queue_capacity_blocks;
  const peak = engine.capture_queue_high_water_blocks;
  const sync = engine.capture_sync_max_ms;
  const live = s.engine_online && s.state === "recording";
  const warning = live && (engine.xruns > 0 || !!capacity &&
    ((peak != null && peak >= capacity * 0.75) ||
     (sync != null && sync >= capacity * 1024 * 500 / s.sample_rate)));
  return { seconds, minutes, warning, live, capacity, peak, sync };
}
