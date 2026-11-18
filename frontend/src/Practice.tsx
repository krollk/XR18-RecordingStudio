import { useEffect, useMemo, useRef, useState } from "react";
import { Showtime } from "./Showtime";
import { lyricTimeline } from "./lyric-timeline";
import { anchorAt, type Pack } from "./showtime-client";
import type { DisplayPosition } from "./song-clock";
import type { ReferenceInfo } from "./useReferencePlayback";
import { StageControls } from "./StageControls";
import { cleanStemMix, type StemMix } from "./stem-mix";
import { PracticePCM } from "./practice-pcm";

export function Practice({ pack, onExit }: { pack: Pack; onExit: () => void }) {
  const { song, voice, reference, warnings } = pack.manifest;
  const { sections } = useMemo(() => lyricTimeline(song), [song]);
  const spans = useMemo(() => {
    let time = 0;
    return sections.map(section => {
      const first = time, beat = 60 / section.bpm;
      time += (section.end - section.start) * section.pulses * beat;
      return { ...section, first, last: time, beat };
    });
  }, [sections]);
  const end = spans.at(-1)?.last ?? 0;
  const [mode, setMode] = useState<"band" | "reference">(reference ? "reference" : "band");
  const modeRef = useRef(mode); modeRef.current = mode;
  const [playing, setPlaying] = useState(false);
  const [bandStart, setBandStart] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const audio = useRef<AudioContext | null>(null);
  const origin = useRef(0);
  const elapsed = useRef(0);
  const effects = useRef<AudioScheduledSourceNode[]>([]);
  const clips = useRef(new Map<string, AudioBuffer>());
  const active = useRef(true);
  const pcm = useRef<PracticePCM | null>(null);
  const [buffering, setBuffering] = useState(false);
  const [stemMix, setStemMix] = useState(() => {
    try { return cleanStemMix(JSON.parse(localStorage.getItem("xr-practice-stems/" + pack.key) || "{}")); }
    catch { return cleanStemMix(); }
  });
  const seconds = () => mode === "reference" && reference?.pcm ? elapsed.current :
    audio.current && playing ? Math.max(elapsed.current, audio.current.currentTime - origin.current) : elapsed.current;
  function changeMix(value: Required<StemMix>) {
    setStemMix(value);
    pcm.current?.mix(value);
    try { localStorage.setItem("xr-practice-stems/" + pack.key, JSON.stringify(value)); }
    catch { /* The current mix remains usable if device storage is unavailable. */ }
  }

  function silence() {
    pcm.current?.pause();
    for (const source of effects.current) {
      try { source.stop(); } catch { /* Already stopped. */ }
    }
    effects.current = [];
  }
  function pause() {
    elapsed.current = seconds();
    silence();
    setPlaying(false);
  }
  function reposition(at: number, resume = false) {
    silence();
    setPlaying(false);
    setBuffering(false);
    elapsed.current = at;
    if (resume) void play(at);
    else pcm.current?.seek(at);
  }
  async function decoded(context: AudioContext, sha: string) {
    const old = clips.current.get(sha);
    if (old) return old;
    const decoded = await context.decodeAudioData(await pack.files[sha].arrayBuffer());
    clips.current.set(sha, decoded);
    return decoded;
  }
  async function play(at = elapsed.current) {
    setBusy(true);
    setError("");
    try {
      const context = audio.current ??= new AudioContext();
      await context.resume();
      if (mode === "reference" && reference?.pcm) {
        if (!pcm.current) pcm.current = await PracticePCM.create(context, reference.pcm, pack.files,
          (at, waiting, ended) => {
            if (modeRef.current !== "reference") return;
            elapsed.current = at; setBuffering(waiting);
            if (ended) { setPlaying(false); elapsed.current = 0; }
          }, message => { setError(message); setPlaying(false); });
        if (!active.current) { pcm.current.dispose(); pcm.current = null; return; }
        await pcm.current.play(at, stemMix);
        if (active.current) setPlaying(true);
        return;
      }
      const names = mode === "reference" && reference ? [reference.asset] : Object.values(voice);
      await Promise.all([...new Set(names)].map(sha => decoded(context, sha)));
      if (!active.current) return;
      if (mode === "reference" && reference) {
        const buffer = clips.current.get(reference.asset)!;
        elapsed.current = at < buffer.duration ? at : 0;
        const node = context.createBufferSource();
        node.buffer = buffer;
        node.connect(context.destination);
        node.onended = () => {
          if (effects.current.includes(node)) {
            elapsed.current = 0;
            setPlaying(false);
          }
        };
        origin.current = context.currentTime + .05 - elapsed.current;
        node.start(context.currentTime + .05, elapsed.current);
        effects.current.push(node);
      } else {
        elapsed.current = at < end ? at : 0;
        origin.current = context.currentTime + .05 - elapsed.current;
        setBandStart(value => value + 1);
      }
      setPlaying(true);
    } catch (problem) {
      setError(String(problem));
    } finally { if (active.current) setBusy(false); }
  }
  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
      silence();
      pcm.current?.dispose(); pcm.current = null;
      void audio.current?.close();
      audio.current = null;
      clips.current.clear();
    };
  }, []);
  useEffect(() => {
    if (!playing || mode !== "band" || !audio.current) return;
    const context = audio.current;
    const cues = new Map((song.arrangement?.cues ?? []).map(cue => [cue.section_id + "/" + cue.bar, cue.text]));
    let next = elapsed.current;
    const schedule = () => {
      const position = context.currentTime - origin.current;
      if (position >= end) {
        elapsed.current = end;
        setPlaying(false);
        return;
      }
      const horizon = position + .15;
      for (const [i, span] of spans.entries()) {
        if (span.last <= next || span.first >= horizon) continue;
        const first = Math.max(0, Math.ceil((next - span.first) / span.beat - 1e-8));
        for (let index = first; index < (span.end - span.start) * span.pulses; index++) {
          const at = span.first + index * span.beat;
          if (at >= horizon) break;
          const when = origin.current + at;
          if (when < context.currentTime) continue;
          const pulse = context.createOscillator(), level = context.createGain();
          const downbeat = index % span.pulses === 0;
          pulse.frequency.value = downbeat ? 1760 : 880;
          level.gain.setValueAtTime(.24, when);
          level.gain.exponentialRampToValueAtTime(.001, when + .018);
          pulse.connect(level).connect(context.destination);
          pulse.start(when);
          pulse.stop(when + .018);
          effects.current.push(pulse);
          pulse.onended = () => { effects.current = effects.current.filter(node => node !== pulse); };
          if (!downbeat) continue;
          const bar = index / span.pulses + 1;
          const nextSection = spans[i + 1]?.section;
          const label = cues.get(span.section.id + "/" + bar) ||
            (bar === span.end - span.start && nextSection ? nextSection.spoken_label || nextSection.name : "");
          const clip = clips.current.get(voice[label]);
          if (clip && clip.duration <= span.beat * span.pulses) {
            const node = context.createBufferSource();
            node.buffer = clip;
            node.connect(context.destination);
            node.start(when);
            effects.current.push(node);
            node.onended = () => { effects.current = effects.current.filter(source => source !== node); };
          }
        }
      }
      next = horizon;
    };
    schedule();
    const timer = window.setInterval(schedule, 25);
    return () => window.clearInterval(timer);
  }, [bandStart, end, mode, playing, song, spans, voice]);

  function bandPosition(offset = 0): DisplayPosition | null {
    const at = Math.max(0, seconds() - offset / 1000);
    const span = spans.find(section => section.first <= at && at < section.last);
    if (!span) return null;
    const pulse = (at - span.first) / span.beat, bar = Math.floor(pulse / span.pulses);
    return {
      phase: "song", song_bar: span.start + bar + 1, section_bar: bar + 1,
      section_bars: span.end - span.start, beat: Math.floor(pulse) % span.pulses + 1,
      beat_fraction: pulse % 1, beats: span.pulses, bpm: span.bpm, meter: span.section.meter || song.meter || "",
      offset: 0, section_id: span.section.id, section_name: span.section.name, upcoming: "",
      total_bars: spans.at(-1)?.end ?? 0, count_in_bar: 0, count_in_bars: 0, cue: "",
    };
  }
  const reading = useRef(bandPosition);
  reading.current = bandPosition;
  const feed = useMemo(() => ({
    read: () => reading.current(),
    readDelayed: (_run?: string, delay?: number) => reading.current(delay),
  }), []);
  const referenceInfo: ReferenceInfo | undefined = mode === "reference" && reference
    ? { asset: "downloaded", timing: "unverified", message: "", anchors: reference.anchors, review: reference.review } : undefined;
  function atFrame(): ReferenceInfo | null {
    if (!referenceInfo) return null;
    const at = seconds();
    const gap = referenceInfo.review?.unmapped_ranges?.some(range => range.start <= at && at < range.end);
    return { ...referenceInfo, position: { run_id: "practice", song_id: song.id, seconds: at,
      paused: !playing, pending: false, anchor: gap ? null : anchorAt(referenceInfo.anchors, at) } };
  }
  const targets = useMemo(() => {
    const duration = reference?.pcm ? reference.pcm.frames / reference.pcm.sample_rate : Infinity;
    return spans.flatMap(({ section, first }, index) => {
      const downbeat = mode === "band" ? first : reference?.anchors.find(anchor =>
        anchor.section_id === section.id && anchor.bar === 1 && anchor.beat === 1)?.seconds;
      if (downbeat == null) return [];
      // Some retained recordings begin just after the first section's downbeat.
      const at = index === 0 ? Math.max(0, downbeat) : downbeat;
      return at >= 0 && (mode === "band" || at < duration) ? [{ section, at, index }] : [];
    });
  }, [mode, reference, spans]);
  return <Showtime song={song} runId="practice" feed={feed} bypassSectionBpm={false}
    offsetMs={song.lyric_offset_ms ?? 0} reference={referenceInfo} referenceAtFrame={referenceInfo ? atFrame : undefined}
    connectionError={false} completed={false} onExit={onExit} timingStatus="Offline practice" staleTimingStatus="Offline practice"
    transportPaused={!playing}
    tabletControls={(sectionId, browseAction) => {
      const sectionIndex = spans.findIndex(({ section }) => section.id === sectionId);
      const at = seconds();
      const index = sectionIndex >= 0 ? sectionIndex : targets.filter(target => target.at <= at).at(-1)?.index ?? 0;
      const previous = targets.filter(target => target.index < index).at(-1);
      const current = targets.find(target => target.index === index);
      const next = targets.find(target => target.index > index);
      return <StageControls disabled={busy} browse={browseAction}
        transport={{ playing, playPause: mode === "reference" || end > 0
          ? () => playing ? pause() : void play() : undefined,
        stop: () => reposition(0),
        previous: previous ? () => reposition(previous.at, playing) : undefined,
        next: next ? () => reposition(next.at, playing) : undefined }}
        mix={mode === "reference" && reference?.pcm ? { value: stemMix, change: changeMix } : undefined}
        message={error ? <span role="alert">{error}</span> : (busy || buffering) ?
          <span role="status">{busy ? "Preparing practice audio…" : "Buffering practice audio…"}</span> : undefined}
        more={<>
          <label>Practice mode <select aria-label="Practice mode" value={mode} disabled={busy} onChange={event => {
            reposition(0); setMode(event.target.value as typeof mode);
          }}>
            <option value="band">Live band chart</option>
            {reference && <option value="reference">Reference practice</option>}
          </select></label>
          {targets.length > 0 && <label>Practice section <select aria-label="Practice section"
            value={current?.section.id ?? ""} disabled={busy} onChange={event => {
              const target = targets.find(({ section }) => section.id === event.target.value);
              if (target) reposition(target.at, playing);
            }}>
            {!current && <option value="">Choose a section</option>}
            {targets.map(({ section }) => <option key={section.id} value={section.id}>{section.name}</option>)}
          </select></label>}
          <button type="button" onClick={onExit}>Exit Practice</button>
          {warnings[0] && <small>{warnings[0]}</small>}
        </>} />;
    }} />;
}
