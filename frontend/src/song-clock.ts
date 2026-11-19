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

// Audio-frame anchors are transient, independent of the large application status.
// Local interpolation is bounded to the confirmed bar and expires after 250 ms.
export class SongClockFeed {
  private frame: Frame | null = null;
  private received = 0;
  private projected = 0;
  private history: Frame[] = [];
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
      this.history = [];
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
      this.history = [];
    }
    const previous = this.history.at(-1);
    if (previous?.position.bar_frame === p.bar_frame)
      this.history[this.history.length - 1] = f;
    else this.history.push(f);
    // Keep actual bar anchors for delayed lyrics, including past tempo nudges.
    this.history = this.history
      .filter(
        (h) =>
          p.audible_frame -
            (h.position.bar_frame +
              h.position.beat_frames * h.position.beats) <=
          f.sample_rate * 12,
      )
      .slice(-128);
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

  reset = () => {
    this.frame = null;
    this.projected = 0;
    this.history = [];
    this.samples = [];
    this.pings.clear();
  };

  readDelayed(
    runId: string | undefined,
    delayMs: number,
  ): DisplayPosition | null {
    const current = this.read(runId);
    if (
      !current ||
      !this.frame ||
      !Number.isFinite(delayMs) ||
      delayMs < 0 ||
      delayMs > 10000
    )
      return null;
    if (!delayMs) return current;
    const target =
      current.audible_frame! - (delayMs * this.frame.sample_rate) / 1000;
    let anchor: Frame | undefined;
    for (let i = this.history.length - 1; i >= 0; i--) {
      const h = this.history[i];
      if (
        h.position.bar_frame <= target &&
        target <
          h.position.bar_frame + h.position.beat_frames * h.position.beats
      ) {
        anchor = h;
        break;
      }
    }
    if (!anchor) return null;
    const p = anchor.position;
    const beat = (target - p.bar_frame) / p.beat_frames;
    return {
      ...p,
      audible_frame: target,
      beat: Math.floor(beat) + 1,
      beat_fraction: beat % 1,
    };
  }
}
