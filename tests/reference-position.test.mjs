import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import ts from '../frontend/node_modules/typescript/lib/typescript.js';
const source=readFileSync(new URL('../frontend/src/useReferencePlayback.ts',import.meta.url),'utf8');
const js=ts.transpileModule(source.slice(source.indexOf('export function referenceSongPosition')),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ES2022}}).outputText;
const {referenceSongPosition,referenceLyricPosition}=await import('data:text/javascript;base64,'+Buffer.from(js).toString('base64'));
const song={id:'song',meter:'4/4',pulse:'dotted',arrangement:{sections:[{id:'a',name:'Verse',bars:8},{id:'b',name:'Chorus',bars:4}]}};
const anchor={section_id:'b',bar:2,beat:3,seconds:25};
const info={position:{song_id:'song',anchor,seconds:25,paused:true},anchors:[anchor,{...anchor,beat:4,seconds:25.6}]};
test('reference cursor drives the normal section/bar display using recording timing',()=>{
  const p=referenceSongPosition(song,info);
  assert.equal(p.section_name,'Chorus');assert.equal(p.section_bar,2);assert.equal(p.song_bar,10);
  assert.equal(p.beat,3);assert.ok(Math.abs(p.bpm-100)<1e-8);
});
test('audio-only gaps and another song never reuse a musical position',()=>{
  assert.equal(referenceSongPosition(song,{...info,position:{...info.position,anchor:null}}),null);
  assert.equal(referenceSongPosition({...song,id:'other'},info),null);
});


test('reference lyric cursor follows recording fractions, offsets, pause and seek',()=>{
  assert.equal(referenceLyricPosition(song,{...info,position:{...info.position,seconds:24.99999}}).beat,3);
  const running={...info,position:{...info.position,seconds:25.3}};
  assert.ok(Math.abs(referenceLyricPosition(song,running).beat_fraction-.5)<1e-8);
  assert.ok(Math.abs(referenceLyricPosition(song,running,150).beat_fraction-.25)<1e-8);
  assert.ok(Math.abs(referenceLyricPosition(song,running,-150).beat_fraction-.75)<1e-8);
  assert.equal(referenceLyricPosition(song,{...running,position:{...running.position,seconds:24}}),null);
  assert.equal(referenceLyricPosition(song,{...running,position:{...running.position,pending:true}}),null);
  const adjusted={...running,anchors:info.anchors.map(a=>({...a,seconds:a.seconds+1})),alignment:{offset_seconds:1,bpm:100},base_bpm:100};
  assert.equal(referenceLyricPosition(song,adjusted),null);
  adjusted.position={...adjusted.position,seconds:26.3};
  assert.ok(Math.abs(referenceLyricPosition(song,adjusted).beat_fraction-.5)<1e-8);
  adjusted.review={unmapped_ranges:[{start:25.2,end:25.4}]};
  assert.equal(referenceLyricPosition(song,adjusted),null);
});

test('reference cursor drives lyric line selection at fractional boundaries',async()=>{
  const code=ts.transpileModule(readFileSync(new URL('../frontend/src/lyric-timeline.ts',import.meta.url),'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ES2022}}).outputText;
  const {lyricAt,lyricTimeline}=await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'));
  const lyrics={...song,bpm:100,arrangement:{sections:song.arrangement.sections.map(s=>({...s,lyrics:s.id==='b'?[{text:'Test phrase',start_bar:10,start_beat:3.5}]:[]}))}};
  const timeline=lyricTimeline(lyrics);
  const at=t=>referenceLyricPosition(lyrics,{...info,position:{...info.position,seconds:t}});
  assert.equal(lyricAt(timeline,at(25.29)),null);
  assert.equal(lyricAt(timeline,at(25.31)),'b:0');
});
