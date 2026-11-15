export type InputSettings = {
  channel: number;
  identity: string;
  epoch: number;
  name: string;
  physical_input: number | null;
  analog_input: number | null;
  usb_return: number;
  usb: boolean;
  gain_db: number | null;
  usb_trim_db: number;
  phantom: boolean | null;
};
export type InputField = "gain_db" | "usb_trim_db" | "phantom";
export type GainField = Exclude<InputField, "phantom">;
type Rows = Record<number, InputSettings>;
export type GainSnapshot = {
  values: Rows;
  pending: Set<number>;
  ready: boolean;
};
type Intent = {
  before: InputSettings;
  field: InputField;
  target: number | boolean;
  generation: number;
  waiters: { resolve: () => void; reject: (error: Error) => void }[];
};
const routeFields = [
  "identity",
  "epoch",
  "physical_input",
  "analog_input",
  "usb_return",
  "usb",
] as const;
const sameRoute = (a: InputSettings, b: InputSettings) =>
  routeFields.every((key) => a[key] === b[key]);
const sameRow = (a: InputSettings | undefined, b: InputSettings) =>
  !!a &&
  Object.keys(b).every(
    (key) => a[key as keyof InputSettings] === b[key as keyof InputSettings],
  );
const cancelled = () =>
  Error("Input connection changed. Read the input again before adjusting it.");

/** Absolute writes are serial; button deltas accumulate against the latest local target.
 * A failed/uncertain write cancels the remaining intents, never replays them. */
export class InputGainQueue {
  private confirmed: Rows = {};
  private queued: Intent[] = [];
  private active: Intent | null = null;
  private generation = 0;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private state: GainSnapshot = {
    values: {},
    pending: new Set(),
    ready: false,
  };
  constructor(
    private send: (
      before: InputSettings,
      field: InputField,
      target: number | boolean,
    ) => Promise<InputSettings>,
    private changed: (snapshot: GainSnapshot) => void,
    private failed: (error: Error) => void,
    private idle: () => void,
  ) {}
  get snapshot() {
    return this.state;
  }
  get busy() {
    return !!this.active || !!this.queued.length;
  }

  replace(rows: InputSettings[]) {
    if (this.busy) return;
    const next: Rows = {};
    for (const row of rows)
      next[row.channel] = sameRow(this.confirmed[row.channel], row)
        ? this.confirmed[row.channel]
        : row;
    this.confirmed = next;
    this.publish(true);
  }

  /** Preserve controls during refresh; disable until a fresh, guarded read succeeds. */
  reset(clear = false, error = cancelled()) {
    this.generation++;
    clearTimeout(this.timer);
    this.timer = undefined;
    for (const intent of [
      ...this.queued,
      ...(this.active ? [this.active] : []),
    ])
      intent.waiters.forEach((waiter) => waiter.reject(error));
    this.queued = [];
    if (clear) this.confirmed = {};
    this.state = {
      values: clear ? {} : this.state.values,
      pending: new Set(),
      ready: false,
    };
    this.changed(this.state);
  }

  adjust(before: InputSettings, field: GainField, amount: number) {
    this.check(before);
    const current = this.state.values[before.channel][field];
    if (current === null)
      return Promise.reject(Error("Mic gain is unavailable for this source."));
    const min = field === "gain_db" ? -12 : -18,
      max = field === "gain_db" ? 60 : 18;
    const next =
      Math.round(Math.max(min, Math.min(max, current + amount)) * 10) / 10;
    return this.write(before, field, next);
  }

  write(
    before: InputSettings,
    field: InputField,
    target: number | boolean,
  ): Promise<void> {
    this.check(before);
    const row = this.state.values[before.channel];
    if (row[field] === target) return Promise.resolve();
    // Phantom confirmation is for an exact snapshot, not a later queued setting.
    if (
      field === "phantom" &&
      (this.busy || !sameRow(this.confirmed[before.channel], before))
    )
      return Promise.reject(
        Error("Read the input again before changing 48 V."),
      );
    const tail = this.queued[this.queued.length - 1];
    const intent =
      tail &&
      field !== "phantom" &&
      tail.field === field &&
      tail.before.channel === before.channel
        ? tail
        : { before, field, target, generation: this.generation, waiters: [] };
    intent.target = target;
    const result = new Promise<void>((resolve, reject) =>
      intent.waiters.push({ resolve, reject }),
    );
    if (intent !== tail) this.queued.push(intent);
    this.publish(true);
    // A short burst shares a request, while the readout already reflects every press.
    if (!this.active && this.timer === undefined)
      this.timer = setTimeout(() => {
        this.timer = undefined;
        void this.drain();
      }, 40);
    return result;
  }

  private check(before: InputSettings) {
    const row = this.state.values[before.channel];
    if (!this.state.ready || !row || !sameRoute(before, row)) throw cancelled();
  }

  private apply(
    rows: Rows,
    next: InputSettings,
    field: InputField,
    target: number | boolean,
    full = false,
  ): Rows {
    return Object.fromEntries(
      Object.entries(rows).map(([key, row]) => {
        const affected =
          row.channel === next.channel ||
          (field !== "usb_trim_db" &&
            next.physical_input !== null &&
            row.physical_input === next.physical_input);
        const updated =
          row.channel === next.channel && full
            ? next
            : affected
              ? { ...row, [field]: target }
              : row;
        return [key, sameRow(row, updated) ? row : updated];
      }),
    );
  }

  private publish(ready: boolean) {
    let values = this.confirmed;
    const pending = new Set<number>();
    for (const intent of [
      ...(this.active ? [this.active] : []),
      ...this.queued,
    ]) {
      if (intent.generation !== this.generation) continue;
      for (const row of Object.values(values))
        if (
          row.channel === intent.before.channel ||
          (intent.field !== "usb_trim_db" &&
            intent.before.physical_input !== null &&
            row.physical_input === intent.before.physical_input)
        )
          pending.add(row.channel);
      if (intent.field !== "phantom")
        values = this.apply(values, intent.before, intent.field, intent.target);
    }
    // Polling and acknowledgements must not replace identical controls or rewind a newer draft.
    for (const row of Object.values(values))
      if (sameRow(this.state.values[row.channel], row))
        values[row.channel] = this.state.values[row.channel];
    if (
      Object.keys(values).length === Object.keys(this.state.values).length &&
      Object.keys(values).every(
        (key) => values[Number(key)] === this.state.values[Number(key)],
      )
    )
      values = this.state.values;
    if (
      values === this.state.values &&
      ready === this.state.ready &&
      pending.size === this.state.pending.size &&
      [...pending].every((channel) => this.state.pending.has(channel))
    )
      return;
    this.state = { values, pending, ready };
    this.changed(this.state);
  }

  private async drain() {
    if (this.active) return;
    while (this.queued.length) {
      const intent = this.queued.shift()!;
      this.active = intent;
      try {
        const before = this.confirmed[intent.before.channel];
        if (!before || !sameRoute(before, intent.before)) throw cancelled();
        if (before[intent.field] !== intent.target) {
          const next = await this.send(before, intent.field, intent.target);
          if (intent.generation !== this.generation) return;
          if (!sameRoute(before, next) || next[intent.field] !== intent.target)
            throw Error("The input change could not be confirmed.");
          this.confirmed = this.apply(
            this.confirmed,
            next,
            intent.field,
            next[intent.field]!,
            true,
          );
        }
        intent.waiters.forEach((waiter) => waiter.resolve());
      } catch (reason) {
        if (intent.generation !== this.generation) return;
        const error = reason instanceof Error ? reason : Error(String(reason));
        this.reset(false, error);
        this.failed(error);
        return;
      } finally {
        this.active = null;
        if (intent.generation === this.generation) this.publish(true);
        if (!this.queued.length) this.idle();
      }
    }
  }
}
