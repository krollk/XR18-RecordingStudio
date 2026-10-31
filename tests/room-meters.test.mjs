import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import ts from '../frontend/node_modules/typescript/lib/typescript.js';
const source = readFileSync(new URL('../frontend/src/room-meters.ts', import.meta.url), 'utf8');
const output = ts.transpileModule(source, {compilerOptions: {target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022}}).outputText;
const { RoomMeterFeed } = await import('data:text/javascript;base64,' + Buffer.from(output).toString('base64'));
const frame = (extra = {}) => ({type:'room-meters', identity:'Desk', epoch:2, sequence:1, fresh:true, levels:[.2,.7,...Array(15).fill(0)], ...extra});

test('meter updates select input, linked pair and group peaks without changing control state', () => {
  const feed = new RoomMeterFeed();
  let changes=0; const off=feed.subscribe(()=>changes++);
  try {
    assert.equal(feed.receive({type:'command-result'}),false);
    assert.equal(feed.receive({state:'playing'}),false);
    assert.equal(feed.receive(frame()),true);
    assert.equal(feed.level([1],'Desk',2),.2);
    assert.equal(feed.level([1,2],'Desk',2),.7);
    assert.equal(feed.level([1,3],'Desk',2),.2);
    assert.equal(feed.level([1],'Other desk',2),0);
    assert.equal(feed.level([1],'Desk',3),0);
    assert.equal(changes,1);
    for(let n=2;n<=41;n++)feed.receive(frame({sequence:n,levels:Array(17).fill(n/100)}));
    assert.equal(changes,41);
    assert.equal(feed.level([1],'Desk',2),.41);
    off();feed.reset();assert.equal(changes,41);
  } finally { feed.reset(); }
});

test('disconnection, invalid packets and stale samples clear meters; fresh reconnect recovers', (t) => {
  t.mock.timers.enable({apis:['setTimeout']});
  const feed=new RoomMeterFeed();
  try {
    feed.receive(frame());
    t.mock.timers.tick(900); assert.equal(feed.level([2],'Desk',2),.7);
    feed.receive(frame({sequence:2}));
    t.mock.timers.tick(900); assert.equal(feed.level([2],'Desk',2),.7);
    t.mock.timers.tick(101); assert.equal(feed.level([2],'Desk',2),0);
    feed.receive(frame());feed.reset();assert.equal(feed.level([1],'Desk',2),0);
    feed.receive(frame({epoch:3}));assert.equal(feed.level([1],'Desk',2),0);
    assert.equal(feed.level([1],'Desk',3),.2);
    feed.receive(frame({fresh:false}));assert.equal(feed.level([1],'Desk',2),0);
    for(const levels of [[1],Array(17).fill(NaN),Array(17).fill(-1)]) {
      feed.receive(frame());assert.equal(feed.receive(frame({levels})),true);
      assert.equal(feed.level([1],'Desk',2),0);
    }
  } finally { feed.reset(); }
});
