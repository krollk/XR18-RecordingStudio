import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import ts from '../frontend/node_modules/typescript/lib/typescript.js';

// Execute the actual preference loader without mounting the React application.
const source=readFileSync(new URL('../frontend/src/Songs.tsx',import.meta.url),'utf8');
const ast=ts.createSourceFile('Songs.tsx',source,ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);
const declarations=ast.statements.filter(s =>
  (ts.isFunctionDeclaration(s) && s.name?.text==='readOptions') ||
  (ts.isVariableStatement(s) && s.declarationList.declarations.some(d=>d.name.getText(ast)==='defaults')));
const js=ts.transpileModule(declarations.map(s=>s.getText(ast)).join('\n'),{compilerOptions:{target:ts.ScriptTarget.ES2022}}).outputText;
const stemSource = readFileSync(new URL('../frontend/src/stem-mix.ts', import.meta.url), 'utf8');
const stemModule = { exports: {} };
vm.runInNewContext(ts.transpileModule(stemSource, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText, stemModule);
function read(saved) {
  const context={restoreStemMix:stemModule.exports.restoreStemMix,localStorage:{getItem:()=>saved}};
  return JSON.parse(JSON.stringify(vm.runInNewContext(js+';readOptions()',context)));
}
for (const style of ['combined','two-bar','one-bar']) {
  test(`saved ${style} migrates without losing unrelated options`,()=>{
    const value=read(JSON.stringify({announcement_style:style,count_in:'2',route:'left',voice:false,click_volume:.3,record_tail_seconds:9}));
    assert.equal(value.announcement_style,'one-bar');
    assert.equal(value.count_in,'2'); assert.equal(value.route,'left');
    assert.equal(value.voice,false); assert.equal(value.click_volume,.3);
    assert.equal(value.record_tail_seconds,9);
  });
}
test('missing and malformed preferences use one-bar defaults',()=>{
  for (const value of [null,'{broken']) {
    assert.equal(read(value).announcement_style,'one-bar');
    assert.equal(read(value).count_in,'4');
  }
});

test('bypass defaults off and persists across preference reload',()=>{
  assert.equal(read(null).bypass_section_bpm,false);
  assert.equal(read(JSON.stringify({bypass_section_bpm:true})).bypass_section_bpm,true);
});

test('reference preferences cannot restore bypass and malformed values stay off',()=>{
  assert.equal(read(JSON.stringify({bypass_section_bpm:true,reference:true})).bypass_section_bpm,false);
  assert.equal(read(JSON.stringify({bypass_section_bpm:'true'})).bypass_section_bpm,false);
});
