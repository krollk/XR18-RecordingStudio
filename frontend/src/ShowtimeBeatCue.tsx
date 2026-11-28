import { useLayoutEffect, useRef, useState } from "react";
import type { Beat, BeatSchedule } from "./song-clock";

export type StageBeatSchedule = { epoch: string; validUntil?: number; schedule: BeatSchedule | null };
export type NativeBeatBridge = { beatClockMs?: () => number; updateBeatCue?: (json: string) => void };

export function clearNativeBeat(bridge: NativeBeatBridge | undefined) {
  try { bridge?.updateBeatCue?.("null"); }
  catch { /* Browser cue remains available when the bridge closes. */ }
}

export function ShowtimeBeatCue({ fallback, read, bridge }: {
  fallback: Beat;
  read: () => StageBeatSchedule;
  bridge?: NativeBeatBridge;
}) {
  const [native, setNative] = useState(false);
  const [display, setDisplay] = useState<Beat & { synchronized: boolean }>(() => ({ ...fallback, synchronized: false }));
  const latest = useRef({ fallback, read });
  latest.current = { fallback, read };
  useLayoutEffect(() => {
    let frame = 0, lastPublish = -Infinity;
    let prior: Beat | undefined;
    let nativeBeat: Beat | undefined;
    let lastDisplay: (Beat & { synchronized: boolean }) | undefined;
    let lastEpoch = "", lastSync = false;
    const tick = () => {
      const { epoch, schedule, validUntil } = latest.current.read();
      const now = performance.now(), synchronized = schedule !== null;
      const newEpoch = epoch !== lastEpoch;
      // Hold the last verified beat while paused or while the timing feed is unavailable.
      const beat = schedule?.current ?? prior ?? latest.current.fallback;
      if (schedule) prior = schedule.current;
      if (lastDisplay?.beat !== beat.beat || lastDisplay.beats !== beat.beats ||
        lastDisplay.meter !== beat.meter || lastDisplay.synchronized !== synchronized) {
        lastDisplay = { ...beat, synchronized };
        setDisplay(lastDisplay);
      }
      if (bridge?.beatClockMs && bridge.updateBeatCue && (newEpoch || lastSync !== synchronized || now - lastPublish >= 125)) {
        lastPublish = now;
        try {
          const before = performance.now();
          const monotonic = bridge.beatClockMs();
          const after = performance.now();
          if (Number.isFinite(monotonic) && monotonic > 0) {
            // The synchronous call samples somewhere between the two JS reads.
            const offset = monotonic - (before + after) / 2;
            const stable = !!schedule && validUntil !== undefined && validUntil > after && after - before < 4;
            if (stable) nativeBeat = beat;
            bridge.updateBeatCue(JSON.stringify({ ...(nativeBeat ?? latest.current.fallback), epoch,
              synchronized: stable,
              valid_until_ms: stable ? validUntil + offset : undefined,
              anchors: stable ? schedule.anchors.filter(anchor => anchor.at_ms > after)
                .map(anchor => ({ ...anchor, at_ms: anchor.at_ms + offset })) : [],
            }));
            setNative(true);
          } else {
            clearNativeBeat(bridge);
            setNative(false);
          }
        } catch {
          clearNativeBeat(bridge);
          setNative(false);
        }
      }
      lastEpoch = epoch;
      lastSync = synchronized;
      frame = requestAnimationFrame(tick);
    };
    tick();
    return () => {
      cancelAnimationFrame(frame);
      clearNativeBeat(bridge);
    };
  }, [bridge]);
  if (native) return null;
  return <div className="showtime-beat-cue" role="group"
    aria-label={"Beat cue · " + display.meter + (display.synchronized ? "" : " · Timing unavailable")}
    data-synchronized={display.synchronized}>
    {Array.from({ length: display.beats }, (_, index) => <span key={index} data-downbeat={index === 0}
      aria-current={display.beat === index + 1 || undefined}>{index + 1}</span>)}
  </div>;
}
