import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import test from 'node:test';
import esbuild from '../frontend/node_modules/esbuild/lib/main.js';

const src = new URL('../frontend/src/', import.meta.url);
const bundle = esbuild.buildSync({
  stdin: { resolveDir: fileURLToPath(src), contents: `
    export { PracticePCM } from './practice-pcm';
    export { anchorAt } from './showtime-client';
    export { referenceSongPosition, referenceLyricPosition } from './useReferencePlayback';
    export { chordCueAt, lyricTimeline } from './lyric-timeline';
  ` },
  bundle: true, write: false, format: 'esm',
  define: { 'import.meta.url': JSON.stringify(new URL('practice-pcm.ts', src).href) },
});
const { PracticePCM, anchorAt, referenceSongPosition, referenceLyricPosition, chordCueAt, lyricTimeline } =
  await import('data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].contents).toString('base64'));

globalThis.AudioWorkletNode = class {
  constructor(context) { this.port = context.port; }
  connect() {}
};

async function transport(sampleRate = 48000) {
  const messages = [];
  const port = { postMessage: data => messages.push(data) };
  const context = { port, currentTime: 10, audioWorklet: { addModule: async () => {} } };
  const frames = 22 * sampleRate;
  const pcm = await PracticePCM.create(context, { frames, sample_rate: sampleRate, chunks: [], gain: 1 },
    {}, () => {}, message => assert.fail(message));
  const play = seconds => pcm.play(seconds, {}, { reference: 1, click: 0, announcements: 0 });
  const send = (frame, fields = {}) => port.onmessage({ data: {
    epoch: messages.at(-1).epoch, frame, contextTime: context.currentTime, playableThrough: frames,
    paused: false, buffering: false, ended: false, ...fields,
  } });
  return { pcm, play, context, send, messages, frames };
}

test('downloaded reference shows the saved A5 during bar 12 between consecutive PCM reports', async () => {
  const { pcm, context, play, send } = await transport();
  const section = { id: 'verse', bars: 16, meter: '4/4', lyrics: [], chords: [
    { chord: 'D5', bar: 11, beat: 1.0504185295059827 },
    { chord: 'A5', bar: 12, beat: 4.9549371841351615 },
  ] };
  const song = { id: 'test', bpm: 140, arrangement: { sections: [section] } };
  const timeline = lyricTimeline(song);
  const anchors = [[12, 4, 20.62], [13, 1, 21.05], [13, 2, 21.48]]
    .map(([bar, beat, seconds]) => ({ bar, beat, seconds, section_id: section.id }));
  const display = () => {
    const seconds = pcm.seconds();
    const info = { anchors, position: { song_id: song.id, seconds, anchor: anchorAt(anchors, seconds) } };
    const position = referenceSongPosition(song, info);
    const cue = chordCueAt(timeline, referenceLyricPosition(song, info));
    return [position.song_bar, position.beat, timeline.chords.find(chord => chord.id === cue.id).chord.chord];
  };
  // Two consecutive device reports bracket BOTH the pickup and bar 13.
  const first = 1009280, second = 1010560, rate = 48000;
  await play(first / rate);
  send(first);
  const reportTime = context.currentTime;
  const atSourceFrame = frame => { context.currentTime = reportTime + (frame - first) / rate; };
  assert.deepEqual(display(), [12, 4, 'D5']);
  atSourceFrame(Math.floor(21.03062298917812 * rate));
  assert.deepEqual(display(), [12, 4, 'D5']);
  atSourceFrame(Math.ceil(21.03062298917812 * rate));
  assert.deepEqual(display(), [12, 4, 'A5']);
  // At 60 Hz, the next redraw after the first packet can sample a rendered
  // 128-frame quantum inside that 19 ms window without another port message.
  atSourceFrame(first + Math.floor(rate / 60 / 128) * 128);
  assert.deepEqual(display(), [12, 4, 'A5']);
  atSourceFrame(21.05 * rate + 1);
  assert.deepEqual(display(), [13, 1, 'A5']);
  atSourceFrame(second);
  send(second);
  assert.deepEqual(display(), [13, 1, 'A5']);
});

test('projection stops at available PCM, freezes on pause or buffering and resets across seeks and end', async () => {
  const rate = 44100;
  const { pcm, context, play, send, messages, frames } = await transport(rate);
  await play(1);
  context.currentTime += 1;
  assert.equal(pcm.seconds(), 1, 'Playback waits for its first rendered frame');
  send(rate, { playableThrough: rate + 500 });
  context.currentTime += .001;
  assert.ok(Math.abs(pcm.seconds() - 1.001) < 1e-10);
  context.currentTime += 1;
  assert.equal(pcm.seconds(), (rate + 500) / rate, 'A delayed stall report cannot run past decoded PCM');
  send(rate + 500, { buffering: true });
  context.currentTime += 3;
  assert.equal(pcm.seconds(), (rate + 500) / rate);
  send(rate + 600);
  context.currentTime += .01;
  const atPause = pcm.seconds();
  pcm.pause();
  context.currentTime += 1;
  send(rate + 600);
  assert.equal(pcm.seconds(), atPause, 'Queued playing reports cannot restart a paused clock');
  send(rate + 1050, { paused: true });
  assert.equal(pcm.seconds(), (rate + 1050) / rate, 'The confirmed pause cursor wins');
  const oldEpoch = messages.at(-1).epoch;
  pcm.seek(.5);
  send(rate + 1050, { paused: true, epoch: oldEpoch });
  assert.equal(pcm.seconds(), .5);
  await play(.5);
  send(frames - 1);
  context.currentTime += 1;
  assert.equal(pcm.seconds(), frames / rate);
  send(frames, { ended: true });
  assert.equal(pcm.seconds(), 0, 'Finished Practice returns to its start for replay');
});
