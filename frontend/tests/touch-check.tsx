// Local-only browser fixture. Imports the production controls but has no API
// connection and cannot send any audio or console command.
import { useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { flushSync } from "react-dom";
import { Strip } from "../src/DeskControls";
import { PanControl } from "../src/PanControl";
import "../src/tokens.css";
import "../src/style.css";
import "../src/ux.css";
import "../src/record-inputs.css";

function Check() {
  const [db, setDb] = useState(-12),
    [off, setOff] = useState(false),
    [disabled, setDisabled] = useState(false),
    [pan, setPan] = useState(0);
  const [events, setEvents] = useState("No gesture yet"),
    [results, setResults] = useState<string[]>([]),
    [scroll, setScroll] = useState(0);
  const [counts, setCounts] = useState({ changes: 0, commits: 0 });
  const values = useRef({ db: -12, off: false, changes: 0, commits: 0 });
  const panValues = useRef({ value: 0, changes: 0, commits: 0 });
  const bank = useRef<HTMLDivElement>(null);
  function reset() {
    values.current = { db: -12, off: false, changes: 0, commits: 0 };
    panValues.current = { value: 0, changes: 0, commits: 0 };
    setDb(-12);
    setOff(false);
    setDisabled(false);
    setCounts({ changes: 0, commits: 0 });
    setPan(0);
  }
  function run() {
    const report: string[] = [];
    const control = () =>
      bank.current!.querySelector<HTMLInputElement>("input.desk-fader")!;
    const event = (type: string, x = 100, y = 200, id = 1) =>
      flushSync(() =>
        control().dispatchEvent(
          new PointerEvent(type, {
            bubbles: true,
            cancelable: true,
            pointerType: "touch",
            isPrimary: id === 1,
            pointerId: id,
            clientX: x,
            clientY: y,
          }),
        ),
      );
    const check = (
      name: string,
      action: () => void,
      expected: () => boolean,
    ) => {
      flushSync(reset);
      action();
      report.push(`${expected() ? "PASS" : "FAIL"}: ${name}`);
    };
    const untouched = () =>
      values.current.changes === 0 &&
      values.current.commits === 0 &&
      values.current.db === -12;
    check(
      "Tap does not change or commit",
      () => {
        event("pointerdown");
        event("pointerup");
      },
      untouched,
    );
    check(
      "Horizontal swipe and cancellation do not change or commit",
      () => {
        event("pointerdown");
        event("pointermove", 150, 202);
        event("pointercancel", 150, 202);
      },
      untouched,
    );
    check(
      "Diagonal swipe stays scrolling",
      () => {
        event("pointerdown");
        event("pointermove", 125, 180);
        event("pointermove", 125, 50);
        event("pointerup", 125, 50);
      },
      untouched,
    );
    check(
      "Double tap does not reset to unity",
      () => {
        event("pointerdown");
        event("pointerup");
        event("pointerdown");
        event("pointerup");
        flushSync(() =>
          control().dispatchEvent(
            new MouseEvent("dblclick", { bubbles: true }),
          ),
        );
      },
      untouched,
    );
    check(
      "Vertical drag updates, commits exactly once and blur does not repeat it",
      () => {
        event("pointerdown");
        event("pointermove", 100, 180);
        event("pointermove", 100, 150);
        event("pointerup", 100, 150);
        event("lostpointercapture", 100, 150);
        flushSync(() =>
          control().dispatchEvent(
            new FocusEvent("focusout", { bubbles: true }),
          ),
        );
      },
      () =>
        values.current.db > -12 &&
        values.current.changes > 0 &&
        values.current.commits === 1,
    );
    check(
      "Cancelled deliberate drag saves its last audible level once",
      () => {
        event("pointerdown");
        event("pointermove", 100, 180);
        event("pointermove", 100, 150);
        event("pointercancel", 100, 150);
        event("lostpointercapture");
      },
      () => values.current.db > -12 && values.current.commits === 1,
    );
    check(
      "Second finger is ignored",
      () => {
        event("pointerdown");
        event("pointerdown", 100, 200, 2);
        event("pointermove", 100, 0, 2);
        event("pointerup", 100, 0, 2);
        event("pointerup");
      },
      untouched,
    );
    check(
      "Dragging into Off sets an explicit Off flag",
      () => {
        event("pointerdown");
        event("pointermove", 100, 220);
        event("pointermove", 100, 1000);
        event("pointerup", 100, 1000);
      },
      () => values.current.off && values.current.commits === 1,
    );
    check(
      "Dragging up from Off restores a finite level",
      () => {
        event("pointerdown");
        event("pointermove", 100, 220);
        event("pointermove", 100, 1000);
        event("pointerup", 100, 1000);
        event("pointerdown");
        event("pointermove", 100, 180);
        event("pointermove", 100, 150);
        event("pointerup", 100, 150);
      },
      () =>
        !values.current.off &&
        values.current.db > -60 &&
        values.current.commits === 2,
    );
    check(
      "Disabled control ignores a touch drag",
      () => {
        flushSync(() => setDisabled(true));
        event("pointerdown");
        event("pointermove", 100, 180);
        event("pointermove", 100, 50);
        event("pointerup", 100, 50);
      },
      untouched,
    );
    const panEvent = (type: string, x = 100, y = 200) =>
      flushSync(() =>
        bank
          .current!.querySelector<HTMLInputElement>("input.pan-inline")!
          .dispatchEvent(
            new PointerEvent(type, {
              bubbles: true,
              cancelable: true,
              pointerType: "touch",
              isPrimary: true,
              pointerId: 1,
              clientX: x,
              clientY: y,
            }),
          ),
      );
    check(
      "A swipe over inline pan leaves pan unchanged and its editor closed",
      () => {
        panEvent("pointerdown");
        panEvent("pointermove", 160, 201);
        panEvent("pointerup", 160, 201);
      },
      () =>
        panValues.current.changes === 0 &&
        panValues.current.commits === 0 &&
        !document.querySelector("dialog[open]"),
    );
    check(
      "A touch tap opens pan editing without changing the mix",
      () => {
        panEvent("pointerdown");
        panEvent("pointerup");
      },
      () =>
        !!document.querySelector("dialog[open]") &&
        panValues.current.changes === 0 &&
        panValues.current.commits === 0,
    );
    flushSync(() =>
      document
        .querySelector<HTMLButtonElement>(
          'dialog button[aria-label="Close dialog"]',
        )
        ?.click(),
    );
    flushSync(reset);
    for (const [direction, amount] of [
      ["Raise", 0.1],
      ["Raise", 1],
      ["Lower", 0.1],
      ["Lower", 1],
    ] as const) {
      check(
        `${direction} ${amount.toFixed(1)} dB commits exactly one level step`,
        () => {
          flushSync(() =>
            bank
              .current!.querySelector<HTMLButtonElement>(
                `button[aria-label="${direction} Test 1 by ${amount.toFixed(1)} dB"]`,
              )!
              .click(),
          );
        },
        () =>
          values.current.db ===
            -12 + (direction === "Raise" ? amount : -amount) &&
          values.current.changes === 1 &&
          values.current.commits === 1,
      );
    }
    check(
      "The four step buttons respect a disabled fader",
      () => {
        flushSync(() => setDisabled(true));
        for (const button of bank.current!.querySelectorAll<HTMLButtonElement>(
          ".desk-strip:first-child .level-nudges button",
        ))
          flushSync(() => button.click());
      },
      untouched,
    );
    flushSync(reset);
    setResults(report);
  }
  return (
    <main style={{ padding: 12, maxWidth: 1000, margin: "auto" }}>
      <h1>Touch control checks</h1>
      <p>Local controls only · no console connection</p>
      <div className="actions">
        <button
          onClick={() =>
            window
              .open(
                location.href,
                "xr18-touch-check",
                "popup,width=1100,height=1000",
              )
              ?.focus()
          }
        >
          Open dedicated test window
        </button>
        <button onClick={run}>Run touch regressions</button>
        <button onClick={reset}>Reset controls</button>
      </div>
      <p role="status">
        {events} · Changes {counts.changes} · Commits {counts.commits} · Scroll{" "}
        {scroll}px
      </p>
      {results.length > 0 && (
        <details open>
          <summary>
            {results.filter((r) => r.startsWith("PASS")).length}/
            {results.length} passed
          </summary>
          <ul>
            {results.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </details>
      )}
      <p>
        Swipe sideways across a fader; then drag it vertically. Tap Pan to edit
        on touch devices.
      </p>
      <div
        className="desk-bank"
        ref={bank}
        style={{ width: "100%", border: "1px solid #526579", padding: 8 }}
        onScroll={(e) => setScroll(Math.round(e.currentTarget.scrollLeft))}
        onPointerDownCapture={(e) =>
          setEvents(
            `${e.pointerType} · ${e.isTrusted ? "trusted" : "synthetic"}`,
          )
        }
      >
        {[1, 2, 3, 4, 5, 6, 7, 8].map((n) => (
          <Strip
            key={n}
            name={`Test ${n}`}
            number={`INPUT ${n}`}
            color={n}
            min={-60}
            max={12}
            offDetent
            off={n === 1 && off}
            value={n === 1 ? db : -18}
            disabled={disabled}
            onChange={(v, o) => {
              if (n !== 1) return;
              values.current = {
                ...values.current,
                db: v,
                off: !!o,
                changes: values.current.changes + 1,
              };
              setDb(v);
              setOff(!!o);
              setCounts({ ...values.current });
            }}
            onCommit={() => {
              if (n !== 1) return;
              values.current.commits++;
              setCounts({ ...values.current });
            }}
          >
            <PanControl
              name={`Test ${n}`}
              value={n === 1 ? pan : 0}
              disabled={disabled}
              onChange={(v) => {
                panValues.current = {
                  ...panValues.current,
                  value: v,
                  changes: panValues.current.changes + 1,
                };
                setPan(v);
              }}
              onCommit={(v) => {
                panValues.current.commits++;
                setPan(v);
              }}
            />
          </Strip>
        ))}
      </div>
    </main>
  );
}
createRoot(document.getElementById("root")!).render(<Check />);
