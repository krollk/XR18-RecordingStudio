import { useEffect, useRef, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { useApp } from "./store";
import { api } from "./api";
import type { Annotations, Loop, Peaks, Take } from "./types";
import { SectionDialog } from "./SectionDialog";
import { EditHistory } from "./EditHistory";
import { Pencil, Plus } from "lucide-react";
import { EditorWaveform } from "./EditorWaveform";
import { TimeField } from "./TimeField";
import { formatTime, sectionIndex } from "./timecode";

export function SoundcheckDesk({
  take,
  setTake,
}: {
  take: Take;
  setTake: (t: Take) => void;
}) {
  const {
    status: s,
    busy,
    connected,
    run,
    setError,
    reloadVersion,
    reloadEdits,
  } = useApp();
  const [sectionDraft, setSectionDraft] = useState<{
    base: Annotations;
    index: number | null;
  } | null>(null);
  useEffect(() => setSectionDraft(null), [reloadVersion]);
  function editSection(index: number | null) {
    setSectionDraft({ base: structuredClone(take.annotations), index });
  }
  const duration = take.frames / take.sample_rate;
  const [peaks, setPeaks] = useState<Peaks | null>(null),
    [position, setPosition] = useState(0);
  const [loop, setLoop] = useState<Loop>({
    enabled: false,
    start: 0,
    end: duration,
  });
  const [loading, setLoading] = useState(false),
    [live, setLive] = useState<number[]>(s?.soundcheck.live_inputs || []);
  const [review, setReview] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const location = useLocation();
  useEffect(() => {
    if (location.state?.review) setReview(true);
    if (location.state?.loop) {
      setLoop(location.state.loop);
      setPosition(location.state.loop.start);
    }
  }, [location.key]);
  const selection = { session: take.session, take: take.take };
  const active =
    s?.loaded?.session === take.session &&
    s.loaded.take === take.take &&
    s.playback_mode === "multitrack" &&
    s.playback_generation === take.generation &&
    ["playing", "paused"].includes(s.state);
  const seconds = active ? s.engine.seconds : position;
  const editable = connected && !busy && (s?.state === "idle" || active);
  const marks = take.annotations.markers;
  const selected = loop.enabled
    ? sectionIndex(marks, loop.start, loop.end)
    : -1;
  const currentNames = new Map(s?.mixer.channels.map((c) => [c.input, c.name]));
  const mismatches = take.channels.filter(
    (c) => currentNames.get(c.input) !== c.name,
  );
  useEffect(() => {
    if (active) {
      setPosition(s.engine.seconds);
      setLive(s.soundcheck.live_inputs || []);
    }
  }, [active, s?.engine.seconds]);
  useEffect(() => {
    if (active && s?.soundcheck.loop) setLoop(s.soundcheck.loop);
  }, [
    active,
    s?.soundcheck.loop.enabled,
    s?.soundcheck.loop.start,
    s?.soundcheck.loop.end,
  ]);
  useEffect(() => {
    let valid = true;
    setLoading(true);
    api<Peaks>("waveform", selection)
      .then((p) => {
        if (valid) setPeaks(p);
      })
      .catch((e) => {
        if (valid) setError(e.message);
      })
      .finally(() => {
        if (valid) setLoading(false);
      });
    return () => {
      valid = false;
    };
  }, [take.generation]);
  useEffect(() => {
    if (review) dialog.current?.showModal();
    else dialog.current?.close();
  }, [review]);
  async function seek(n: number) {
    n = Math.max(0, Math.min(duration - 0.001, n));
    if (active) {
      const result = await run("seek", { seconds: n });
      if (!result) return;
    }
    setPosition(n);
  }
  async function changeLoop(next: Loop, restart = false) {
    if (next.end - next.start < 0.05 && next.enabled) {
      setError("Choose at least 50 milliseconds for a loop.");
      return false;
    }
    if (active) {
      if (!(await run("loop", { ...next, restart }))) return false;
    }
    setLoop(next);
    if (restart) setPosition(next.start);
    return true;
  }
  async function save(value: Annotations) {
    const r = await run<Annotations>("annotations", {
      ...selection,
      generation: take.generation,
      annotations: value,
    });
    if (r) setTake({ ...take, annotations: r });
    return !!r;
  }
  async function choose(i: number) {
    const m = marks[i];
    if (!m) return;
    if (m.end_seconds !== undefined)
      await changeLoop(
        { enabled: true, start: m.seconds, end: m.end_seconds },
        true,
      );
    else await seek(m.seconds);
  }
  function adjacent(direction: number) {
    if (!marks.length) return;
    void choose(
      selected < 0
        ? direction > 0
          ? 0
          : marks.length - 1
        : (selected + direction + marks.length) % marks.length,
    );
  }
  async function start() {
    setReview(false);
    await run("play", {
      ...selection,
      mode: "multitrack",
      seconds: position,
      loop,
      live_inputs: live,
    });
  }
  function requestPlay() {
    if (s?.state === "paused") {
      void run("play");
      return;
    }
    setReview(true);
  }
  const actions = useRef({ choose, adjacent, requestPlay });
  actions.current = { choose, adjacent, requestPlay };
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (
        !editable ||
        e.repeat ||
        e.ctrlKey ||
        e.metaKey ||
        e.altKey ||
        el.closest("input,textarea,select,[contenteditable],dialog")
      )
        return;
      if (/^[1-9]$/.test(e.key)) {
        e.preventDefault();
        void actions.current.choose(Number(e.key) - 1);
      } else if (e.key === "[" || e.key === "]") {
        e.preventDefault();
        actions.current.adjacent(e.key === "[" ? -1 : 1);
      } else if (e.code === "Space" && !el.closest("button,a")) {
        e.preventDefault();
        if (s?.state === "playing") void run("pause");
        else actions.current.requestPlay();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [editable, s?.state]);
  async function moveMarker(
    index: number,
    edge: "seconds" | "end_seconds",
    value: number,
  ) {
    const m = marks[index];
    value = Math.round(value * 1000) / 1000;
    const next = { ...m, [edge]: value };
    if (
      next.seconds < 0 ||
      next.seconds > duration ||
      (next.end_seconds !== undefined &&
        (next.end_seconds <= next.seconds || next.end_seconds > duration))
    ) {
      setError("Keep the end after the start and inside the take.");
      return;
    }
    const saved = await save({
      ...take.annotations,
      markers: marks.map((m, i) => (i === index ? next : m)),
    });
    if (saved && selected === index && next.end_seconds !== undefined)
      await changeLoop({
        enabled: true,
        start: next.seconds,
        end: next.end_seconds,
      });
  }
  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">VIRTUAL SOUNDCHECK</span>
          <h1>{take.take}</h1>
          <p>
            {take.session} · {take.channels.length} recorded inputs ·{" "}
            {take.sample_rate / 1000} kHz
          </p>
        </div>
        <div className="actions">
          <NavLink className="button" to="/room">
            Room controls
          </NavLink>
          <NavLink className="button" to="/library">
            Choose take
          </NavLink>
        </div>
      </div>
      {!active && ["playing", "paused"].includes(s?.state || "") && (
        <p className="notice">
          Another take or playback mode is active. Stop playback to prepare this
          Soundcheck.
        </p>
      )}
      <section className="performance-deck">
        <div className="deck-status">
          <div>
            <span className="eyebrow">
              {s?.state === "playing" && active
                ? "PLAYING"
                : s?.state === "paused" && active
                  ? "PAUSED"
                  : "READY"}
            </span>
            <h2>
              {selected >= 0
                ? marks[selected].name
                : loop.enabled
                  ? "Custom loop"
                  : "Whole take"}
            </h2>
          </div>
          <strong className="deck-clock">
            {formatTime(seconds)}
            <small>/ {formatTime(duration)}</small>
          </strong>
          <div className="actions">
            <button
              className="primary"
              disabled={!editable}
              onClick={() =>
                active && s?.state === "playing" ? run("pause") : requestPlay()
              }
            >
              {active && s?.state === "playing"
                ? "Pause"
                : s?.state === "paused"
                  ? "Resume"
                  : "Start soundcheck"}
            </button>
            <button disabled={!editable || !active} onClick={() => run("stop")}>
              Stop
            </button>
          </div>
        </div>
        <div className="section-manager">
          <div>
            <span className="eyebrow">SECTIONS</span>
          </div>
          <div className="actions">
            <button disabled={!editable} onClick={() => editSection(null)}>
              <Plus size={16} />
              Add section
            </button>
            <EditHistory
              value={take.annotations}
              disabled={!editable}
              onReload={reloadEdits}
              onAction={async (action) => {
                const r = await run<Annotations>("annotations", {
                  ...selection,
                  generation: take.generation,
                  revision: take.annotations.revision,
                  action,
                });
                if (r) setTake({ ...take, annotations: r });
              }}
            />
          </div>
        </div>
        <div className="section-pads" aria-label="Soundcheck sections">
          <div className="section-card">
            <button
              className={`section-pad ${!loop.enabled ? "active" : ""}`}
              aria-pressed={!loop.enabled}
              disabled={!editable}
              onClick={async () => {
                if (
                  await changeLoop({ enabled: false, start: 0, end: duration })
                )
                  await seek(0);
              }}
            >
              <span>ALL</span>
              <strong>Whole take</strong>
              <small>{formatTime(duration)} · no loop</small>
            </button>
          </div>
          {marks.map((m, i) => (
            <div className="section-card" key={`${i}-${m.seconds}`}>
              <button
                className={`section-pad colour-${i % 6} ${selected === i ? "active" : ""}`}
                aria-pressed={selected === i}
                disabled={!editable}
                onClick={() => choose(i)}
              >
                <span>{i + 1}</span>
                <strong>{m.name}</strong>
                <small>
                  {formatTime(m.seconds)}
                  {m.end_seconds !== undefined
                    ? ` — ${formatTime(m.end_seconds)}`
                    : ""}
                </small>
                {selected === i && (
                  <b>
                    {active && s?.state === "playing"
                      ? "PLAYING LOOP"
                      : "SELECTED"}
                  </b>
                )}
              </button>
              <button
                className="section-edit"
                aria-label={`Edit section ${m.name}`}
                disabled={!editable}
                onClick={() => editSection(i)}
              >
                <Pencil size={13} />
                Edit
              </button>
            </div>
          ))}
          {!marks.length && (
            <p className="empty compact">
              Add your first section, then use its button to jump straight to
              it.
            </p>
          )}
        </div>
        <div className="deck-footer">
          <div className="actions">
            <button
              disabled={!editable || !marks.length}
              onClick={() => adjacent(-1)}
            >
              ← Previous section
            </button>
            <button
              disabled={!editable || !marks.length}
              onClick={() => adjacent(1)}
            >
              Next section →
            </button>
            <button
              aria-pressed={loop.enabled}
              disabled={!editable}
              onClick={() => changeLoop({ ...loop, enabled: !loop.enabled })}
            >
              {loop.enabled ? "Loop on" : "Loop off"}
            </button>
          </div>
          <small>
            Keys 1–9: section · [ / ]: previous / next · Space: play / pause
          </small>
        </div>
      </section>
      <section className="timeline">
        <div className="timeline-toolbar">
          <h2>Performance timeline</h2>
          <div className="actions">
            <button disabled={!editable} onClick={() => seek(seconds - 5)}>
              −5s
            </button>
            <button disabled={!editable} onClick={() => seek(seconds + 5)}>
              +5s
            </button>
            <button
              disabled={!editable || s?.state !== "idle" || loading}
              onClick={async () => {
                setLoading(true);
                const r = await run<Peaks>("waveform", selection);
                if (r) setPeaks(r);
                setLoading(false);
              }}
            >
              {loading ? "Loading waveforms…" : "Refresh waveforms"}
            </button>
          </div>
        </div>
        {peaks ? (
          <EditorWaveform
            peaks={peaks}
            take={take}
            position={seconds}
            loop={loop}
            disabled={!editable}
            onSeek={seek}
            onRange={(a, b) =>
              void changeLoop({ enabled: true, start: a, end: b }, true)
            }
            onMarker={moveMarker}
          />
        ) : (
          <p className="empty">
            {loading
              ? "Loading recorded inputs…"
              : "Waveforms are available when the recorder is idle."}
          </p>
        )}
      </section>
      <details className="soundcheck-editor">
        <summary>Custom loop & playback options</summary>
        <div className="soundcheck-tools">
          <section>
            <h2>Selected passage</h2>
            <div className="loop-points">
              <TimeField
                label="Loop start"
                value={loop.start}
                max={duration}
                disabled={!editable}
                onChange={(n) => setLoop({ ...loop, start: n })}
              />
              <TimeField
                label="Loop end"
                value={loop.end}
                max={duration}
                disabled={!editable}
                onChange={(n) => setLoop({ ...loop, end: n })}
              />
            </div>
            <div className="actions">
              <button
                disabled={!editable}
                onClick={() => changeLoop({ ...loop, start: seconds })}
              >
                Start at playhead
              </button>
              <button
                disabled={!editable}
                onClick={() => changeLoop({ ...loop, end: seconds })}
              >
                End at playhead
              </button>
              <button disabled={!editable} onClick={() => changeLoop(loop)}>
                Apply range
              </button>
              <button
                disabled={!editable || loop.end <= loop.start}
                onClick={() => editSection(null)}
              >
                Save range as section
              </button>
            </div>
            <label className="fade-option">
              Boundary fade
              <select
                value={s?.soundcheck.transition_ms || 0}
                disabled={!editable}
                onChange={(e) =>
                  run("transition", { milliseconds: +e.target.value })
                }
              >
                <option value={0}>Off · original transients</option>
                <option value={3}>3 ms</option>
                <option value={5}>5 ms</option>
                <option value={10}>10 ms</option>
                <option value={20}>20 ms</option>
              </select>
            </label>
            <p className="hint">
              Optional fades soften loops and jumps. They affect every playback
              channel equally and do not alter saved audio.
            </p>
          </section>
        </div>
      </details>
      {sectionDraft && (
        <SectionDialog
          base={sectionDraft.base}
          index={sectionDraft.index}
          range={loop}
          duration={duration}
          position={seconds}
          disabled={!editable}
          onSave={save}
          onSeek={seek}
          onClose={() => setSectionDraft(null)}
        />
      )}
      <details className="routing-review">
        <summary>
          Channel matching & live microphones{" "}
          <span className="badge">
            {mismatches.length
              ? `${mismatches.length} name differences`
              : "Names match"}
            {live.length ? ` · ${live.length} live inputs` : ""}
          </span>
        </summary>
        <p>
          Each track returns at unity gain to the matching USB input. Labels
          help identify changes; they do not prove that the physical patch is
          the same. Choose live inputs before starting. Aux 17–18 switch
          together.
        </p>
        <div className="mapping-table">
          <table>
            <thead>
              <tr>
                <th>USB / input</th>
                <th>Recorded name</th>
                <th>Console now</th>
                <th>Keep live</th>
              </tr>
            </thead>
            <tbody>
              {Array.from({ length: 18 }, (_, i) => i + 1).map((n) => {
                const recorded = take.channels.find((c) => c.input === n);
                return (
                  <tr
                    key={n}
                    className={
                      recorded && currentNames.get(n) !== recorded.name
                        ? "name-difference"
                        : ""
                    }
                  >
                    <td>{n}</td>
                    <td>{recorded?.name || "Not recorded · silent USB"}</td>
                    <td>{currentNames.get(n) || "Not available"}</td>
                    <td>
                      <input
                        type="checkbox"
                        aria-label={`Keep input ${n} live`}
                        checked={live.includes(n)}
                        disabled={
                          !editable || s?.state !== "idle" || !s?.console.device
                        }
                        onChange={(e) => {
                          const numbers = n >= 17 ? [17, 18] : [n];
                          setLive((v) =>
                            e.target.checked
                              ? [...new Set([...v, ...numbers])].sort(
                                  (a, b) => a - b,
                                )
                              : v.filter((x) => !numbers.includes(x)),
                          );
                        }}
                      />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="hint">
          Return Live restores the saved input routing, including these
          channels. EQ, dynamics and faders stay as you set them.
        </p>
      </details>
      <dialog
        ref={dialog}
        onCancel={() => setReview(false)}
        aria-labelledby="soundcheck-review-title"
      >
        <h2 id="soundcheck-review-title">Start virtual soundcheck</h2>
        <p>
          {take.session} / {take.take}
        </p>
        <p>
          {mismatches.length
            ? `${mismatches.length} recorded names differ from the current console. Check Channel matching before continuing.`
            : "Recorded input names match the console labels."}
        </p>
        <p>
          {live.length
            ? `Inputs ${live.join(", ")} will stay live. Other channels switch to USB playback.`
            : "All console inputs switch to USB playback. Unrecorded channels will be silent."}
        </p>
        <p>
          Playback uses original track levels. Set listening levels in X AIR.
        </p>
        <div className="actions">
          <button onClick={() => setReview(false)}>Cancel</button>
          <button className="primary" disabled={!editable} onClick={start}>
            Start playback
          </button>
        </div>
      </dialog>
    </>
  );
}
