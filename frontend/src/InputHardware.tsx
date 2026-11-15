import {
  createContext,
  useContext,
  useCallback,
  useEffect,
  useRef,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import {
  InputGainQueue,
  type InputSettings,
  type InputField,
  type GainField,
  type GainSnapshot,
} from "./input-gain-queue";
import { api } from "./api";
import { useApp } from "./store";
import { Modal } from "./Modal";
import { FeedbackToast, type ToastNotice } from "./Feedback";

type Settings = InputSettings;
type Field = InputField;
type Store = GainSnapshot & {
  read: () => void;
  write: (
    before: Settings,
    field: Field,
    value: number | boolean,
  ) => Promise<void>;
  adjust: (before: Settings, field: GainField, amount: number) => Promise<void>;
};
const Inputs = createContext<Store | null>(null);

export function InputHardwareProvider({ children }: { children: ReactNode }) {
  const { connected, status } = useApp();
  const [snapshot, setSnapshot] = useState<GainSnapshot>({
    values: {},
    pending: new Set(),
    ready: false,
  });
  const [notice, setNotice] = useState<ToastNotice | null>(null);
  const noticeId = useRef(0);
  const dismissNotice = useCallback(() => setNotice(null), []);
  const reportError = useCallback((error: Error) => {
    const message = `Input change could not be confirmed. ${error.message}`;
    setNotice((current) =>
      current?.kind === "error" && current.message === message
        ? current
        : { id: ++noticeId.current, kind: "error", message },
    );
  }, []);
  const reading = useRef(false),
    readAgain = useRef(false),
    alive = useRef(false),
    version = useRef(0),
    generation = useRef(0);
  const online =
    connected &&
    status?.console.state === "online" &&
    !["routing", "maintenance", "backing-up"].includes(status.state) &&
    !status.stereo_return_active &&
    !status.usb_check?.recovery_required;
  const mode = status?.routing.mode,
    identity = status?.console.device,
    epoch = status?.room?.main?.epoch;
  const refresh = useRef<() => Promise<void>>(async () => {});
  const queueRef = useRef<InputGainQueue | null>(null);
  if (!queueRef.current)
    queueRef.current = new InputGainQueue(
      async (before, field, target) =>
        api<Settings>("input-settings", {
          channel: before.channel,
          identity: before.identity,
          epoch: before.epoch,
          expected: before,
          action:
            field === "gain_db"
              ? "gain"
              : field === "usb_trim_db"
                ? "usb-trim"
                : "phantom",
          [field]: target,
          ...(field === "phantom" ? { confirmed: true } : {}),
        }),
      (next) => {
        version.current++;
        if (alive.current) setSnapshot(next);
      },
      (failure) => {
        if (!alive.current) return;
        reportError(failure);
      },
      () => {
        if (alive.current && !queueRef.current?.snapshot.ready)
          void refresh.current();
      },
    );
  const queue = queueRef.current;
  async function read() {
    if (!online || queue.busy || document.hidden) return;
    if (reading.current) {
      readAgain.current = true;
      return;
    }
    const serial = version.current,
      session = generation.current;
    reading.current = true;
    try {
      const data = await api<{ channels: Settings[]; available?: boolean }>(
        "input-settings",
        {
          action: "get-all",
        },
      );
      if (
        alive.current &&
        session === generation.current &&
        serial === version.current &&
        !queue.busy
      ) {
        if (data.available === false) queue.reset();
        else queue.replace(data.channels);
      }
    } catch (e) {
      if (
        alive.current &&
        session === generation.current &&
        serial === version.current
      ) {
        queue.reset();
        reportError(e as Error);
      }
    } finally {
      reading.current = false;
      if (readAgain.current && alive.current) {
        readAgain.current = false;
        void refresh.current();
      }
    }
  }
  refresh.current = read;
  const previousIdentity = useRef(identity);
  useEffect(() => {
    alive.current = true;
    generation.current++;
    queue.reset(previousIdentity.current !== identity);
    previousIdentity.current = identity;
    setNotice(null);
    if (online) void refresh.current();
    const timer = setInterval(() => void refresh.current(), 2500);
    const visible = () => {
      if (!document.hidden) void refresh.current();
    };
    document.addEventListener("visibilitychange", visible);
    return () => {
      alive.current = false;
      generation.current++;
      queue.reset();
      clearInterval(timer);
      document.removeEventListener("visibilitychange", visible);
    };
  }, [online, identity, mode, epoch, queue]);
  // Fast saves are quiet. A slow burst gets one progress notice and one completion.
  useEffect(() => {
    if (!snapshot.pending.size) return;
    const id = ++noticeId.current;
    let shown = false;
    const timer = setTimeout(() => {
      shown = true;
      setNotice({ id, kind: "pending", message: "Confirming input changes…" });
    }, 650);
    return () => {
      clearTimeout(timer);
      if (shown && alive.current)
        setNotice((current) =>
          current?.id === id
            ? queue.snapshot.ready
              ? { id, kind: "success", message: "Input changes confirmed." }
              : null
            : current,
        );
    };
  }, [snapshot.pending.size > 0, queue]);
  const write = useCallback(
    async (before: Settings, field: Field, value: number | boolean) => {
      try {
        await queue.write(before, field, value);
      } catch (e) {
        if (alive.current) reportError(e as Error);
        throw e;
      }
    },
    [queue, reportError],
  );
  const adjust = useCallback(
    async (before: Settings, field: GainField, amount: number) => {
      try {
        await queue.adjust(before, field, amount);
      } catch (e) {
        if (alive.current) reportError(e as Error);
        throw e;
      }
    },
    [queue, reportError],
  );
  const readInputs = useCallback(() => void refresh.current(), []);
  const store = useMemo(
    () => ({ ...snapshot, read: readInputs, write, adjust }),
    [snapshot, readInputs, write, adjust],
  );
  return (
    <Inputs.Provider value={store}>
      {children}
      {notice && (
        <FeedbackToast
          key={notice.id}
          notice={notice}
          onDismiss={dismissNotice}
        />
      )}
    </Inputs.Provider>
  );
}

const db = (value: number) => `${value > 0 ? "+" : ""}${value.toFixed(1)} dB`;

function GainSlider({
  value,
  field,
  disabled,
  commit,
  adjust,
  compact = false,
  onOpen,
  sideAction,
  showChannel = false,
}: {
  value: Settings;
  field: "gain_db" | "usb_trim_db";
  disabled: boolean;
  commit: (
    before: Settings,
    field: Field,
    value: number | boolean,
  ) => Promise<void>;
  adjust: (before: Settings, field: GainField, amount: number) => Promise<void>;
  compact?: boolean;
  onOpen?: () => void;
  sideAction?: ReactNode;
  showChannel?: boolean;
}) {
  const [draft, setDraft] = useState<{
    before: Settings;
    value: number;
  } | null>(null);
  const edit = useRef<typeof draft>(null);
  const analog = field === "gain_db",
    current = draft?.value ?? value[field],
    min = analog ? -12 : -18,
    max = analog ? 60 : 18;
  const label = analog ? "Mic Gain" : "USB Trim",
    active = analog ? !value.usb : value.usb;
  const finish = () => {
    const pending = edit.current;
    if (!pending) return;
    edit.current = null;
    void commit(pending.before, field, pending.value);
    setDraft(null);
  };
  const cancel = () => {
    edit.current = null;
    setDraft(null);
  };
  const nudge = (amount: number) => {
    if (disabled || current === null || draft || edit.current) return;
    void adjust(value, field, amount);
  };
  const steps = (direction: 1 | -1) => (
    <div
      className={`level-nudges gain-nudges gain-${direction > 0 ? "up" : "down"}`}
    >
      {[analog ? 0.5 : 0.1, 1].map((step) => (
        <button
          key={step}
          type="button"
          aria-label={`${direction > 0 ? "Raise" : "Lower"} Input ${value.channel} ${label} by ${step.toFixed(1)} dB`}
          disabled={
            disabled ||
            current === null ||
            !!draft ||
            (direction > 0 ? current >= max : current <= min)
          }
          onClick={() => nudge(direction * step)}
        >
          {direction > 0 ? "+" : "−"}
          {step.toFixed(1)}
        </button>
      ))}
    </div>
  );
  // The expanded control includes buttons, so it must not be a nested label.
  const Container = compact && !onOpen ? "label" : "div";
  return (
    <Container
      className={`input-gain-slider ${active ? "source-active" : ""} ${compact ? "gain-compact" : ""} ${onOpen ? "gain-desk" : ""}`}
    >
      {onOpen ? (
        <div className="input-gain-head">
          <button
            type="button"
            className="gain-readout"
            aria-label={`Input ${value.channel} both gains`}
            title="Open Mic Gain and USB Trim"
            disabled={disabled}
            onClick={onOpen}
          >
            <span>
              {label}
              {showChannel ? ` ${value.channel}` : ""}
            </span>
            <output>
              {current === null ? "—" : db(current)}{" "}
              <span aria-hidden="true">›</span>
            </output>
          </button>
          {sideAction}
        </div>
      ) : (
        <>
          <span>{label}</span>
          <output>{current === null ? "—" : db(current)}</output>
        </>
      )}
      {!compact && (
        <small>
          {analog
            ? `Analog Input · ${value.analog_input ? `INP ${String(value.analog_input).padStart(2, "0")}` : "Off"}`
            : `USB Return · USB ${String(value.usb_return).padStart(2, "0")}`}
        </small>
      )}
      {!compact && steps(1)}
      <input
        type="range"
        aria-label={`Input ${value.channel} ${label}`}
        aria-valuetext={current === null ? "Unavailable" : db(current)}
        min={min}
        max={max}
        step={analog ? 0.5 : 0.1}
        value={current ?? min}
        disabled={disabled || current === null}
        onChange={(e) => {
          const next = {
            before: edit.current?.before ?? value,
            value: Number(e.target.value),
          };
          edit.current = next;
          setDraft(next);
        }}
        onPointerUp={finish}
        onKeyUp={finish}
        onBlur={finish}
        onPointerCancel={cancel}
      />
      {!compact && steps(-1)}
      {!compact && (
        <small>
          {min} to +{max} dB
        </small>
      )}
    </Container>
  );
}

export function InputHardware({
  channel,
  identity,
  epoch,
  compact = false,
  desk = false,
  showChannel = false,
}: {
  channel: number;
  identity?: string;
  epoch?: number;
  compact?: boolean;
  desk?: boolean;
  showChannel?: boolean;
}) {
  const store = useContext(Inputs),
    { connected } = useApp();
  const [open, setOpen] = useState(false);
  const [confirm, setConfirm] = useState<Settings | null>(null);
  const value = store?.values[channel],
    busy = !!store?.pending.has(channel);
  const disabled =
    !connected ||
    !store?.ready ||
    !value ||
    (!!identity && value.identity !== identity) ||
    (epoch !== undefined && value.epoch !== epoch);
  useEffect(() => {
    setConfirm(null);
  }, [channel, connected]);
  async function write(before: Settings, field: Field, next: number | boolean) {
    if (!store) return;
    try {
      await store.write(before, field, next);
      setConfirm(null);
    } catch {
      setConfirm(null);
    }
  }
  async function adjust(before: Settings, field: GainField, amount: number) {
    if (!store) return;
    try {
      await store.adjust(before, field, amount);
    } catch {
      /* The provider keeps errors in a persistent, non-layout toast. */
    }
  }
  const rails = value && (
    <div className="input-gain-pair">
      <GainSlider
        value={value}
        field="gain_db"
        disabled={disabled}
        commit={write}
        adjust={adjust}
      />
      <GainSlider
        value={value}
        field="usb_trim_db"
        disabled={disabled}
        commit={write}
        adjust={adjust}
      />
    </div>
  );
  const phantom = (
    <button
      type="button"
      className={value?.phantom ? "phantom-enabled" : ""}
      aria-label={`Input ${channel} phantom power: ${value?.phantom ? "On" : "Off"}`}
      disabled={disabled || busy || !value?.physical_input}
      onClick={() => value && setConfirm({ ...value })}
    >
      48 V ·{" "}
      {value?.phantom === null || !value ? "—" : value.phantom ? "On" : "Off"}
    </button>
  );
  const body = (
    <>
      <p className="hint">
        Input {channel} ·{" "}
        {value?.usb ? "Playback · USB Return" : "Record · Analog Input"}. Both
        gains are independent.
      </p>
      {rails}
      {phantom}
      {value?.physical_input && (
        <p className="hint">
          Mic Gain and 48 V affect physical input {value.physical_input} in
          every mix using that socket.
        </p>
      )}
    </>
  );
  return (
    <section
      className={`input-hardware ${compact ? "input-hardware-inline" : ""} ${desk ? "input-hardware-desk" : ""}`}
      aria-label={`Input ${channel} gain and phantom power`}
    >
      {!value ? (
        <button disabled={!connected || busy} onClick={() => store?.read()}>
          Read input {channel} gain
        </button>
      ) : compact ? (
        <>
          <small>
            Input {channel} · {value.usb ? "Playback" : "Record"}
          </small>
          <GainSlider
            key={value.usb ? "usb_trim_db" : "gain_db"}
            value={value}
            field={value.usb ? "usb_trim_db" : "gain_db"}
            disabled={disabled}
            commit={write}
            adjust={adjust}
            compact
            onOpen={desk ? () => setOpen(true) : undefined}
            sideAction={desk ? phantom : undefined}
            showChannel={showChannel}
          />
          {!desk && (
            <div className="input-gain-actions">
              {phantom}
              <button
                disabled={disabled}
                onClick={() => setOpen(true)}
                aria-label={`Input ${channel} both gains`}
              >
                Both gains…
              </button>
            </div>
          )}
        </>
      ) : (
        body
      )}
      {open && (
        <Modal
          title={`Input ${channel} · Gain & 48 V`}
          onClose={() => {
            if (!busy) setOpen(false);
          }}
        >
          {body}
          <div className="actions">
            <button onClick={() => setOpen(false)} disabled={busy}>
              Done
            </button>
          </div>
        </Modal>
      )}
      {confirm && (
        <Modal
          title={`${confirm.phantom ? "Disable" : "Enable"} 48 V · INP ${confirm.physical_input}`}
          onClose={() => {
            if (!busy) setConfirm(null);
          }}
        >
          <p>
            Turn {confirm.phantom ? "off" : "on"} phantom power at physical
            input {confirm.physical_input}, selected by channel {channel}? This
            changes power for every mix using this socket.
          </p>
          <div className="actions">
            <button disabled={busy} onClick={() => setConfirm(null)}>
              Cancel
            </button>
            <button
              className="danger"
              disabled={disabled || busy}
              onClick={() => void write(confirm, "phantom", !confirm.phantom)}
            >
              {confirm.phantom ? "Disable" : "Enable"} 48 V on input{" "}
              {confirm.physical_input}
            </button>
          </div>
        </Modal>
      )}
    </section>
  );
}
