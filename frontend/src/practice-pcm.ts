import type { PCMReference } from "./showtime-client";
import { decodePracticeOpus, practiceOpus } from "./practice-opus";
import { cleanStemMix, stemNames, type StemMix } from "./stem-mix";
import { voiceFor, type GuideCue, type GuideLevels } from "./practice-guide";

export class PracticePCM {
  private node: AudioWorkletNode;
  private decoder?: OfflineAudioContext;
  private epoch = 0;
  private loaded = new Set<number>();
  private frame = 0;
  private clock: { contextTime: number; playableThrough: number } | null = null;
  private pumping: Promise<void> | null = null;
  private playing = false;
  private disposed = false;
  private problem = false;
  private constructor(private context: AudioContext, private pcm: PCMReference, private files: Record<string, Blob>,
    private changed: (buffering: boolean, ended: boolean) => void,
    private failed: (message: string) => void) {
    this.node = new AudioWorkletNode(context, "stem-pcm", { numberOfInputs: 0, numberOfOutputs: 1, outputChannelCount: [2] });
    this.node.connect(context.destination);
    this.node.port.onmessage = ({ data }) => {
      if (data.epoch !== this.epoch || this.disposed) return;
      // A report already queued when the user pressed pause belongs to the old motion.
      if (!this.playing && !data.paused && !data.ended) return;
      this.frame = data.ended ? 0 : data.frame;
      this.clock = !data.paused && !data.buffering && !data.ended
        ? { contextTime: data.contextTime, playableThrough: data.playableThrough } : null;
      if (data.ended) this.playing = false;
      this.changed(data.buffering, data.ended);
      if (this.playing && !this.pumping) {
        const epoch = this.epoch;
        this.pumping = this.fill().catch(error => {
          if (this.disposed || this.epoch !== epoch) return;
          this.problem = true; this.pause(); this.failed(String(error));
        }).finally(() => { this.pumping = null; });
      }
    };
  }
  static async create(context: AudioContext, pcm: PCMReference, files: Record<string, Blob>,
    changed: (buffering: boolean, ended: boolean) => void, failed: (message: string) => void) {
    // Keep the module on the Studio origin so its CSP permits loading it and
    // the practice service worker can cache the emitted asset for offline use.
    const workletUrl = new URL("./stem-pcm-worklet.js?no-inline", import.meta.url);
    await context.audioWorklet.addModule(workletUrl);
    return new PracticePCM(context, pcm, files, changed, failed);
  }
  seconds() {
    const rate = this.pcm.sample_rate;
    if (!this.clock) return this.frame / rate;
    // Both timestamps belong to the audio render clock. Message delivery jitter
    // and suspension therefore do not move the display independently of audio.
    const sinceReport = Math.max(0, this.context.currentTime - this.clock.contextTime);
    return Math.min(this.clock.playableThrough / rate, this.frame / rate + sinceReport);
  }
  private post(command: string, extra: object = {}) { this.node.port.postMessage({ command, epoch: this.epoch, ...extra }); }
  setGuide(cues: GuideCue[], clicks: AudioBuffer[], clips: Map<string, AudioBuffer>) {
    const voices: Record<string, Float32Array> = {};
    const events = cues.map(cue => {
      const clip = voiceFor(cue, clips);
      const voice = clip && cue.voice?.asset;
      if (clip && voice && !voices[voice]) voices[voice] = clip.getChannelData(0);
      return { frame: Math.round(cue.at * this.pcm.sample_rate), downbeat: cue.downbeat, voice };
    });
    this.post("guide", { events, clicks: clicks.map(clip => clip.getChannelData(0)), voices });
  }
  guideLevels(levels: GuideLevels) {
    this.post("guide-levels", { click: levels.click, voice: levels.announcements });
  }
  private async fill(starting = false) {
    const epoch = this.epoch;
    const index = this.pcm.chunks.findIndex(chunk => chunk.start_frame <= this.frame && this.frame < chunk.start_frame + chunk.frames);
    if (index < 0) return;
    const first = this.pcm.chunks[index];
    const remaining = first.start_frame + first.frames - this.frame;
    // Start on the first chunk when there is time to decode the following one
    // during playback. Close to a boundary, keep both chunks ready for a seek.
    const lookahead = starting && remaining >= 2 * this.pcm.sample_rate ? 0 : 1;
    for (let i = index; i <= Math.min(index + lookahead, this.pcm.chunks.length - 1); i++) {
      if (this.loaded.has(i)) continue;
      const chunk = this.pcm.chunks[i], file = this.files[chunk.asset];
      const compressed = this.pcm.encoding === practiceOpus;
      if (!file || (!compressed && file.size !== chunk.frames * 24)) throw new Error("Practice PCM chunk is missing or invalid");
      let bytes = await file.arrayBuffer();
      if (this.disposed || epoch !== this.epoch) return;
      if (compressed) {
        this.decoder ??= new OfflineAudioContext(2, 1, this.pcm.sample_rate);
        bytes = await decodePracticeOpus(this.decoder, bytes, chunk);
      }
      if (this.disposed || epoch !== this.epoch) return;
      this.node.port.postMessage({ command: "chunk", epoch, start: chunk.start_frame, frames: chunk.frames, bytes }, [bytes]);
      this.loaded.add(i);
    }
    for (const key of this.loaded) if (key < index) this.loaded.delete(key);
  }
  seek(seconds: number) {
    this.pause(); this.epoch++;
    this.frame = Math.min(this.pcm.frames - 1, Math.max(0, Math.round(seconds * this.pcm.sample_rate)));
    this.loaded.clear();
    this.post("reset", { frame: this.frame, total: this.pcm.frames, rate: this.pcm.sample_rate, scale: this.pcm.gain });
  }
  async play(seconds: number, mix: StemMix, levels: GuideLevels) {
    this.seek(seconds); this.problem = false;
    const epoch = this.epoch;
    await this.fill(true);
    if (epoch !== this.epoch || this.disposed || this.problem) return;
    this.mix(mix, levels.reference); this.guideLevels(levels); this.playing = true; this.post("play");
  }
  mix(value: StemMix, level = 1) {
    const mix = cleanStemMix(value);
    this.post("mix", { gains: [mix.reference_source === "master" ? 1 : 0,
      ...stemNames.map(name => mix.reference_source === "stems" && mix.stems[name].enabled ? mix.stems[name].volume : 0)], level });
  }
  pause() {
    this.frame = this.seconds() * this.pcm.sample_rate;
    this.clock = null;
    this.playing = false;
    this.post("pause");
  }
  dispose() { this.disposed = true; this.pause(); this.node.port.onmessage = null; this.node.disconnect(); this.node.port.close(); }
}
