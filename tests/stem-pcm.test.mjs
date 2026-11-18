import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';

function mixer(rate = 48000) {
  let Processor;
  const messages = [];
  class Base { port = { postMessage: data => messages.push(data) }; }
  vm.runInNewContext(readFileSync(new URL('../frontend/src/stem-pcm-worklet.js', import.meta.url), 'utf8'), {
    AudioWorkletProcessor: Base, sampleRate: rate, registerProcessor: (_, value) => { Processor = value; },
  });
  const node = new Processor();
  const send = (command, extra = {}) => node.port.onmessage({ data: { command, epoch: 1, ...extra } });
  const process = () => { const output = [new Float32Array(128), new Float32Array(128)]; node.process([], [output]); return output; };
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
