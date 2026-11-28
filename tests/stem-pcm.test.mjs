import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';

function mixer(rate = 48000) {
  let Processor;
  const messages = [];
  class Base { port = { postMessage: data => messages.push(data) }; }
  const scope = { AudioWorkletProcessor: Base, sampleRate: rate, currentFrame: 0,
    registerProcessor: (_, value) => { Processor = value; } };
  vm.runInNewContext(readFileSync(new URL('../frontend/src/stem-pcm-worklet.js', import.meta.url), 'utf8'), scope);
  const node = new Processor();
  const send = (command, extra = {}) => node.port.onmessage({ data: { command, epoch: 1, ...extra } });
  const process = () => {
    const output = [new Float32Array(128), new Float32Array(128)];
    node.process([], [output]);
    scope.currentFrame += output[0].length;
    return output;
  };
  send('reset', { rate: 48000, total: 96000, frame: 0, scale: 1 });
  return { node, send, process, messages };
}
function chunk(start, frames) {
  const data = new Int16Array(frames * 12);
  for (let i = 0; i < frames; i++) for (let source = 0; source < 6; source++)
    data[i * 12 + source * 2] = data[i * 12 + source * 2 + 1] = source === 0 ? 10000 : 2000;
  return { start, frames, bytes: data.buffer };
}

test('master and all five stems have the same cursor with smooth live switching', () => {
  const { node, send, process } = mixer();
  send('chunk', chunk(0, 96000)); send('play');
  for (let i = 0; i < 10; i++) process();
  assert.equal(node.frame, 1280);
  send('mix', { gains: [0, 1, 1, 1, 1, 1], level: 1 });
  const output = process();
  assert.equal(node.frame, 1408);
  for (let i = 1; i < 128; i++) assert.ok(Math.abs(output[0][i] - output[0][i-1]) < .0001);
  send('pause'); process(); assert.equal(node.frame, 1408);
  send('play'); process(); assert.equal(node.frame, 1536);
});

test('missing PCM freezes all sources and recovers at the same frame', () => {
  const { node, send, process, messages } = mixer();
  send('play'); for (let i = 0; i < 20; i++) process();
  assert.equal(node.frame, 0); assert.equal(messages.at(-1).buffering, true);
  send('chunk', chunk(0, 256)); process(); assert.equal(node.frame, 128);
  process(); assert.equal(node.frame, 255);
  process(); assert.equal(node.frame, 255);
  send('chunk', chunk(256, 512)); process(); assert.equal(node.frame, 383);
  assert.ok(node.blocks.length <= 2);
});

test('a different device rate uses one resampling phase without accumulating stem drift', () => {
  const { node, send, process } = mixer(44100);
  send('chunk', chunk(0, 96000)); send('play');
  for (let i = 0; i < 100; i++) process();
  assert.ok(Math.abs(node.frame - 12800 * 48000 / 44100) < .00001);
  send('reset', { rate: 48000, total: 96000, frame: 72000, scale: 1 });
  send('chunk', chunk(48000, 48000)); send('play'); process();
  assert.ok(Math.abs(node.frame - (72000 + 128 * 48000 / 44100)) < .00001);
  send('mix', { gains: [0, 0, 1, 0, 0, 0], level: .8 });
  assert.equal(node.epoch, 1);
});

test('clock reports pair source frames with context time and the contiguous playable limit', () => {
  const { send, process, messages } = mixer(44100);
  send('reset', { rate: 48000, total: 1024, frame: 0, scale: 1 });
  send('chunk', chunk(0, 256));
  send('chunk', chunk(512, 512));
  send('play');
  process();
  const running = messages.at(-1);
  assert.equal(running.contextTime, 128 / 44100);
  assert.ok(Math.abs(running.frame - 128 * 48000 / 44100) < .00001);
  assert.equal(running.playableThrough, 255, 'A later chunk beyond a gap cannot extend the clock');
  assert.equal(running.buffering, false);
  process();
  assert.equal(messages.at(-1).buffering, true, 'Report a mid-quantum stall immediately');
  assert.equal(messages.at(-1).contextTime, 256 / 44100);
  send('chunk', chunk(256, 256));
  process();
  assert.equal(messages.at(-1).buffering, false);
  assert.equal(messages.at(-1).playableThrough, 1024);
  send('pause');
  process();
  assert.equal(messages.at(-1).paused, true);
  send('play');
  for (let i = 0; i < 8; i++) process();
  assert.equal(messages.at(-1).ended, true);
  assert.equal(messages.at(-1).frame, 1024);
});

test('downloaded click and voice share exact PCM frames through buffering, pause and seek', () => {
  const { node, send, process } = mixer();
  const click = new Float32Array(16).fill(.2);
  const voice = new Float32Array(64).fill(.4);
  send('guide', { events: [
    { frame: 300, downbeat: true, voice: 'announcement' },
    { frame: 410, downbeat: false },
  ], clicks: [click, click], voices: { announcement: voice } });
  send('guide-levels', { click: 1, voice: 1 });
  send('chunk', { start: 0, frames: 320, bytes: new Int16Array(320 * 12).buffer });
  send('play');
  process(); process();
  const [withBeat] = process();
  assert.equal(withBeat[43], 0);
  assert.ok(withBeat[44] > .4, 'Both guides begin on native frame 300');
  assert.ok(withBeat[60] > .25 && withBeat[60] < withBeat[44], 'Voice continues after the click');
  assert.equal(node.frame, 319);
  assert.ok(process()[0].every(sample => sample === 0), 'Buffering also freezes the guide');
  send('chunk', { start: 320, frames: 320, bytes: new Int16Array(320 * 12).buffer });
  const [afterBuffer] = process();
  assert.ok(afterBuffer[0] > .25, 'The voice resumes at its source position');
  assert.equal(afterBuffer[45], 0);
  assert.ok(afterBuffer[91] > .1, 'The next mapped click uses the same frame clock');
  send('pause');
  assert.ok(process()[0].every(sample => sample === 0));
  send('reset', { epoch: 2, rate: 48000, total: 96000, frame: 390, scale: 1 });
  send('chunk', { epoch: 2, start: 390, frames: 320, bytes: new Int16Array(320 * 12).buffer });
  send('guide-levels', { epoch: 2, click: 1, voice: 0 });
  send('play', { epoch: 2 });
  const [afterSeek] = process();
  assert.ok(afterSeek.slice(0, 20).every(sample => sample === 0), 'A seek skips the earlier announcement');
  assert.ok(afterSeek[20] > .1);
});
