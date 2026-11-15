import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import ts from '../frontend/node_modules/typescript/lib/typescript.js';
const source=readFileSync(new URL('../frontend/src/listener-status.ts',import.meta.url),'utf8');
const js=ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ES2022}}).outputText;
const {listenerStatus}=await import('data:text/javascript;base64,'+Buffer.from(js).toString('base64'));
const song={arrangement:{sections:[{id:'a'},{id:'b'}]}};
const info=(sections,needs_review=false,available=true)=>({verification:{sections,needs_review,available}});
test('all current sections checked shows checked',()=>assert.equal(listenerStatus(song,info(['a','b'])),'checked'));
test('partial and invalidated checks require review',()=>{
 assert.equal(listenerStatus(song,info(['a'])),'review');
 assert.equal(listenerStatus(song,info([],true,false)),'review');
});
test('no checks or empty structure is not approved',()=>{
 assert.equal(listenerStatus(song,info([])),null);
 assert.equal(listenerStatus({arrangement:{sections:[]}},info([])),null);
 assert.equal(listenerStatus(song,null),null);
});
test('old checked IDs cannot approve a changed section list',()=>assert.equal(listenerStatus(song,info(['a','removed'])),'review'));
