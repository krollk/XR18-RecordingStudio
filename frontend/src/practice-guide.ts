import type { LyricTimeline } from "./lyric-timeline";
import type { Manifest } from "./showtime-client";

export type PracticeSpan = LyricTimeline["sections"][number] & { first: number; last: number; beat: number };
export type GuideLevels = { reference: number; click: number; announcements: number };
export const defaultGuideLevels: GuideLevels = { reference: 1, click: .75, announcements: .75 };
export type GuideCue = { at: number; downbeat: boolean; voice?: { asset: string; until: number } };

const barKey = (section: string, bar: number) => section + "/" + bar;

export function practiceGuide(manifest: Manifest, spans: PracticeSpan[], mode: "band" | "reference"): GuideCue[] {
  const { song, voice, reference } = manifest;
  const announcements = new Map<string, string>();
  spans.forEach(({ section, start, end }, index) => {
    const next = spans[index + 1]?.section;
    if (next) announcements.set(barKey(section.id, end - start), next.spoken_label || next.name);
  });
  for (const cue of song.arrangement?.cues ?? []) {
    if (cue.bar != null) announcements.set(barKey(cue.section_id, cue.bar), cue.text);
  }
  function event(at: number, downbeat: boolean, key: string, until?: number): GuideCue {
    const label = announcements.get(key);
    const asset = label ? voice[label] : undefined;
    return { at, downbeat, voice: downbeat && asset && until !== undefined && until > at ? { asset, until } : undefined };
  }
  if (mode === "band") {
    return spans.flatMap(({ section, start, end, first, pulses, beat }) =>
      Array.from({ length: (end - start) * pulses }, (_, index) => {
        const bar = Math.floor(index / pulses) + 1;
        return event(first + index * beat, index % pulses === 0, barKey(section.id, bar), first + bar * pulses * beat);
      }));
  }
  if (!reference) return [];
  const ranges = reference.review?.unmapped_ranges ?? [];
  const anchors = reference.anchors;
  const bars = new Map<string, Map<number, number>>();
  for (const anchor of anchors) {
    const key = barKey(anchor.section_id, anchor.bar);
    const points = bars.get(key) ?? new Map<number, number>();
    points.set(anchor.beat, anchor.seconds);
    bars.set(key, points);
  }
  const spanBySection = new Map(spans.map((span, index) => [span.section.id, { span, index }]));
  return anchors.flatMap(({ section_id, bar, beat, seconds }) => {
    if (seconds < 0 || ranges.some(range => range.start <= seconds && seconds < range.end)) return [];
    const key = barKey(section_id, bar);
    const placement = spanBySection.get(section_id);
    if (beat !== 1 || !announcements.has(key) || !placement) return [event(seconds, beat === 1, key)];
    const { span, index } = placement;
    const next = spans[index + 1]?.section;
    const after = bar < span.end - span.start ? barKey(section_id, bar + 1) : next && barKey(next.id, 1);
    const end = after ? bars.get(after)?.get(1) : undefined;
    const points = bars.get(key);
    const complete = points?.size === span.pulses && Array.from({ length: span.pulses }, (_, i) => i + 1)
      .every(pulse => points.has(pulse));
    const fits = end !== undefined && !ranges.some(range => range.start < end && range.end > seconds);
    return [event(seconds, true, key, complete && fits ? end : undefined)];
  });
}

export function practiceClicks(context: AudioContext) {
  return [880, 1760].map(frequency => {
    const duration = .018;
    const buffer = context.createBuffer(1, Math.ceil(context.sampleRate * duration), context.sampleRate);
    const samples = buffer.getChannelData(0);
    for (let i = 0; i < samples.length; i++) {
      const time = i / context.sampleRate;
      samples[i] = Math.sin(2 * Math.PI * frequency * time) * .32 * Math.pow(.001 / .32, time / duration);
    }
    return buffer;
  });
}

export function voiceFor(cue: GuideCue, clips: Map<string, AudioBuffer>) {
  if (!cue.voice) return;
  const clip = clips.get(cue.voice.asset);
  if (clip && clip.duration <= cue.voice.until - cue.at) return clip;
}
