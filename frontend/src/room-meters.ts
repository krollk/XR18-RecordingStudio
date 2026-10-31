export type RoomMeterFrame = {
  type: "room-meters";
  identity: string | null;
  epoch: number;
  sequence: number;
  fresh: boolean;
  levels: number[];
};

// Fast, transient samples stay outside the application/context state. Each
// meter subscribes to its own numeric level, so faders and forms do not repaint.
export class RoomMeterFeed {
  private frame: RoomMeterFrame | null = null;
  private listeners = new Set<() => void>();
  private expiry: ReturnType<typeof setTimeout> | undefined;

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  receive(message: unknown): boolean {
    if (
      !message ||
      typeof message !== "object" ||
      !("type" in message) ||
      message.type !== "room-meters"
    )
      return false;
    const f = message as RoomMeterFrame;
    if (
      (typeof f.identity !== "string" && f.identity !== null) ||
      !Number.isInteger(f.epoch) ||
      !Number.isInteger(f.sequence) ||
      typeof f.fresh !== "boolean" ||
      !Array.isArray(f.levels) ||
      f.levels.length !== 17 ||
      f.levels.some(
        (n) => typeof n !== "number" || !Number.isFinite(n) || n < 0,
      )
    ) {
      this.reset();
      return true;
    }
    clearTimeout(this.expiry);
    this.frame = f;
    this.listeners.forEach((notify) => notify());
    // Also clear on a stalled browser connection, even if no close event arrives.
    if (f.fresh) this.expiry = setTimeout(this.reset, 1000);
    return true;
  }

  level(inputs: readonly number[], identity: string, epoch: number): number {
    const f = this.frame;
    if (!f?.fresh || f.identity !== identity || f.epoch !== epoch) return 0;
    return inputs.reduce(
      (peak, input) => Math.max(peak, f.levels[input - 1] || 0),
      0,
    );
  }

  reset = () => {
    clearTimeout(this.expiry);
    this.frame = null;
    this.listeners.forEach((notify) => notify());
  };
}
