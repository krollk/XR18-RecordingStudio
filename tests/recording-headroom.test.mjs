import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import ts from '../frontend/node_modules/typescript/lib/typescript.js';

const source = readFileSync(new URL('../frontend/src/recording-headroom.ts', import.meta.url), 'utf8');
const output = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 } }).outputText;
const { headroom } = await import('data:text/javascript;base64,' + Buffer.from(output).toString('base64'));

const sample = {
  sample_rate:48000, reserve_bytes:2000000000, free_bytes:2000000000+48000*18*3*3600,
  engine_online:true, state:"recording", active:{channels:Array(18)},
  engine:{capture_queue_capacity_blocks:128,capture_queue_high_water_blocks:95,capture_sync_max_ms:1365,xruns:0}
};
test("use actual capture count, reserve once, floor minutes and handle unavailable observations", () => {
  assert.equal(headroom(sample,2).minutes,60);
  assert.equal(headroom({...sample,active:null,armed:{channels:Array(9)}},2).minutes,120);
  assert.equal(headroom({...sample,free_bytes:1},2).minutes,0);
  for (const change of [{free_bytes:null},{storage_error:"absent"},{reserve_bytes:undefined},{sample_rate:0}])
    assert.equal(headroom({...sample,...change},2).minutes,null);
});
test("queue, sync and xrun warnings only refer to an active online capture", () => {
  const measure = (e,s={}) => headroom({...sample,...s,engine:{...sample.engine,...e}},2).warning;
  assert.equal(measure({}),false);
  assert.equal(measure({capture_queue_high_water_blocks:96}),true);
  assert.equal(measure({capture_sync_max_ms:1366}),true);
  assert.equal(measure({xruns:1}),true);
  assert.equal(measure({xruns:1},{state:"idle"}),false);
  assert.equal(measure({xruns:1},{engine_online:false}),false);
});
