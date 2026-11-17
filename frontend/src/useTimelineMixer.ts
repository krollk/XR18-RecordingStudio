import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import type { SongOptions } from "./song-types";

export type ListeningRange = { start: number; end: number; loop: boolean };
type MixerRun = ListeningRange & { id: string };
type MixerPosition = { seconds: number; paused: boolean; pending: boolean };
type Reply = { position: MixerPosition | null; warnings?: string[] };

export function useTimelineMixer(
  jobId: string,
  sectionId: string,
  revision: string,
  options: SongOptions | undefined,
  setPosition: (value: number) => void,
  setError: (value: string) => void,
) {
  const run = useRef<MixerRun | null>(null);
  const inFlight = useRef(false);
  const sequence = useRef(0);
  const mounted = useRef(false);
  const [active, setActive] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [busy, setBusy] = useState(false);
  const [warnings, setWarnings] = useState<string[]>([]);

  useEffect(() => {
    mounted.current = true;
    const abandon = () => {
      if (!run.current) return;
      const request_id = run.current.id;
      run.current = null;
      void fetch("/api/songs", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Studio-Client": "1" },
        body: JSON.stringify({ action: "reference-timeline-stop", request_id }),
        keepalive: true,
      }).catch(() => {});
    };
    const hide = () => {
      abandon();
      setActive(false);
      setPlaying(false);
    };
    window.addEventListener("pagehide", hide);
    return () => {
      mounted.current = false;
      window.removeEventListener("pagehide", hide);
      abandon();
    };
  }, []);

  function readPosition(reply: Reply) {
    if (!reply.position) {
      run.current = null;
      setActive(false);
      setPlaying(false);
    } else {
      setPlaying(!reply.position.paused);
      if (!reply.position.pending) setPosition(reply.position.seconds);
    }
  }

  useEffect(() => {
    if (!active) return;
    let released = false;
    let timer: ReturnType<typeof setTimeout>;
    const refresh = async () => {
      const current = run.current;
      if (current && !inFlight.current) {
        const version = sequence.current;
        try {
          const reply = await api<Reply>("songs", { action: "reference-timeline-position", request_id: current.id });
          if (!released && run.current === current && sequence.current === version) {
            if (!reply.position && !current.loop && playing) setPosition(current.end);
            readPosition(reply);
          }
        } catch (error) {
          if (!released && run.current === current) setError(String(error));
        }
      }
      if (!released && run.current) timer = setTimeout(refresh, 100);
    };
    void refresh();
    return () => { released = true; clearTimeout(timer); };
  }, [active, playing, setPosition, setError]);

  async function stopRun(updatePosition = false) {
    const current = run.current;
    if (!current) return;
    const reply = await api<Reply>("songs", { action: "reference-timeline-stop", request_id: current.id });
    if (run.current === current) {
      run.current = null;
      setActive(false);
      setPlaying(false);
      if (updatePosition && reply.position && !reply.position.pending) setPosition(reply.position.seconds);
    }
  }

  async function startRun(seconds: number, range: ListeningRange) {
    if (!mounted.current || !options) return;
    const current = { ...range, id: crypto.randomUUID() };
    run.current = current;
    try {
      const reply = await api<Reply>("songs", {
        action: "reference-timeline-start",
        request_id: current.id,
        id: jobId, section_id: sectionId, revision,
        seconds, start_seconds: range.start, end_seconds: range.end, loop: range.loop,
        accept_unverified: true,
        options: { ...options, reference: true },
      });
      if (run.current !== current) return;
      setActive(!!reply.position);
      setWarnings(reply.warnings ?? []);
      readPosition(reply);
    } catch (error) {
      if (run.current === current) await stopRun();
      throw error;
    }
  }

  async function transport(action: () => Promise<void>, propagate = false) {
    if (inFlight.current) return;
    inFlight.current = true;
    sequence.current++;
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (error) {
      if (propagate) throw error;
      if (mounted.current) setError(error instanceof Error ? error.message : String(error));
    } finally {
      inFlight.current = false;
      if (mounted.current) setBusy(false);
    }
  }

  function listen(seconds: number, range: ListeningRange) {
    return transport(async () => {
      await stopRun();
      await startRun(seconds, range);
    });
  }

  function toggle(seconds: number, range: ListeningRange) {
    const current = run.current;
    if (!current) return listen(seconds, range);
    return transport(async () => {
      const reply = await api<Reply>("songs", {
        action: playing ? "reference-timeline-pause" : "reference-timeline-resume", request_id: current.id,
      });
      if (run.current === current) readPosition(reply);
    });
  }

  function move(seconds: number, range: ListeningRange) {
    const current = run.current;
    if (!current) return;
    if (seconds >= range.end || current.start !== range.start || current.end !== range.end || current.loop !== range.loop) {
      if (!playing || seconds >= range.end) return transport(stopRun);
      return listen(seconds, range);
    }
    return transport(async () => {
      const reply = await api<Reply>("songs", { action: "reference-timeline-seek", request_id: current.id, seconds });
      if (run.current === current) readPosition(reply);
    });
  }

  async function stop() {
    if (run.current) await transport(() => stopRun(true), true);
  }

  return { active, playing, busy, warnings, listen, toggle, move, stop };
}
