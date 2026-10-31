const {test} = require('node:test');
const assert = require('node:assert/strict');
const prefs = require('../studio/static/preferences.js');
function storage() { const values = new Map(); return {getItem:k=>values.get(k),setItem:(k,v)=>values.set(k,v)}; }
test('refresh restores selected destination, inputs, names and playback mode',()=>{
  const store = storage();
  const value = {selection:{session:'Friday',take:'Best take',pending:false},inputs:[1,2,10,18],names:{1:'Pav Vocals'},playbackMode:'stereo'};
  assert.equal(prefs.write(store,value),true);
  assert.deepEqual(prefs.read(store),value);
});
test('new sessions and intentionally empty channel selections survive refresh',()=>{
  const store = storage(); prefs.write(store,{selection:{session:'Not started',take:'',pending:true},inputs:[]});
  assert.equal(prefs.read(store).selection.pending,true); assert.deepEqual(prefs.read(store).inputs,[]);
});
test('invalid saved JSON and channel IDs fall back safely',()=>{
  assert.equal(prefs.read({getItem:()=>'{bad'}).inputs.length,18);
  assert.equal(prefs.normalize({version:1,inputs:[0,19,'1']}).inputs.length,18);
  assert.equal(prefs.normalize({version:1,selection:{session:[],take:'x'}}).selection,null);
});
test('unavailable browser storage does not break the application',()=>{
  const unavailable = {getItem(){throw Error('blocked')},setItem(){throw Error('full')}};
  assert.equal(prefs.read(unavailable).inputs.length,18); assert.equal(prefs.write(unavailable,{}),false);
});
test('stored channels are unique and ignore unknown preference versions',()=>{
  assert.deepEqual(prefs.normalize({version:1,inputs:[2,2,18]}).inputs,[2,18]);
  assert.equal(prefs.normalize({version:99,inputs:[]}).inputs.length,18);
});
