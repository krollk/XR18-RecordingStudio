/* All six stereo sources share this ONE source-frame cursor and resampler. */
class StemPCMProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.blocks = []; this.frame = 0; this.running = false;
    this.epoch = 0; this.ticks = 0; this.targets = [1, 0, 0, 0, 0, 0];
    this.gains = [...this.targets]; this.level = 1;
    this.port.onmessage = ({ data }) => {
      if (data.command === 'reset') {
        this.epoch = data.epoch; this.blocks = []; this.frame = data.frame;
        this.total = data.total; this.rate = data.rate; this.scale = data.scale;
        this.running = false;
      } else if (data.epoch !== this.epoch) return;
      else if (data.command === 'chunk') {
        this.blocks.push({ start: data.start, data: new Int16Array(data.bytes), frames: data.frames });
        this.blocks.sort((a, b) => a.start - b.start);
      }
      else if (data.command === 'play') this.running = true;
      else if (data.command === 'pause') this.running = false;
      else if (data.command === 'mix') { this.targets = data.gains; this.level = data.level; }
    };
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
      for (let source = 0; source < 6; source++) {
        this.gains[source] += (this.targets[source] - this.gains[source]) * smooth;
        for (let channel = 0; channel < 2; channel++) {
          const first = block.data[(frame - block.start) * 12 + source * 2 + channel] / 32767;
          const next = frame + 1 < this.total ? nextBlock.data[(frame + 1 - nextBlock.start) * 12 + source * 2 + channel] / 32767 : first;
          output[channel][i] += (first + (next - first) * fraction) * this.gains[source] * this.level * this.scale;
        }
      }
      this.frame = Math.min(this.total, this.frame + this.rate / sampleRate);
    }
    for (const channel of output) for (let i = 0; i < channel.length; i++)
      channel[i] = Math.max(-.99, Math.min(.99, channel[i]));
    if ((this.ticks += output[0].length) >= sampleRate / 40) {
      this.ticks = 0;
      this.port.postMessage({ epoch: this.epoch, frame: this.frame, buffering,
        paused: !this.running, ended: this.frame >= this.total });
    }
    return true;
  }
}
registerProcessor('stem-pcm', StemPCMProcessor);
