import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import ts from '../frontend/node_modules/typescript/lib/typescript.js';
async function source(file) {
  const js = ts.transpileModule(readFileSync(new URL('../frontend/src/' + file, import.meta.url), 'utf8'), {compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ES2022}}).outputText;
  return import('data:text/javascript;base64,' + Buffer.from(js).toString('base64'));
}
const {FaderTouch} = await source('fader-touch.ts');
const {deskPosition, deskDb} = await source('fader.ts');
const start = () => new FaderTouch(1,100,200,.5,231);

test('touch taps and small finger jitter cannot change a level', () => {
  const g=start();
  for (const [x,y] of [[100,200],[104,202],[97,206],[108,209]]) assert.equal(g.move(1,x,y,.5),null);
  assert.equal(g.intent,'pending');
});
test('horizontal and diagonal swipes stay scrolling even if the finger turns vertically', () => {
  for (const [x,y] of [[120,200],[80,200],[120,220],[80,170],[120,172]]) {
    const g=start();
    assert.equal(g.move(1,x,y,.5),null);
    assert.equal(g.intent,'scroll');
    assert.equal(g.move(1,100,0,.5),null);
    assert.equal(g.move(1,100,450,.5),null);
  }
});
test('deliberate vertical drag picks up the handle without jumping, then follows relative travel', () => {
  const g=start();
  assert.equal(g.move(1,102,189,.7),null);
  assert.equal(g.intent,'adjust');
  assert.ok(Math.abs(g.move(1,102,165.9,.7)-.8)<1e-12);
  assert.ok(Math.abs(g.move(1,98,212.1,.8)-.6)<1e-12);
});
test('a second finger cannot move or classify the first finger’s gesture', () => {
  const g=start();
  assert.equal(g.move(2,100,50,.5),null);
  assert.equal(g.intent,'pending');
  g.move(1,100,180,.5);
  assert.equal(g.move(2,100,100,.5),null);
  assert.equal(g.move(1,100,156.9,.5),.6);
});
test('touch travel respects both end stops and the existing Off detent', () => {
  for (const [min,max,detent] of [[-90,10,false],[-60,12,true],[-120,12,true]]) {
    const initial=deskPosition(-8,min,max,detent);
    const g=new FaderTouch(1,100,200,initial,231);
    g.move(1,100,180,initial);
    const upper=g.move(1,100,-1000,initial), lower=g.move(1,100,1200,initial);
    assert.equal(upper,1); assert.equal(lower,0);
    assert.equal(deskDb(upper,min,max,detent),max);
    if (detent) assert.ok(lower<deskPosition(min,min,max,detent)/2);
    else assert.equal(deskDb(lower,min,max,detent),min);
  }
});
test('each new gesture independently decides its direction', () => {
  const previous=start();previous.move(1,130,201,.5);
  const next=start();next.move(1,100,180,.5);
  assert.equal(next.move(1,100,156.9,.5),.6);
});
