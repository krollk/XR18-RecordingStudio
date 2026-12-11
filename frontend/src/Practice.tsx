import { useToastNotice } from "./Feedback";
import { useEffect, useMemo, useRef, useState } from "react";
import { Showtime } from "./Showtime";
import { lyricTimeline } from "./lyric-timeline";
import { anchorAt, type Pack } from "./showtime-client";
import type { DisplayPosition } from "./song-clock";
import type { ReferenceInfo } from "./useReferencePlayback";
import { StageControls } from "./StageControls";
import { restoreStemMix, type StemMix } from "./stem-mix";
import { PracticePCM } from "./practice-pcm";
import { defaultGuideLevels, practiceClicks, practiceGuide, voiceFor, type GuideLevels } from "./practice-guide";

export function Practice({ pack, onExit }: { pack: Pack; onExit: () => void }) {
  const { song, reference, warnings } = pack.manifest;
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
  const [scheduledStart, setScheduledStart] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [guideNotice, setGuideNotice] = useState("");
  useToastNotice(error, "error");
  useToastNotice(guideNotice, "warning");
  const audio = useRef<AudioContext | null>(null);
  const origin = useRef(0);
  const elapsed = useRef(0);
  const effects = useRef<AudioScheduledSourceNode[]>([]);
  const clips = useRef(new Map<string, AudioBuffer>());
  const clicks = useRef<AudioBuffer[] | null>(null);
  const outputs = useRef<Record<keyof GuideLevels, GainNode> | null>(null);
  const active = useRef(true);
  const pcm = useRef<PracticePCM | null>(null);
  const [buffering, setBuffering] = useState(false);
  const [stemMix, setStemMix] = useState(() => {
    try { return restoreStemMix(JSON.parse(localStorage.getItem("xr-practice-stems/" + pack.key) || "{}")); }
    catch { return restoreStemMix(); }
  });
  const [levels, setLevels] = useState(() => {
    const values = { ...defaultGuideLevels };
    try {
      const saved = JSON.parse(localStorage.getItem("xr-practice-levels/" + pack.key) || "{}");
      for (const name of Object.keys(values) as (keyof GuideLevels)[]) {
        if (Number.isFinite(saved?.[name])) values[name] = Math.max(0, Math.min(1, saved[name]));
      }
    } catch { /* Use default levels if preferences are unavailable. */ }
    return values;
  });
  const guide = useMemo(() => practiceGuide(pack.manifest, spans, mode), [pack.manifest, spans, mode]);
  const seconds = () => mode === "reference" && reference?.pcm ? pcm.current?.seconds() ?? elapsed.current :
    audio.current && playing ? Math.max(elapsed.current, audio.current.currentTime - origin.current) : elapsed.current;
  function changeMix(value: Required<StemMix>) {
    setStemMix(value);
    pcm.current?.mix(value, levels.reference);
    try { localStorage.setItem("xr-practice-stems/" + pack.key, JSON.stringify(value)); }
    catch { /* The current mix remains usable if device storage is unavailable. */ }
  }
  function changeLevel(name: string, value: number) {
    const next = { ...levels, [name]: value };
    setLevels(next);
    if (name === "reference") pcm.current?.mix(stemMix, value);
    else pcm.current?.guideLevels(next);
    const output = outputs.current?.[name as keyof GuideLevels];
    if (output) output.gain.setTargetAtTime(value, output.context.currentTime, .005);
    try { localStorage.setItem("xr-practice-levels/" + pack.key, JSON.stringify(next)); }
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
    pcm.current?.seek(at);
    if (resume) void play(at);
  }
  async function decoded(context: AudioContext, sha: string) {
    const old = clips.current.get(sha);
    if (old) return old;
    const decoded = await context.decodeAudioData(await pack.files[sha].arrayBuffer());
    clips.current.set(sha, decoded);
    return decoded;
  }
  async function play(at = seconds()) {
    setBusy(true);
    setError("");
    try {
      const context = audio.current ??= new AudioContext();
      await context.resume();
      clicks.current ??= practiceClicks(context);
      const speech = [...new Set(guide.flatMap(cue => cue.voice ? [cue.voice.asset] : []))];
      const announcements = await Promise.allSettled(speech.map(asset => decoded(context, asset)));
      if (!active.current) return;
      setGuideNotice(mode === "reference" && guide.length === 0
        ? "No saved beats are available for click and announcements."
        : announcements.some(result => result.status === "rejected")
          ? "Some downloaded announcements could not play."
          : "");
      if (mode === "reference" && reference?.pcm) {
        if (!pcm.current) {
          const transport = await PracticePCM.create(context, reference.pcm, pack.files, (waiting, ended) => {
              if (modeRef.current !== "reference") return;
              setBuffering(waiting);
              if (ended) setPlaying(false);
            }, message => { setError(message); setPlaying(false); });
          if (!active.current) { transport.dispose(); return; }
          transport.setGuide(guide, clicks.current, clips.current);
          pcm.current = transport;
        }
        await pcm.current.play(at, stemMix, levels);
        if (active.current) setPlaying(true);
        return;
      }
      if (!outputs.current) {
        outputs.current = { reference: context.createGain(), click: context.createGain(), announcements: context.createGain() };
        for (const name of Object.keys(levels) as (keyof GuideLevels)[]) {
          outputs.current[name].gain.value = levels[name];
          outputs.current[name].connect(context.destination);
        }
      }
      if (mode === "reference" && reference) {
        const buffer = await decoded(context, reference.asset);
        if (!active.current) return;
        elapsed.current = at < buffer.duration ? at : 0;
        const node = context.createBufferSource();
        node.buffer = buffer;
        node.connect(outputs.current.reference);
        node.onended = () => {
          if (effects.current.includes(node)) {
            silence();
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
      }
      setScheduledStart(value => value + 1);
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
      clicks.current = null;
      outputs.current = null;
    };
  }, []);
  useEffect(() => {
    if (!playing || (mode === "reference" && reference?.pcm) || !audio.current || !outputs.current || !clicks.current) return;
    const context = audio.current;
    const buses = outputs.current;
    const beatSounds = clicks.current;
    let index = guide.findIndex(cue => cue.at >= elapsed.current);
    if (index < 0) index = guide.length;
    function scheduleClip(clip: AudioBuffer, when: number, bus: GainNode) {
      const node = context.createBufferSource();
      node.buffer = clip;
      node.connect(bus);
      node.onended = () => { effects.current = effects.current.filter(source => source !== node); };
      effects.current.push(node);
      node.start(when);
    }
    const schedule = () => {
      const position = context.currentTime - origin.current;
      if (mode === "band" && position >= end) {
        elapsed.current = end;
        setPlaying(false);
        return;
      }
      const horizon = position + .15;
      while (index < guide.length && guide[index].at < horizon) {
        const cue = guide[index++];
        const when = origin.current + cue.at;
        if (when < context.currentTime) continue;
        scheduleClip(beatSounds[Number(cue.downbeat)], when, buses.click);
        const voice = voiceFor(cue, clips.current);
        if (voice) scheduleClip(voice, when, buses.announcements);
      }
    };
    schedule();
    const timer = window.setInterval(schedule, 25);
    return () => window.clearInterval(timer);
  }, [scheduledStart, end, mode, playing, reference, guide]);

  function bandPosition(): DisplayPosition | null {
    const at = Math.max(0, seconds());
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
    reference={referenceInfo} referenceAtFrame={referenceInfo ? atFrame : undefined}
    connectionError={false} completed={false} onExit={onExit} timingStatus="Offline practice" staleTimingStatus="Offline practice"
    transportPaused={!playing}
    practiceJump={{
      available: id => !busy && targets.some(({section}) => section.id === id),
      jump: id => {
        const target = targets.find(({section}) => section.id === id);
        if (!busy && target) reposition(target.at, playing);
      },
    }}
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
        levels={{ values: mode === "reference" ? levels : { click: levels.click, announcements: levels.announcements },
          change: changeLevel }}
        message={busy || buffering ?
          <span role="status">{busy ? "Preparing practice audio…" : "Buffering practice audio…"}</span> : undefined}
        more={<>
          <label>Practice mode <select aria-label="Practice mode" value={mode} disabled={busy} onChange={event => {
            reposition(0); setGuideNotice(""); setMode(event.target.value as typeof mode);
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
