import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import ts from '../frontend/node_modules/typescript/lib/typescript.js';
const js=ts.transpileModule(readFileSync(new URL('../frontend/src/input-gain-queue.ts',import.meta.url),'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ES2022}}).outputText;
const {InputGainQueue}=await import('data:text/javascript;base64,'+Buffer.from(js).toString('base64'));
const row=(channel=1,physical_input=channel)=>({channel,identity:'console',epoch:1,name:`Input ${channel}`,physical_input,analog_input:physical_input,usb_return:channel,usb:false,gain_db:24,usb_trim_db:0,phantom:false});
const pause=ms=>new Promise(r=>setTimeout(r,ms));
const watch=p=>p.then(()=>null,e=>e.message);
function fixture(rows=[row()]) {
  const calls=[],states=[],errors=[],waiting=[];
  let inFlight=0,maxInFlight=0,idles=0;
  const q=new InputGainQueue((before,field,target)=>{
    calls.push({before:{...before},field,target});inFlight++;maxInFlight=Math.max(maxInFlight,inFlight);
    return new Promise((resolve,reject)=>waiting.push({
      ack:(changes={})=>{inFlight--;resolve({...before,[field]:target,...changes});},
      fail:()=>{inFlight--;reject(Error('Readback uncertain'));},
    }));
  },s=>states.push(s),e=>errors.push(e.message),()=>idles++);
  q.replace(rows);
  return {q,calls,states,errors,waiting,get maxInFlight(){return maxInFlight;},get idles(){return idles;},
    async start(){await pause(55);},async ack(changes){waiting.shift().ack(changes);await pause(0);},async fail(){waiting.shift().fail();await pause(0);}};
}
test('rapid fine and coarse presses accumulate immediately and coalesce without duplicate writes',async()=>{
  const f=fixture(),before=row(),tickets=[];
  for(let i=0;i<10;i++)tickets.push(watch(f.q.adjust(before,'gain_db',.5)));
  assert.equal(f.q.snapshot.values[1].gain_db,29);
  await f.start();assert.deepEqual(f.calls.map(c=>c.target),[29]);
  for(let i=0;i<20;i++)tickets.push(watch(f.q.adjust(before,'gain_db',1)));
  assert.equal(f.q.snapshot.values[1].gain_db,49);
  await f.ack();
  assert.equal(f.q.snapshot.values[1].gain_db,49,'old acknowledgement must not rewind readout');
  assert.deepEqual(f.calls.map(c=>c.target),[29,49]);
  assert.equal(f.calls[1].before.gain_db,29,'next guarded request uses confirmed snapshot');
  await f.ack();assert.deepEqual(await Promise.all(tickets),Array(30).fill(null));
  assert.equal(f.maxInFlight,1);assert.equal(f.q.busy,false);assert.equal(f.q.snapshot.pending.size,0);
});
test('mixed signs clamp each press and reverse correctly at both limits',async()=>{
  const f=fixture([{...row(),gain_db:59.5,usb_trim_db:-17.9}]),tickets=[];
  for(const n of [1,1,-.5])tickets.push(watch(f.q.adjust(row(),'gain_db',n)));
  assert.equal(f.q.snapshot.values[1].gain_db,59.5);
  for(const n of [-1,-1,.1])tickets.push(watch(f.q.adjust(row(),'usb_trim_db',n)));
  assert.equal(f.q.snapshot.values[1].usb_trim_db,-17.9);
  await f.start();await Promise.all(tickets);
  assert.equal(f.calls.length,0,'a burst returning to confirmed values needs no wire write');
});
test('interleaved mic, USB and shared preamp aliases preserve ordered intent and guards',async()=>{
  const a=row(),b=row(2,1),f=fixture([a,b]),tickets=[];
  tickets.push(watch(f.q.adjust(a,'gain_db',1)));await f.start();
  tickets.push(watch(f.q.adjust(b,'gain_db',.5)));
  tickets.push(watch(f.q.adjust(a,'usb_trim_db',.1)));
  tickets.push(watch(f.q.adjust(a,'gain_db',-1)));
  tickets.push(watch(f.q.adjust(b,'usb_trim_db',1)));
  assert.equal(f.q.snapshot.values[1].gain_db,24.5);
  assert.equal(f.q.snapshot.values[2].gain_db,24.5);
  assert.equal(f.q.snapshot.pending.size,2);
  for(let i=0;i<5;i++)await f.ack();
  assert.deepEqual(f.calls.map(c=>[c.before.channel,c.field,c.target]),[
    [1,'gain_db',25],[2,'gain_db',25.5],[1,'usb_trim_db',.1],[1,'gain_db',24.5],[2,'usb_trim_db',1],
  ]);
  assert.equal(f.calls[1].before.gain_db,25);
  assert.equal(f.calls[3].before.usb_trim_db,.1);
  assert.equal(f.calls[4].before.gain_db,24.5);
  assert.equal(f.q.snapshot.values[1].usb_trim_db,.1);assert.equal(f.q.snapshot.values[2].usb_trim_db,1);
  assert.equal(f.maxInFlight,1);assert.deepEqual(await Promise.all(tickets),Array(5).fill(null));
});
test('unchanged polls and older acknowledgements do not replace visible rows',async()=>{
  const f=fixture(),initial=f.q.snapshot,first=initial.values[1],count=f.states.length;
  f.q.replace([{...row()}]);assert.equal(f.q.snapshot,initial);assert.equal(f.states.length,count);
  assert.equal(f.q.snapshot.values[1],first);
  const p=watch(f.q.adjust(row(),'gain_db',1));await f.start();
  const optimistic=f.q.snapshot.values[1];
  f.q.replace([row()]);assert.equal(f.q.snapshot.values[1],optimistic,'poll ignored while busy');
  await f.ack();await p;assert.equal(f.q.snapshot.values[1],optimistic);
});
test('uncertain write cancels remaining clicks, freezes controls and never retries a setter',async()=>{
  const f=fixture(),tickets=[watch(f.q.adjust(row(),'gain_db',1))];await f.start();
  tickets.push(watch(f.q.adjust(row(),'gain_db',1)),watch(f.q.adjust(row(),'usb_trim_db',1)));
  await f.fail();await Promise.all(tickets);
  assert.equal(f.calls.length,1);assert.equal(f.q.snapshot.ready,false);
  assert.equal(f.q.snapshot.values[1].gain_db,26,'retain layout pending fresh read');
  assert.throws(()=>f.q.adjust(row(),'gain_db',1),/connection changed/);
  f.q.replace([{...row(),gain_db:25}]);
  assert.equal(f.q.snapshot.values[1].gain_db,25);assert.equal(f.q.snapshot.ready,true);
  await pause(60);assert.equal(f.calls.length,1);assert.equal(f.errors.length,1);
});
test('disconnect/reset discards queued edits and ignores a late acknowledgement',async()=>{
  const f=fixture(),tickets=[watch(f.q.adjust(row(),'gain_db',1))];await f.start();
  tickets.push(watch(f.q.adjust(row(),'gain_db',1)));f.q.reset();
  f.q.replace([row()]);assert.equal(f.q.snapshot.ready,false,'do not reconcile while old request is in flight');
  await f.ack();await Promise.all(tickets);assert.equal(f.calls.length,1);
  f.q.replace([{...row(),epoch:2,gain_db:25}]);
  assert.equal(f.q.snapshot.values[1].gain_db,25);
  assert.throws(()=>f.q.adjust(row(),'gain_db',1),/connection changed/);
  await pause(60);assert.equal(f.calls.length,1);assert.equal(f.errors.length,0);
});
test('48 V remains confirmed-only, updates aliases, and cannot queue behind gain edits',async()=>{
  const f=fixture([row(),row(2,1)]),p=watch(f.q.write(row(),'phantom',true));
  assert.equal(f.q.snapshot.values[1].phantom,false);
  await f.start();await f.ack();assert.equal(await p,null);
  assert.equal(f.q.snapshot.values[2].phantom,true);
  const before=f.q.snapshot.values[1],g=watch(f.q.adjust(before,'gain_db',1));
  assert.match(await watch(f.q.write(before,'phantom',false)),/Read the input again/);
  await f.start();await f.ack();await g;assert.equal(f.calls.length,2);
});
test('changed source or nonmatching readback stops the burst without replay',async()=>{
  for(const changed of [{physical_input:3},{epoch:2},{gain_db:24.5}]) {
    const f=fixture(),p=watch(f.q.adjust(row(),'gain_db',1));await f.start();
    const p2=watch(f.q.adjust(row(),'gain_db',1));await f.ack(changed);
    assert.equal(f.q.snapshot.ready,false);assert.equal(f.calls.length,1);
    await Promise.all([p,p2]);assert.equal(f.errors.length,1);
  }
});
