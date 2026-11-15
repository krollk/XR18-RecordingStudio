import type { ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { useApp } from "./store";
import { time } from "./api";
import type { Take } from "./types";

export function DeskTransport({
  take,
  mode = "multitrack",
  beforePlay,
  children,
}: {
  take: Take | null;
  mode?: "multitrack" | "audition";
  beforePlay?: () => Promise<boolean>;
  children?: ReactNode;
}) {
  const { status: s, connected, busy, run } = useApp();
  const duration = take ? take.frames / take.sample_rate : 0;
  const active =
    !!take &&
    s?.loaded?.session === take.session &&
    s?.loaded?.take === take.take &&
    s?.playback_generation === take.generation;
  const running = active && ["playing", "paused"].includes(s?.state || "");
  const wrongMode =
    running &&
    (mode === "audition"
      ? s?.playback_mode === "multitrack"
      : s?.playback_mode !== "multitrack");
  const start = async (seconds = 0, end?: number) => {
    if (beforePlay && !(await beforePlay())) return;
    if (!take) return;
    if (running) {
      if (end !== undefined)
        await run("loop", {
          enabled: true,
          start: seconds,
          end,
          restart: true,
        });
      else await run("seek", { seconds });
    } else
      await run("play", {
        session: take.session,
        take: take.take,
        mode,
        seconds,
        loop: {
          enabled: end !== undefined,
          start: seconds,
          end: end ?? duration,
        },
      });
  };
  const playAll = async () => {
    if (beforePlay && !(await beforePlay())) return;
    if (!take) return;
    const loop = { enabled: false, start: 0, end: duration };
    if (running) {
      // Clear the old section before seeking, otherwise the engine can jump
      // straight back inside that loop. Keep the current playback mode.
      if (!(await run("loop", loop))) return;
      if (!(await run("seek", { seconds: 0 }))) return;
      if (s?.state === "paused") await run("play");
    } else {
      await run("play", {
        session: take.session,
        take: take.take,
        mode,
        seconds: 0,
        loop,
      });
    }
  };
  const disabled =
    !connected || !!busy || wrongMode || (!running && s?.state !== "idle");
  return (
    <section className="desk-transport">
      <div className="desk-playbar">
        <div>
          <span className="eyebrow">
            {running
              ? s?.playback_mode === "audition"
                ? "STEREO MIX AUDITION"
                : s?.playback_mode === "stereo"
                  ? "RENDERED STEREO"
                  : "MULTITRACK SOUNDCHECK"
              : mode === "audition"
                ? "Main LR · stereo audition"
                : "MULTITRACK SOUNDCHECK"}
          </span>
          <strong>
            {take ? (
              `${take.session} / ${take.take}`
            ) : (
              <NavLink to="/library">Choose a take in Library</NavLink>
            )}
          </strong>
        </div>
        <b className="desk-clock">{time(running ? s?.engine.seconds : 0)}</b>
        <button
          className="primary"
          disabled={!take || disabled}
          onClick={async () => {
            if (running) await run(s?.state === "playing" ? "pause" : "play");
            else await start();
          }}
        >
          {running
            ? s?.state === "playing"
              ? "Pause"
              : "Resume"
            : mode === "audition"
              ? "Audition mix"
              : "Start soundcheck"}
        </button>
        <button disabled={!running || !!busy} onClick={() => run("stop")}>
          Stop
        </button>
      </div>
      <details className="playback-details">
        <summary>Sections, seek &amp; loop</summary>
        <button
          aria-pressed={!!s?.soundcheck.loop.enabled && running}
          disabled={!running || !!busy || wrongMode}
          onClick={() =>
            run("loop", {
              ...s?.soundcheck.loop,
              enabled: !s?.soundcheck.loop.enabled,
            })
          }
        >
          {s?.soundcheck.loop.enabled && running ? "Loop on" : "Loop off"}
        </button>
        <input
          aria-label="Playback position"
          type="range"
          min={0}
          max={Math.max(0, duration - 0.001)}
          step="0.01"
          value={running ? s?.engine.seconds || 0 : 0}
          disabled={!running || !!busy || wrongMode}
          onChange={(e) => run("seek", { seconds: +e.target.value })}
        />
        <div className="desk-sections">
          <button
            disabled={!take || duration <= 0 || disabled}
            title="Play the whole take from the beginning, without looping"
            className={running && !s?.soundcheck.loop.enabled ? "selected" : ""}
            aria-pressed={running && !s?.soundcheck.loop.enabled}
            onClick={playAll}
          >
            Play all
          </button>
          {take?.annotations.markers.map((m, i) => (
            <button
              key={`${m.name}-${i}`}
              disabled={disabled}
              title={`${time(m.seconds)}${m.end_seconds !== undefined ? ` – ${time(m.end_seconds)}` : ""}`}
              className={
                running &&
                s?.soundcheck.loop.enabled &&
                Math.abs(s.soundcheck.loop.start - m.seconds) < 0.001
                  ? "selected"
                  : ""
              }
              onClick={() => start(m.seconds, m.end_seconds)}
            >
              {m.name}
            </button>
          ))}
        </div>
      </details>
      {children}
      {wrongMode && (
        <p className="notice">
          Stop the current playback before starting{" "}
          {mode === "audition" ? "the Main LR mix" : "multitrack Soundcheck"}.
        </p>
      )}
    </section>
  );
}
