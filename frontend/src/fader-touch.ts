// Touch starts undecided. A sideways/diagonal swipe belongs to the channel
// bank for its entire lifetime; it must never turn into a level adjustment.
export class FaderTouch {
  intent: "pending" | "scroll" | "adjust" = "pending";
  private anchorY: number;
  private position: number;
  constructor(
    readonly pointerId: number,
    private x: number,
    private y: number,
    position: number,
    private travel: number,
  ) {
    this.anchorY = y;
    this.position = position;
  }

  move(pointerId: number, x: number, y: number, currentPosition: number) {
    if (pointerId !== this.pointerId || this.intent === "scroll") return null;
    if (this.intent === "pending") {
      const dx = Math.abs(x - this.x),
        dy = Math.abs(y - this.y);
      if (Math.max(dx, dy) < 10) return null;
      if (dy <= dx * 1.5) {
        this.intent = "scroll";
        return null;
      }
      this.intent = "adjust";
      // Consume the intent threshold and pick up the current handle position.
      // Touching elsewhere on the track never jumps the level to that point.
      this.anchorY = y;
      this.position = currentPosition;
      return null;
    }
    return Math.max(
      0,
      Math.min(
        1,
        this.position + (this.anchorY - y) / Math.max(1, this.travel),
      ),
    );
  }
}
