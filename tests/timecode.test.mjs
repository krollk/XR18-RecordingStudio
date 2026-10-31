import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import ts from '../frontend/node_modules/typescript/lib/typescript.js';
const source=readFileSync(new URL('../frontend/src/timecode.ts',import.meta.url),'utf8');
const output=ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ES2022}}).outputText;
const {parseTime,formatTime,sectionIndex}=await import('data:text/javascript;base64,'+Buffer.from(output).toString('base64'));
test('time fields accept clock time and seconds without floating point clutter',()=>{
  assert.equal(formatTime(36.47075729615661),'00:00:36.471');
  assert.equal(formatTime(59.9999),'00:01:00.000');
  assert.equal(parseTime('01:02:03.456'),3723.456);
  assert.equal(parseTime('36.471'),36.471);
  for(const value of ['', '-1', '1:60', '1:99:03', 'Infinity', '1.2345', 'one'])assert.equal(parseTime(value),null);
});
test('section selection tolerates millisecond display rounding but not another range',()=>{
 const markers=[{seconds:4.92844,end_seconds:20.4182},{seconds:21.263,end_seconds:36.471}];
 assert.equal(sectionIndex(markers,4.928,20.418),0);
 assert.equal(sectionIndex(markers,21.263,36.471),1);
 assert.equal(sectionIndex(markers,21,36),-1);
});
