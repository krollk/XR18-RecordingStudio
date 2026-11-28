import type { SongPosition } from "./song-types";

type Frame = {
  type: "song-clock";
  run_id: string;
  sequence: number;
  sampled_ms: number;
  sample_rate: number;
  position: SongPosition & {
    audible_frame: number;
    bar_frame: number;
    beat_frames: number;
  };
  planned?: Frame["position"][];
};
export type DisplayPosition = SongPosition & { beat_fraction: number };
export type Beat = Pick<SongPosition, "beat" | "beats" | "meter">;
export type BeatAnchor = Beat & { id: string; at_ms: number };
export type BeatSchedule = { current: Beat; anchors: BeatAnchor[] };
export const beatLookaheadMs = 650;

export function beatFor(position: SongPosition | null): Beat | null {
  if (!position || position.phase === "completed" || !Number.isInteger(position.beats) || position.beats < 1 ||
    !Number.isInteger(position.beat) || position.beat < 1 || position.beat > position.beats) return null;
  return { beat: position.beat, beats: position.beats, meter: position.meter };
}

// Audio-frame anchors are transient, independent of the large application status.
// Local interpolation is bounded to the confirmed bar and expires after 250 ms.
export class SongClockFeed {
  private frame: Frame | null = null;
  private received = 0;
  private projected = 0;
  private samples: { offset: number; rtt: number }[] = [];
  private pings = new Set<number>();
  constructor(private now = () => performance.now()) {}

  syncRequest() {
    const client_ms = this.now();
    if (this.pings.size >= 4) this.pings.clear();
    this.pings.add(client_ms);
    return { type: "song-clock-ping", client_ms };
  }

  observeOffset(offset: number, rtt: number) {
    if (Number.isFinite(offset) && rtt >= 0 && rtt < 1000) {
      this.samples.push({ rtt, offset });
      this.samples = this.samples.slice(-8);
    }
  }

  receive(message: unknown): boolean {
    if (!message || typeof message !== "object" || !("type" in message))
      return false;
    const m = message as Record<string, unknown>;
    if (m.type === "song-clock-sync") {
      const sent = m.client_ms,
        server = m.server_ms;
      if (
        typeof sent !== "number" ||
        !this.pings.delete(sent) ||
        typeof server !== "number" ||
        !Number.isFinite(server)
      )
        return true;
      const rtt = this.now() - sent;
      if (rtt >= 0 && rtt < 1000) {
        this.samples.push({ rtt, offset: sent + rtt / 2 - server });
        this.samples = this.samples.slice(-8);
      }
      return true;
    }
    if (m.type !== "song-clock") return false;
    if (m.run_id === null) {
      this.frame = null;
      this.projected = 0;
      return true;
    }
    const f = message as Frame;
    const p = f.position;
    if (
      typeof f.run_id !== "string" ||
      !Number.isInteger(f.sequence) ||
      f.sequence < 0 ||
      !p ||
      ![
        f.sampled_ms,
        f.sample_rate,
        p.audible_frame,
        p.bar_frame,
        p.beat_frames,
        p.beats,
      ].every(Number.isFinite) ||
      f.sample_rate <= 0 ||
      p.beat_frames <= 0 ||
      p.audible_frame < p.bar_frame ||
      p.beats < 1
    ) {
      this.frame = null;
      return true;
    }
    if (
      this.frame?.run_id === f.run_id &&
      (f.sequence <= this.frame.sequence ||
        p.audible_frame < this.frame.position.audible_frame)
    )
      return true;
    if (this.frame?.run_id !== f.run_id) {
      this.projected = 0;
    }
    this.frame = f;
    this.received = this.now();
    return true;
  }

  read(runId: string | undefined): DisplayPosition | null {
    const f = this.frame;
    if (!f || f.run_id !== runId) return null;
    const now = this.now();
    const best = this.samples.reduce<{ offset: number; rtt: number } | null>(
      (a, b) => (!a || b.rtt < a.rtt ? b : a),
      null,
    );
    const age = now - (best ? f.sampled_ms + best.offset : this.received);
    if (age > 250 || now - this.received > 250 || age < -50) return null;
    let p = f.position;
    const projected = Math.max(this.projected, p.audible_frame + (Math.max(0, age) * f.sample_rate) / 1000);
    for (const next of f.planned ?? []) {
      if (next.audible_frame > projected) break;
      p = next;
    }
    const end = p.bar_frame + p.beat_frames * p.beats;
    // Cross a bar boundary only when the Pi has sent the next beat.
    const frame = Math.min(
      end - 0.001,
      projected,
    );
    this.projected = frame;
    const beat = Math.max(0, (frame - p.bar_frame) / p.beat_frames);
    return {
      ...p,
      audible_frame: frame,
      beat: Math.floor(beat) + 1,
      beat_fraction: beat % 1,
    };
  }

  beatSchedule(runId: string, offset: number): BeatSchedule | null {
    const position = this.read(runId), frame = this.frame;
    const current = beatFor(position);
    if (!current || !frame) return null;
    const now = this.now();
    const anchors = [];
    for (const planned of frame.planned ?? []) {
      const at_ms = frame.sampled_ms + offset +
        (planned.audible_frame - frame.position.audible_frame) * 1000 / frame.sample_rate;
      if (at_ms <= now) continue;
      if (at_ms > now + beatLookaheadMs || planned.phase === "completed") break;
      const beat = beatFor(planned);
      if (beat) anchors.push({ ...beat, id: "band:" + planned.audible_frame, at_ms });
    }
    return { current, anchors };
  }

  tempoOffset() {
    return this.frame?.planned?.at(-1)?.offset ?? this.frame?.position.offset;
  }

  reset = () => {
    this.frame = null;
    this.projected = 0;
    this.samples = [];
    this.pings.clear();
  };
}
