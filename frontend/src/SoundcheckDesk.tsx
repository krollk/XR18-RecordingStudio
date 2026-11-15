import { useEffect, useRef, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { useApp } from "./store";
import { Modal } from "./Modal";
import { api } from "./api";
import type { Annotations, Loop, Peaks, Take } from "./types";
import { SectionDialog } from "./SectionDialog";
import { EditHistory } from "./EditHistory";
import { Pencil, Plus } from "lucide-react";
import { InputHardware } from "./InputHardware";
import { EditorWaveform } from "./EditorWaveform";
import { AudioEditPanel, type AudioEdit } from "./AudioEditPanel";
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
    prefs,
    setPrefs,
  } = useApp();
  const [sectionDraft, setSectionDraft] = useState<{
    base: Annotations;
    index: number | null;
    range: Loop;
  } | null>(null);
  useEffect(() => setSectionDraft(null), [reloadVersion]);
  function editSection(index: number | null, useRange = false) {
    setSectionDraft({
      base: structuredClone(take.annotations),
      index,
      range: { ...loop, enabled: useRange },
    });
  }
  const duration = take.frames / take.sample_rate;
  const remembered =
    prefs.passage?.generation === take.generation ? prefs.passage : undefined;
  const [peaks, setPeaks] = useState<Peaks | null>(null),
    [position, setPosition] = useState(remembered?.section.start ?? 0);
  const [loop, setLoop] = useState<Loop>(() => {
    const start = remembered?.section.start ?? 0,
      end = remembered?.section.end ?? duration;
    if (start < 0 || end < start || end > duration)
      return { enabled: false, start: 0, end: duration };
    const repeat =
      typeof remembered?.repeat === "boolean"
        ? remembered.repeat
        : !!remembered && remembered.section.kind !== "whole";
    return { enabled: repeat && end - start >= 0.05, start, end };
  });
  const [loading, setLoading] = useState(false),
    [live, setLive] = useState<number[]>(
      prefs.passage?.generation === take.generation
        ? prefs.passage.live_inputs
        : s?.soundcheck.live_inputs || [],
    );
  const [review, setReview] = useState(false);
  const [sourcesOpen, setSourcesOpen] = useState(false);
  const [audioEdit, setAudioEdit] = useState<AudioEdit | null>(null);
  const [editedTake, setEditedTake] = useState<Take | null>(null);
  const editPanel = useRef<HTMLDivElement>(null);
  const trimButton = useRef<HTMLButtonElement>(null);
  const editOpen = audioEdit !== null;
  useEffect(() => {
    if (editOpen) editPanel.current?.querySelector("h2")?.focus();
  }, [editOpen]);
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
  const whole = loop.start === 0 && loop.end === duration;
  const selected = whole
    ? -1
    : loop.start === loop.end
      ? marks.findIndex(
          (marker) =>
            marker.end_seconds === undefined && marker.seconds === loop.start,
        )
      : sectionIndex(marks, loop.start, loop.end);
  const namedRange = selected >= 0 && marks[selected].end_seconds !== undefined;
  const passageName =
    selected >= 0
      ? marks[selected].name
      : whole
        ? "Whole take"
        : "Selected range";
  useEffect(() => {
    const passage = {
      session: take.session,
      take: take.take,
      generation: take.generation,
      section: {
        kind: (whole || loop.end <= loop.start
          ? "whole"
          : namedRange
            ? "marker"
            : "custom") as "whole" | "marker" | "custom",
        ...(namedRange ? { index: selected } : {}),
        start: loop.end > loop.start ? loop.start : 0,
        end: loop.end > loop.start ? loop.end : duration,
      },
      repeat: loop.enabled,
      live_inputs: live,
    };
    setPrefs((p) =>
      JSON.stringify(p.passage) === JSON.stringify(passage)
        ? p
        : { ...p, passage },
    );
  }, [
    take.session,
    take.take,
    take.generation,
    loop.enabled,
    loop.start,
    loop.end,
    selected,
    namedRange,
    whole,
    duration,
    live.join(","),
  ]);
  const currentNames = new Map(s?.mixer.channels.map((c) => [c.input, c.name]));
  const mismatches = take.channels.filter(
    (c) => currentNames.get(c.input) !== c.name,
  );
  const verifiedRouting =
    connected && s?.console.state === "online" ? s.routing.mode : undefined;
  const actualLive = s?.soundcheck.live_inputs ?? [];
  const usbRouting =
    !s?.stereo_return_active &&
    (verifiedRouting === "playback" ||
      (verifiedRouting === "custom" &&
        s?.soundcheck.active &&
        s?.playback_mode === "multitrack" &&
        actualLive.length > 0));
  function sourceFor(input: number) {
    if (
      verifiedRouting === "recording" ||
      (usbRouting && actualLive.includes(input))
    )
      return "Live input";
    if (usbRouting) return "USB " + input;
    if (s?.stereo_return_active && verifiedRouting) return "Stereo routing";
    return "Source unverified";
  }
  const sourceTitle = usbRouting
    ? "USB soundcheck"
    : verifiedRouting === "recording"
      ? "Live inputs"
      : s?.stereo_return_active
        ? "Stereo routing"
        : "Routing unverified";
  const recordedCount = take.channels.filter(
    (c) => !actualLive.includes(c.input),
  ).length;
  const liveOnly = usbRouting
    ? actualLive
        .filter((n) => !take.channels.some((c) => c.input === n))
        .map((input) => ({
          input,
          name: currentNames.get(input) || "Input " + input,
        }))
    : [];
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
  async function movePlayhead(n: number) {
    n = Math.max(0, Math.min(duration - 0.001, n));
    if (active) {
      const result = await run("seek", { seconds: n });
      if (!result) return false;
    }
    setPosition(n);
    return true;
  }
  async function seek(n: number) {
    if (loop.enabled && (n < loop.start || n >= loop.end)) {
      if (!(await changeLoop({ ...loop, enabled: false }))) return;
    }
    await movePlayhead(n);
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
    const end = m.end_seconds ?? m.seconds;
    await jump({
      enabled: loop.enabled && end - m.seconds >= 0.05,
      start: m.seconds,
      end,
    });
  }
  async function jump(next: Loop) {
    if (next.enabled) {
      await changeLoop(next, true);
      return;
    }
    if (active && s?.soundcheck.loop.enabled && !(await changeLoop(next)))
      return;
    if (await movePlayhead(next.start)) setLoop(next);
  }
  async function selectRange(start: number, end: number) {
    const next = { enabled: false, start, end };
    if (active && s?.soundcheck.loop.enabled) await changeLoop(next);
    else setLoop(next);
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
    const result = await run("play", {
      ...selection,
      mode: "multitrack",
      seconds: position,
      loop,
      live_inputs: live,
    });
    if (result) setReview(false);
  }
  function requestPlay() {
    if (s?.state === "paused") {
      void run("play");
      return;
    }
    setReview(true);
  }
  function openAudioEdit() {
    setAudioEdit(
      (current) =>
        current ?? {
          operation: "trim",
          start: loop.end > loop.start ? loop.start : 0,
          end: loop.end > loop.start ? loop.end : duration,
        },
    );
    if (audioEdit) editPanel.current?.querySelector("h2")?.focus();
  }
  async function previewAudioEdit() {
    if (!audioEdit || audioEdit.operation !== "trim") return;
    if (
      !(await changeLoop(
        { enabled: true, start: audioEdit.start, end: audioEdit.end },
        true,
      ))
    )
      return;
    if (!active || s?.state === "paused") requestPlay();
  }
  async function saveAudioEdit() {
    if (!audioEdit || s?.state !== "idle") return;
    const result = await run<Take>("edit-take-audio", {
      ...selection,
      generation: take.generation,
      operation: audioEdit.operation,
      start_frame: Math.round(audioEdit.start * take.sample_rate),
      end_frame: Math.round(audioEdit.end * take.sample_rate),
    });
    if (result) {
      setEditedTake(result);
      setAudioEdit(null);
    }
  }
  async function openEditedTake() {
    if (!editedTake) return;
    const next = { session: editedTake.session, take: editedTake.take };
    if (await run("load", next)) setPrefs((p) => ({ ...p, selection: next }));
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
        enabled: loop.enabled && next.end_seconds - next.seconds >= 0.05,
        start: next.seconds,
        end: next.end_seconds,
      });
  }
  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">VIRTUAL SOUNDCHECK</span>
          <h1>Soundcheck</h1>
          <p>
            {take.session} / {take.take} · {take.channels.length} recorded
            inputs · {take.sample_rate / 1000} kHz
          </p>
        </div>
        <div className="actions">
          <button
            ref={trimButton}
            type="button"
            disabled={!editable}
            onClick={openAudioEdit}
          >
            Trim take
          </button>
          <NavLink className="button" to="/room">
            Room controls
          </NavLink>
          <NavLink className="button" to="/library">
            Choose take
          </NavLink>
        </div>
      </div>
      {editedTake && (
        <div className="notice audio-edit-result" role="status">
          <span>
            Saved edited take <strong>{editedTake.take}</strong> ·{" "}
            {formatTime(editedTake.frames / editedTake.sample_rate)}
          </span>
          <button
            type="button"
            disabled={!editable || s?.state !== "idle"}
            onClick={openEditedTake}
          >
            Open edited take
          </button>
        </div>
      )}
      {!active && ["playing", "paused"].includes(s?.state || "") && (
        <p className="notice">
          Another take or playback mode is active. Stop playback to prepare this
          Soundcheck.
        </p>
      )}
      <div className="soundcheck-desk">
        <section
          className="soundcheck-transport"
          aria-label="Soundcheck transport"
        >
          <div className="actions">
            <button
              className="primary"
              disabled={!editable}
              onClick={() =>
                active && s?.state === "playing" ? run("pause") : requestPlay()
              }
            >
              {active
                ? s?.state === "playing"
                  ? "Pause"
                  : "Resume"
                : "Start soundcheck"}
            </button>
            <button disabled={!editable || !active} onClick={() => run("stop")}>
              Stop
            </button>
            <button
              aria-pressed={loop.enabled}
              disabled={!editable || loop.end - loop.start < 0.05}
              onClick={() => changeLoop({ ...loop, enabled: !loop.enabled })}
            >
              {whole ? "Repeat take" : "Repeat section"}
            </button>
          </div>
          <div className="soundcheck-position">
            <span>
              {active
                ? s?.state === "playing"
                  ? "Playing"
                  : "Paused"
                : "Ready"}{" "}
              · {passageName}
            </span>
            <strong className="deck-clock">
              {formatTime(seconds)} <small>/ {formatTime(duration)}</small>
            </strong>
          </div>
        </section>
        <div className="soundcheck-sources">
          <div className="soundcheck-source-summary">
            <strong>{sourceTitle}</strong>
            {usbRouting && (
              <span>
                {active ? recordedCount + " recorded" : "Playback stopped"} ·{" "}
                {actualLive.length} live
              </span>
            )}
          </div>
          <div className="actions">
            <button
              type="button"
              aria-expanded={sourcesOpen}
              aria-controls="soundcheck-sources"
              onClick={() => setSourcesOpen((open) => !open)}
            >
              Review sources
            </button>
            {s?.soundcheck.return_available && (
              <button
                type="button"
                disabled={!editable}
                onClick={() => run("return-live")}
                aria-label="Return Live, stop playback and restore live inputs"
              >
                Return Live
              </button>
            )}
          </div>
        </div>
        <div id="soundcheck-sources" hidden={!sourcesOpen}>
          <section
            className="routing-review"
            aria-labelledby="soundcheck-source-title"
          >
            <div className="timeline-toolbar">
              <h2 id="soundcheck-source-title">Track sources</h2>
              <span className="badge">
                {mismatches.length
                  ? mismatches.length + " name differences"
                  : "Names match"}
              </span>
            </div>
            <p>
              Recorded tracks play through their matching USB inputs. Choose
              which inputs stay live before starting playback.
            </p>
            <div className="mapping-table">
              <table>
                <thead>
                  <tr>
                    <th>Input</th>
                    <th>Recorded name</th>
                    <th>Console now</th>
                    <th>Current source</th>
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
                        <td>{recorded?.name || "Unrecorded"}</td>
                        <td>{currentNames.get(n) || "Unavailable"}</td>
                        <td>
                          {sourceFor(n)}
                          {usbRouting &&
                          !actualLive.includes(n) &&
                          !recorded &&
                          active
                            ? " · silent"
                            : ""}
                        </td>
                        <td>
                          <input
                            type="checkbox"
                            aria-label={"Keep input " + n + " live"}
                            checked={live.includes(n)}
                            disabled={
                              !editable ||
                              s?.state !== "idle" ||
                              !s?.console.device
                            }
                            onChange={(e) => {
                              const inputs = n >= 17 ? [17, 18] : [n];
                              const checked = e.currentTarget.checked;
                              setLive((value) =>
                                checked
                                  ? [...new Set([...value, ...inputs])].sort(
                                      (a, b) => a - b,
                                    )
                                  : value.filter(
                                      (input) => !inputs.includes(input),
                                    ),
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
          </section>
        </div>
        <div className="soundcheck-work">
          <section
            className="soundcheck-sections"
            aria-labelledby="soundcheck-sections-title"
          >
            <div className="timeline-toolbar">
              <h2 id="soundcheck-sections-title">Sections</h2>
              <button
                className="primary"
                disabled={!editable}
                onClick={() => editSection(null)}
              >
                <Plus size={16} /> Add section
              </button>
            </div>
            <div className="soundcheck-section-list">
              <div
                className={
                  "soundcheck-section-row" + (whole ? " is-selected" : "")
                }
              >
                <div>
                  <strong>Whole take</strong>
                  <small>
                    {formatTime(duration)}
                    {whole ? " · Selected" : ""}
                  </small>
                </div>
                <button
                  type="button"
                  disabled={!editable}
                  aria-label="Jump to whole take"
                  onClick={() =>
                    jump({ enabled: false, start: 0, end: duration })
                  }
                >
                  Jump
                </button>
              </div>
              {marks.map((mark, index) => (
                <div
                  className={
                    "soundcheck-section-row" +
                    (selected === index ? " is-selected" : "")
                  }
                  key={index}
                >
                  <div>
                    <strong>{mark.name}</strong>
                    <small>
                      {formatTime(mark.seconds)}
                      {mark.end_seconds !== undefined
                        ? " – " + formatTime(mark.end_seconds)
                        : ""}
                      {selected === index ? " · Selected" : ""}
                    </small>
                  </div>
                  <div className="actions">
                    <button
                      type="button"
                      disabled={!editable}
                      aria-label={"Jump to " + mark.name}
                      onClick={() => choose(index)}
                    >
                      Jump
                    </button>
                    <button
                      type="button"
                      disabled={!editable}
                      aria-label={"Edit section " + mark.name}
                      onClick={() => editSection(index)}
                    >
                      <Pencil size={13} /> Edit
                    </button>
                  </div>
                </div>
              ))}
              {!marks.length && (
                <p className="empty compact">
                  Add a section, or select a range on the timeline and save it.
                </p>
              )}
            </div>
            <div className="soundcheck-section-footer">
              <EditHistory
                value={take.annotations}
                disabled={!editable}
                onReload={reloadEdits}
                onAction={async (action) => {
                  const next = await run<Annotations>("annotations", {
                    ...selection,
                    generation: take.generation,
                    revision: take.annotations.revision,
                    action,
                  });
                  if (next) setTake({ ...take, annotations: next });
                }}
              />
              <small>Keys 1–9 to jump · [ / ] for previous and next</small>
            </div>
          </section>
          <section
            className="timeline soundcheck-timeline"
            aria-labelledby="soundcheck-timeline-title"
          >
            <div className="timeline-toolbar">
              <h2 id="soundcheck-timeline-title">Timeline</h2>
              <span className="hint">Shared playhead</span>
            </div>
            {!audioEdit && (
              <div className="soundcheck-range">
                <span>
                  {whole
                    ? "Select a range to save a section"
                    : formatTime(loop.start) + " – " + formatTime(loop.end)}
                </span>
                <div className="actions">
                  <button
                    disabled={!editable || seconds >= duration}
                    onClick={() =>
                      selectRange(
                        seconds,
                        seconds < loop.end ? loop.end : duration,
                      )
                    }
                  >
                    Set start here
                  </button>
                  <button
                    disabled={!editable || seconds <= 0}
                    onClick={() =>
                      selectRange(
                        seconds > loop.start ? loop.start : 0,
                        seconds,
                      )
                    }
                  >
                    Set end here
                  </button>
                  <button
                    className="primary"
                    disabled={
                      !editable || whole || loop.end - loop.start < 0.05
                    }
                    onClick={() => editSection(null, true)}
                  >
                    Save as section
                  </button>
                </div>
              </div>
            )}
            {audioEdit && (
              <div ref={editPanel}>
                <AudioEditPanel
                  edit={audioEdit}
                  frames={take.frames}
                  rate={take.sample_rate}
                  channels={take.channels.length}
                  position={seconds}
                  disabled={!editable}
                  playing={active}
                  saving={busy === "edit-take-audio"}
                  onChange={setAudioEdit}
                  onPreview={() => void previewAudioEdit()}
                  onStop={() => void run("stop")}
                  onSave={() => void saveAudioEdit()}
                  onClose={() => {
                    setAudioEdit(null);
                    trimButton.current?.focus();
                  }}
                />
              </div>
            )}
            {peaks ? (
              <EditorWaveform
                peaks={peaks}
                take={take}
                position={seconds}
                loop={
                  audioEdit
                    ? {
                        enabled: true,
                        start: audioEdit.start,
                        end: audioEdit.end,
                      }
                    : loop
                }
                showRange={!!audioEdit || !whole || loop.enabled}
                disabled={!editable}
                onSeek={seek}
                rangeAction={audioEdit?.operation}
                sources={Object.fromEntries(
                  take.channels.map((c) => [c.input, sourceFor(c.input)]),
                )}
                liveOnly={liveOnly}
                onRange={(a, b) => {
                  if (audioEdit)
                    setAudioEdit(
                      (draft) => draft && { ...draft, start: a, end: b },
                    );
                  else void selectRange(a, b);
                }}
                onMarker={audioEdit ? undefined : moveMarker}
              />
            ) : (
              <p className="empty">
                {loading
                  ? "Loading recorded inputs…"
                  : "Waveforms are available when the recorder is idle."}
              </p>
            )}
            <label className="soundcheck-scrub">
              Playhead
              <input
                type="range"
                aria-label="Seek all tracks"
                min={0}
                max={duration}
                step="any"
                value={seconds}
                disabled={!editable}
                onChange={(event) => void seek(+event.target.value)}
              />
            </label>
          </section>
        </div>
        <details className="soundcheck-editor">
          <summary>Advanced playback &amp; inputs</summary>
          <div className="soundcheck-advanced">
            <label className="fade-option">
              Boundary fade
              <select
                value={s?.soundcheck.transition_ms || 0}
                disabled={!editable}
                onChange={(event) =>
                  run("transition", { milliseconds: +event.target.value })
                }
              >
                <option value={0}>Off · original transients</option>
                {[3, 5, 10, 20].map((ms) => (
                  <option key={ms} value={ms}>
                    {ms} ms
                  </option>
                ))}
              </select>
            </label>
            <button
              disabled={!editable || s?.state !== "idle" || loading}
              onClick={async () => {
                setLoading(true);
                const next = await run<Peaks>("waveform", selection);
                if (next) setPeaks(next);
                setLoading(false);
              }}
            >
              Refresh waveforms
            </button>
          </div>
          <details className="soundcheck-input-gains">
            <summary>Input gain &amp; 48 V</summary>
            <div className="input-gain-bank">
              {take.channels
                .filter((c) => c.input <= 16)
                .map((c) => (
                  <div key={c.input}>
                    <strong>
                      Input {c.input} · {currentNames.get(c.input) || c.name}
                    </strong>
                    <InputHardware channel={c.input} compact />
                  </div>
                ))}
            </div>
          </details>
        </details>
      </div>
      {sectionDraft && (
        <SectionDialog
          base={sectionDraft.base}
          index={sectionDraft.index}
          range={sectionDraft.range}
          duration={duration}
          position={seconds}
          disabled={!editable}
          onSave={save}
          onSeek={seek}
          onClose={() => setSectionDraft(null)}
          onCutAudio={(start, end) => {
            setSectionDraft(null);
            setAudioEdit({ operation: "cut", start, end });
          }}
        />
      )}
      {review && (
        <Modal
          title="Start virtual soundcheck"
          onClose={() => setReview(false)}
        >
          <p>
            {take.session} / {take.take}
          </p>
          <p>
            {mismatches.length
              ? `${mismatches.length} recorded names differ from the current console. Review sources before continuing.`
              : "Recorded input names match the console labels."}
          </p>
          <p>
            {live.length
              ? `Inputs ${live.join(", ")} will stay live. Other channels switch to USB playback.`
              : "All console inputs switch to USB playback. Unrecorded channels will be silent."}
          </p>
          <p>
            Playback uses original track levels. Adjust listening levels in Room
            Control or X AIR.
          </p>
          <div className="actions">
            <button onClick={() => setReview(false)}>Cancel</button>
            <button className="primary" disabled={!editable} onClick={start}>
              Start playback
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
