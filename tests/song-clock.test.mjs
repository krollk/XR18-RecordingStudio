import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import ts from '../frontend/node_modules/typescript/lib/typescript.js';
const js=ts.transpileModule(readFileSync(new URL('../frontend/src/song-clock.ts',import.meta.url),'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ES2022}}).outputText;
const {SongClockFeed}=await import('data:text/javascript;base64,'+Buffer.from(js).toString('base64'));
function fixture() {
  let now=1000;
  const feed=new SongClockFeed(()=>now);
  const frame=(changes={},position={})=>({type:'song-clock',run_id:'run',sequence:1,sampled_ms:5015,sample_rate:48000,
    position:{phase:'song',song_bar:1,section_bar:1,beat:1,beats:4,bpm:120,meter:'4/4',audible_frame:1000,bar_frame:0,beat_frames:24000,...position},...changes});
  feed.syncRequest();now=1020;feed.receive({type:'song-clock-sync',client_ms:1000,server_ms:5010});
  return {feed,frame,set(t){now=t;}};
}
test('audio position compensates transit and advances between network packets',()=>{
  const f=fixture();f.feed.receive(f.frame());
  assert.equal(f.feed.read('run').audible_frame,1240);
  f.set(1120);assert.equal(f.feed.read('run').audible_frame,6040);
  assert.equal(f.feed.read('other'),null);
});
test('display never guesses across a section boundary and accepts incoming meter/tempo',()=>{
  const f=fixture();f.feed.receive(f.frame({}, {audible_frame:95000}));f.set(1100);
  let p=f.feed.read('run');assert.equal(p.beat,4);assert.ok(p.audible_frame<96000);
  f.feed.receive(f.frame({sequence:2,sampled_ms:5100},{audible_frame:96000,bar_frame:96000,beat_frames:32000,beats:3,meter:'3/4',bpm:90,song_bar:2}));
  p=f.feed.read('run');assert.equal(p.song_bar,2);assert.equal(p.beat,1);assert.equal(p.meter,'3/4');
});
test('expired and cleared runs cannot keep animating, restart starts fresh',()=>{
  const f=fixture();f.feed.receive(f.frame());f.set(1271);assert.equal(f.feed.read('run'),null);
  f.feed.receive({type:'song-clock',run_id:null});assert.equal(f.feed.read('run'),null);
  f.feed.receive(f.frame({run_id:'next',sequence:3,sampled_ms:5271},{audible_frame:0}));
  assert.equal(f.feed.read('next').audible_frame,0);assert.equal(f.feed.read('run'),null);
  f.feed.reset();assert.equal(f.feed.read('next'),null);
});
test('old samples and clock jitter cannot rewind within a run',()=>{
  const f=fixture();f.feed.receive(f.frame());f.set(1100);const p=f.feed.read('run');
  f.feed.receive(f.frame({sequence:0},{audible_frame:0}));assert.equal(f.feed.read('run').audible_frame,p.audible_frame);
  f.feed.receive(f.frame({sequence:2,sampled_ms:5100},{audible_frame:1100}));
  assert.equal(f.feed.read('run').audible_frame,p.audible_frame);
});
test('invalid frame and unsolicited sync data do not poison the clock',()=>{
  const f=fixture();f.feed.receive({type:'song-clock-sync',client_ms:0,server_ms:99999});f.feed.receive(f.frame());
  assert.equal(f.feed.read('run').audible_frame,1240);
  f.feed.receive(f.frame({sequence:2},{beat_frames:0}));assert.equal(f.feed.read('run'),null);
});

test('delayed lyrics use historical tempo and meter without moving the audible clock',()=>{
  const feed=new SongClockFeed(()=>0);
  const send=(sequence,p)=>feed.receive({type:'song-clock',run_id:'run',sequence,sampled_ms:0,sample_rate:48000,position:p});
  send(1,{phase:'song',song_bar:1,beat:1,beats:4,bpm:120,meter:'4/4',audible_frame:0,bar_frame:0,beat_frames:24000});
  send(2,{phase:'song',song_bar:2,beat:1,beats:3,bpm:60,meter:'3/4',audible_frame:120000,bar_frame:96000,beat_frames:48000});
  const before=feed.read('run');
  let delayed=feed.readDelayed('run',1000);
  assert.equal(delayed.song_bar,1);assert.equal(delayed.bpm,120);assert.equal(delayed.beat,4);assert.equal(delayed.beat_fraction,0);
  delayed=feed.readDelayed('run',250);
  assert.equal(delayed.song_bar,2);assert.equal(delayed.beat_fraction,.25);
  assert.deepEqual(feed.read('run'),before);
  // A live nudge has changed the next bar: looking back retains the old tempo.
  send(3,{phase:'song',song_bar:3,beat:1,beats:3,bpm:61,meter:'3/4',audible_frame:264000,bar_frame:240000,beat_frames:48000*60/61});
  delayed=feed.readDelayed('run',1000);
  assert.equal(delayed.song_bar,2);assert.equal(delayed.bpm,60);assert.equal(delayed.beat_fraction,.5);
});
test('delayed lyrics handle count-in, completion, missing history and restart',()=>{
  const feed=new SongClockFeed(()=>0);
  const send=(sequence,p,run_id='run')=>feed.receive({type:'song-clock',run_id,sequence,sampled_ms:0,sample_rate:48000,position:{beat:1,beats:4,bpm:120,meter:'4/4',beat_frames:24000,...p}});
  send(1,{phase:'count-in',song_bar:0,audible_frame:0,bar_frame:0});
  assert.equal(feed.readDelayed('run',100),null);
  send(2,{phase:'song',song_bar:1,audible_frame:96000,bar_frame:96000});
  assert.equal(feed.readDelayed('run',100).phase,'count-in');
  send(3,{phase:'completed',song_bar:2,audible_frame:192000,bar_frame:192000});
  assert.equal(feed.readDelayed('run',100).phase,'song');
  assert.equal(feed.readDelayed('run',10001),null);
  feed.receive({type:'song-clock',run_id:null});assert.equal(feed.readDelayed('run',100),null);
  send(4,{phase:'song',song_bar:1,audible_frame:0,bar_frame:0},'next');
  assert.equal(feed.readDelayed('next',100),null);
  send(5,{phase:'song',song_bar:5,audible_frame:384000,bar_frame:384000},'next');
  assert.equal(feed.readDelayed('next',100),null);
});
