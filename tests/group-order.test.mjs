import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import ts from '../frontend/node_modules/typescript/lib/typescript.js';
const js=ts.transpileModule(readFileSync(new URL('../frontend/src/group-order.ts',import.meta.url),'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ES2022}}).outputText;
const {moveGroup,groupDropIndex,replaceGroup}=await import('data:text/javascript;base64,'+Buffer.from(js).toString('base64'));
const groups=['vocals','guitars','drums','ungrouped'].map((id,i)=>({id,name:id,icon:'auto',members:[i+1]}));
test('moving either direction retains group identities, members and pinned Ungrouped',()=>{
  const next=moveGroup(groups,'drums',0);
  assert.deepEqual(next.map(g=>g.id),['drums','vocals','guitars','ungrouped']);
  assert.equal(next[0],groups[2]);assert.equal(next[3],groups[3]);
  assert.deepEqual(moveGroup(next,'drums',99),groups);
  assert.equal(moveGroup(groups,'missing',0),groups);
  assert.equal(moveGroup(groups,'ungrouped',0),groups);
  assert.equal(moveGroup(groups,'vocals',-1),groups);
});
test('drop slots use visible strip centres, including a scrolled bank and either edge',()=>{
  for(const [centres,x,index] of [[[100,250,400],10,0],[[100,250,400],180,1],[[100,250,400],450,3],[[-200,-50,100],0,2],[[],100,0]])
    assert.equal(groupDropIndex(centres,x),index);
});
test('editing an existing group preserves chosen position while moving its members',()=>{
  const next=replaceGroup(groups,{...groups[0],name:'Lead vocals',members:[1,2]});
  assert.deepEqual(next.map(g=>g.id),['vocals','drums','ungrouped']);
  assert.equal(next[0].name,'Lead vocals');assert.deepEqual(next[0].members,[1,2]);
  const added=replaceGroup(next,{id:'keys',name:'Keys',icon:'auto',members:[9]});
  assert.equal(added.at(-1).id,'keys');
});
