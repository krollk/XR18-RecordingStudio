import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import ts from '../frontend/node_modules/typescript/lib/typescript.js';

const source = readFileSync(new URL('../frontend/src/live-commands.ts', import.meta.url), 'utf8');
const output = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 } }).outputText;
const { LiveCommands } = await import('data:text/javascript;base64,' + Buffer.from(output).toString('base64'));

function socket() {
  return { readyState: 1, sent: [], closed: false, send(data) { this.sent.push(JSON.parse(data)); }, close() { this.closed = true; } };
}

test('one loop-and-jump request reuses the socket and matches replies', async () => {
  const live = new LiveCommands(), ws = socket();
  live.attach(ws);
  const first = live.send('loop', { enabled: true, start: 20, end: 30, restart: true });
  const second = live.send('loop', { enabled: true, start: 40, end: 50, restart: true });
  assert.equal(ws.sent.length, 2);
  assert.equal(ws.sent[0].command, 'loop');
  assert.equal(ws.sent[0].payload.restart, true);
  assert.equal(live.receive({state: 'playing'}), false);
  live.receive({type: 'command-result', id: ws.sent[1].id, result: 'second'});
  live.receive({type: 'command-result', id: ws.sent[0].id, result: 'first'});
  assert.deepEqual(await Promise.all([first, second]), ['first', 'second']);
});

test('missing replies time out and never replay a command', async () => {
  const live = new LiveCommands(15), ws = socket();
  live.attach(ws);
  await assert.rejects(live.send('loop', {}), /No reply/);
  assert.equal(ws.closed, true);
  const replacement = socket();
  live.attach(replacement);
  assert.equal(replacement.sent.length, 0);
  assert.equal(live.receive({type: 'command-result', id: ws.sent[0].id, result: {}}), true);
});

test('disconnect immediately releases pending commands; reconnect can send again', async () => {
  const live = new LiveCommands(), ws = socket();
  live.attach(ws);
  const pending = assert.rejects(live.send('seek', {seconds: 5}), /connection lost/);
  live.disconnect(ws);
  await pending;
  await assert.rejects(live.send('loop', {}), /reconnecting/);
  const replacement = socket();
  live.attach(replacement);
  live.disconnect(ws); // A late event from the old socket must not clear the new one.
  const result = live.send('seek', {seconds: 6});
  live.receive({type: 'command-result', id: replacement.sent[0].id, result: {ok:true}});
  assert.deepEqual(await result, {ok:true});
});

test('server rejection and synchronous send failure release the request', async () => {
  const live = new LiveCommands(), ws = socket();
  live.attach(ws);
  const rejected = assert.rejects(live.send('loop', {}), /Invalid loop/);
  live.receive({type: 'command-result', id: ws.sent[0].id, error: 'Invalid loop'});
  await rejected;
  ws.send = () => { throw new Error('Socket failed'); };
  await assert.rejects(live.send('seek', {}), /Socket failed/);
  live.disconnect(ws);
});
