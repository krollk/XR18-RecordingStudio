/* All six stereo sources share this ONE source-frame cursor and resampler. */
class StemPCMProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.blocks = []; this.frame = 0; this.running = false;
    this.epoch = 0; this.ticks = 0; this.targets = [1, 0, 0, 0, 0, 0];
    this.gains = [...this.targets]; this.level = 1; this.levelTarget = 1;
    this.guide = []; this.guideIndex = 0; this.clickClip = null; this.voiceClip = null;
    this.clickLevel = 0; this.voiceLevel = 0; this.clickTarget = 0; this.voiceTarget = 0;
    this.port.onmessage = ({ data }) => {
      if (data.command === 'reset') {
        this.epoch = data.epoch; this.blocks = []; this.frame = data.frame;
        this.total = data.total; this.rate = data.rate; this.scale = data.scale;
        this.running = false; this.reportedState = null;
        const index = this.guide.findIndex(event => event.frame >= this.frame);
        this.guideIndex = index === -1 ? this.guide.length : index;
        this.clickClip = this.voiceClip = null;
      } else if (data.epoch !== this.epoch) return;
      else if (data.command === 'chunk') {
        this.blocks.push({ start: data.start, data: new Int16Array(data.bytes), frames: data.frames });
        this.blocks.sort((a, b) => a.start - b.start);
      }
      else if (data.command === 'play') this.running = true;
      else if (data.command === 'pause') this.running = false;
      else if (data.command === 'mix') { this.targets = data.gains; this.levelTarget = data.level; }
      else if (data.command === 'guide') { this.guide = data.events; this.clicks = data.clicks; this.voices = data.voices; }
      else if (data.command === 'guide-levels') { this.clickTarget = data.click; this.voiceTarget = data.voice; }
    };
  }
  guideSample(smooth) {
    while (this.guide[this.guideIndex]?.frame <= this.frame) {
      const event = this.guide[this.guideIndex++];
      this.clickStart = event.frame;
      this.clickClip = this.clicks[Number(event.downbeat)];
      if (event.voice) {
        this.voiceStart = event.frame;
        this.voiceClip = this.voices[event.voice];
      }
    }
    this.clickLevel += (this.clickTarget - this.clickLevel) * smooth;
    this.voiceLevel += (this.voiceTarget - this.voiceLevel) * smooth;
    const rate = sampleRate / this.rate;
    const click = this.clickClip?.[Math.floor((this.frame - this.clickStart) * rate)];
    const voice = this.voiceClip?.[Math.floor((this.frame - this.voiceStart) * rate)];
    if (click === undefined) this.clickClip = null;
    if (voice === undefined) this.voiceClip = null;
    return (click ?? 0) * this.clickLevel + (voice ?? 0) * this.voiceLevel;
  }
  process(_inputs, outputs) {
    const output = outputs[0];
    let buffering = false;
    const smooth = 1 - Math.exp(-1 / (.005 * sampleRate));
    for (let i = 0; i < output[0].length; i++) {
      if (!this.running || this.frame >= this.total) continue;
      const frame = Math.floor(this.frame), fraction = this.frame - frame;
      while (this.blocks.length && this.blocks[0].start + this.blocks[0].frames <= frame) this.blocks.shift();
      const block = this.blocks[0];
      const nextBlock = block && frame + 1 >= block.start + block.frames ? this.blocks[1] : block;
      // Freeze every source and the display together if either required PCM
      // frame is missing. Never advance one stem while another buffers.
      if (!block || block.start > frame || (frame + 1 < this.total && (!nextBlock || nextBlock.start > frame + 1))) {
        buffering = true; continue;
      }
      this.level += (this.levelTarget - this.level) * smooth;
      for (let source = 0; source < 6; source++) {
        this.gains[source] += (this.targets[source] - this.gains[source]) * smooth;
        for (let channel = 0; channel < 2; channel++) {
          const first = block.data[(frame - block.start) * 12 + source * 2 + channel] / 32767;
          const next = frame + 1 < this.total ? nextBlock.data[(frame + 1 - nextBlock.start) * 12 + source * 2 + channel] / 32767 : first;
          output[channel][i] += (first + (next - first) * fraction) * this.gains[source] * this.level * this.scale;
        }
      }
      if (this.guide.length) {
        const guide = this.guideSample(smooth);
        output[0][i] += guide;
        output[1][i] += guide;
      }
      this.frame = Math.min(this.total, this.frame + this.rate / sampleRate);
    }
    for (const channel of output) for (let i = 0; i < channel.length; i++)
      channel[i] = Math.max(-.99, Math.min(.99, channel[i]));
    if (this.total === undefined) return true;
    const ended = this.frame >= this.total;
    const state = ended ? 'ended' : !this.running ? 'paused' : buffering ? 'buffering' : 'playing';
    this.ticks += output[0].length;
    if (state !== this.reportedState || (this.running && !ended && this.ticks >= sampleRate / 40)) {
      this.ticks = 0;
      this.reportedState = state;
      let available = this.frame;
      for (const block of this.blocks) {
        if (block.start > available) break;
        available = Math.max(available, block.start + block.frames);
      }
      // The resampler needs the following sample, except at the end of the song.
      const playableThrough = available >= this.total ? this.total : Math.max(this.frame, available - 1);
      this.port.postMessage({ epoch: this.epoch, frame: this.frame, buffering, paused: !this.running, ended,
        contextTime: (currentFrame + output[0].length) / sampleRate, playableThrough });
    }
    return true;
  }
}
registerProcessor('stem-pcm', StemPCMProcessor);
