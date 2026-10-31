import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import ts from '../frontend/node_modules/typescript/lib/typescript.js';
const output = ts.transpileModule(readFileSync(new URL('../frontend/src/group-levels.ts', import.meta.url), 'utf8'), {compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ES2022}}).outputText;
const { groupSummary, absoluteGroupGain, clampGroupGain, groupLayers, inputLevel, inputBase } = await import('data:text/javascript;base64,' + Buffer.from(output).toString('base64'));
const members = [{input:1,db:-8},{input:2,db:-12},{input:3,db:-18},{input:4,db:10,off:true}];
const scaleSource = ts.transpileModule(readFileSync(new URL('../frontend/src/fader.ts', import.meta.url), 'utf8'), {compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ES2022}}).outputText;
const { deskPosition, deskDb } = await import('data:text/javascript;base64,' + Buffer.from(scaleSource).toString('base64'));

test('XR Personal Mix input faders track effective levels and retain independent layers', () => {
  const bases = [-15.4, -9.6, -19, -18.6, -24.5, -29.7, -8.9];
  const gain = 12;
  const effective = bases.map(base => inputLevel(base, gain, false).level);
  assert.equal(effective[6], 3.0999999999999996);
  assert.equal(groupSummary(bases.map((db, i) => ({ input:i+1, db })), gain).level, effective[6]);
  const edited = inputBase(-5, gain, true);
  assert.equal(edited, -17);
  assert.equal(inputLevel(edited, gain, false).level, -5);
  assert.equal(inputLevel(-8.9, gain, false, 3.08).level, 3.08);
  assert.equal(inputBase(10, gain, true), -2);
  assert.deepEqual(bases, [-15.4,-9.6,-19,-18.6,-24.5,-29.7,-8.9]);
});

test('group Off disables effective edits; individual Off and finite floors stay independent', () => {
  assert.equal(inputLevel(-8, -60, false).groupOff, true);
  assert.equal(inputBase(-10, -60, true), null);
  assert.equal(inputLevel(-90, 12, true).off, true);
  assert.equal(inputLevel(-60, 0, false).off, false);
  assert.equal(inputBase(-119, -59, false), -60);
  assert.equal(inputBase(-89, 12, true), -89.999);
  assert.equal(inputBase(12, 12, false), 0);
});

test('group and input handles use identical positions for the same finite level', () => {
  for (const db of [-60,-45,-30,-18,-8,0,12]) {
    const position = deskPosition(db,-60,12,true);
    assert.equal(deskPosition(db,-120,12,true),position);
    assert.equal(deskDb(position,-60,12,true),db);
    assert.equal(deskDb(position,-120,12,true),db);
  }
  assert.ok(deskPosition(-100,-120,12,true)>0);
  assert.ok(deskPosition(-100,-120,12,true)<deskPosition(-60,-60,12,true));
  assert.equal(deskDb(deskPosition(-100,-120,12,true),-120,12,true),-100);
});

test('group position follows highest effective member, preserving balance and individual Off', () => {
  assert.equal(groupSummary(members,0).level,-8);
  const gain=absoluteGroupGain(-5,members,true);
  assert.equal(gain,3);
  assert.deepEqual(members.filter(m=>!m.off).map(m=>m.db+gain),[-5,-9,-15]);
  assert.equal(groupSummary(members,gain).highestInput,1);
  assert.equal(members[3].off,true);
  assert.equal(groupSummary(members,gain,[-9,-4,-12,-90]).level,-4);
  assert.equal(groupSummary(members,gain,[-9,-4,-12,-90]).highestInput,2);
});

test('all individual Off differs from Group Off and remembers the last adjustment', () => {
  const silent=members.map(m=>({...m,off:true}));
  assert.equal(groupSummary(silent,0).allOff,true);
  assert.equal(groupSummary(silent,0).off,true);
  assert.equal(absoluteGroupGain(-10,silent,true),null);
  const muted=groupSummary(members,-60);
  assert.equal(muted.off,true);
  assert.equal(muted.allOff,false);
  let layer=groupLayers({}, {}, 'drums', -4);
  layer=groupLayers(layer.gains,layer.restore_gains,'drums',-60);
  layer=groupLayers(layer.gains,layer.restore_gains,'drums',-60);
  assert.equal(layer.restore_gains.drums,-4);
  assert.equal(groupSummary(members,layer.restore_gains.drums).level,-12);
});

test('finite requests clamp to common headroom without becoming Off', () => {
  assert.equal(absoluteGroupGain(10,members,true),18);
  assert.equal(clampGroupGain(12,[{input:1,db:9},{input:2,db:-10}],true),1);
  assert.equal(clampGroupGain(12,[{input:1,db:9},{input:2,db:-10}],false),3);
  assert.ok(Math.abs(clampGroupGain(-10,[{input:1,db:-89},{input:2,db:-10}],true) + .999) < 1e-10);
  assert.ok(absoluteGroupGain(-120,members,false)>-60);
  assert.equal(groupSummary([{input:1,db:-60}],0).off,false);
});

test('Drums can move beyond +2.2 dB through the full effective fader range', () => {
  const drums = [{input:1,db:-19.8},{input:2,db:-9.8},{input:3,db:10,off:true}];
  for (const room of [true, false]) {
    const maximum = room ? 10 : 12;
    for (const level of [2.2, 3, 6, maximum]) {
      const gain = absoluteGroupGain(level,drums,room);
      assert.ok(Math.abs(groupSummary(drums,gain).level-level)<1e-10);
      assert.ok(Math.abs((drums[1].db+gain)-(drums[0].db+gain)-10)<1e-10);
      assert.equal(drums[2].off,true);
    }
    const gain = absoluteGroupGain(maximum,drums,room);
    let layers = groupLayers({}, {}, 'drums', gain);
    layers = groupLayers(layers.gains,layers.restore_gains,'drums',-60);
    assert.equal(clampGroupGain(layers.restore_gains.drums,drums,room),gain);
    assert.equal(absoluteGroupGain(maximum+20,drums,room),gain);
  }
  assert.equal(absoluteGroupGain(10,[{input:1,db:-89.999}],true),99.999);
  assert.equal(absoluteGroupGain(12,[{input:1,db:-60}],false),72);
});
