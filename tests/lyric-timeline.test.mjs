import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import ts from '../frontend/node_modules/typescript/lib/typescript.js';
const js=ts.transpileModule(readFileSync(new URL('../frontend/src/lyric-timeline.ts',import.meta.url),'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ES2022}}).outputText;
const timelineModule='data:text/javascript;base64,'+Buffer.from(js).toString('base64');
const {lyricAt,lyricTimeline,chordAt,chordsForLine,sectionLyricChart}=await import(timelineModule);
const warningJs=ts.transpileModule(readFileSync(new URL('../frontend/src/section-timing-warnings.ts',import.meta.url),'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ES2022}}).outputText;
const moduleUrl=source=>'data:text/javascript;base64,'+Buffer.from(source).toString('base64');
const compile=name=>ts.transpileModule(readFileSync(new URL('../frontend/src/'+name+'.ts',import.meta.url),'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ES2022}}).outputText;
const acceptanceModule=moduleUrl(compile('timing-acceptance').replace('./song-draft',moduleUrl(compile('song-draft'))));
const {sectionTimingWarnings,songBookStatus,unplacedSongRows}=await import(moduleUrl(warningJs.replace('./lyric-timeline',timelineModule).replace('./timing-acceptance',acceptanceModule)));
const section=(id,bars,extra={})=>({id,name:id,bars,bpm:null,meter:null,spoken_label:'',lyrics:[],...extra});
const song=(sections,extra={})=>({id:'song',title:'Song',artist:'',recording:'',bpm:120,meter:'4/4',pulse:'dotted',arrangement:{sections,cues:[]},...extra});
const at=(bar,beat=1,fraction=0,extra={})=>({phase:'song',song_bar:bar,beat,beat_fraction:fraction,beats:4,...extra});

test('the full review selects only entries without a playable start, including accepted lanes',()=>{
  const value=song([section('intro',2),section('verse',2,{
    lyrics:[{text:'Pickup',repair_position:{start:-.5,end:null}},
      {text:'Pickup',start_seconds:5,repair_position:{start:null,end:null}}, {text:' '}],
    chords:[{chord:'D',start_seconds:4.5,timing_review:{status:'unresolved',reasons:['Check chord']}},
      {chord:'D',bar:3,beat:1}, {chord:'D',repair_position:{start:0,end:.5}}],
  })],{first_downbeat_seconds:0,unplaced_lyrics:[{text:'Pickup',line_number:47}]});
  assert.deepEqual(unplacedSongRows(value),[[null,'lyrics',0],['verse','lyrics',1],['verse','chords',1]]);
});

test('assign one source occurrence without retiming it or disturbing an identical placed lyric',async()=>{
  const {assignLyricToSection}=await import(moduleUrl(compile('song-draft')));
  const first={text:'Again',line_number:4,start_seconds:0,start_bar:1,start_beat:1};
  const last={text:'Last',line_number:7,start_bar:1,start_beat:4};
  const pool=[{text:'Again',line_number:5},{text:'Again',line_number:6}];
  const value=song([section('outro',3,{lyrics:[first,last]})],{unplaced_lyrics:pool});
  const draft=assignLyricToSection(value,1,pool[1],'outro');
  assert.deepEqual(draft.arrangement.sections[0].lyrics,[first,pool[1],last]);
  assert.deepEqual(draft.unplaced_lyrics,[pool[0]]);
  assert.equal(lyricTimeline(draft).lines[1].start,null);
  assert.equal(assignLyricToSection(draft,1,pool[1],'outro'),draft);
  assert.equal(assignLyricToSection(draft,0,pool[0],'removed-section'),draft);
  assert.deepEqual(value.arrangement.sections[0].lyrics,[first,last]);
  const done=assignLyricToSection(draft,0,pool[0],'outro');
  assert.equal(done.unplaced_lyrics,undefined);
  assert.equal(sectionTimingWarnings(done).get('outro').unplacedLyrics,2);
  const relocated=assignLyricToSection({...done,arrangement:{...done.arrangement,
    sections:[...done.arrangement.sections,section('bridge',2)]}},1,done.arrangement.sections[0].lyrics[1],'bridge','outro');
  assert.deepEqual(relocated.arrangement.sections[1].lyrics,[pool[0]]);
  assert.deepEqual(relocated.arrangement.sections[0].lyrics,[first,pool[1],last]);
});

test('accepted unplaced lyrics warn in their section and book until the last line is placed',()=>{
  const s=section('verse',2,{lyrics:[{text:'Untimed lyric',repair_position:{start:null,end:null},timing_review:{status:'unresolved',reasons:['Unplaced']}}]});
  const value=song([s,section('instrumental',2,{lyrics:[{text:'  '}]})]);
  assert.equal(sectionTimingWarnings(value).get('verse').lyrics.length,1);
  s.timing_acceptance={lyrics:{basis:'human listening review',job_id:'fixture',snapshot:{
    bars:2,bpm:120,meter:'4/4',pulse:'dotted',origin:null,items:[['Untimed lyric',null,null,null,null,[null,null]]]}}};
  assert.deepEqual([...sectionTimingWarnings(value).keys()],['verse']);
  assert.equal(sectionTimingWarnings(value).get('verse').unplacedLyrics,1);
  assert.equal(songBookStatus(value),'unplaced');
  assert.equal(lyricTimeline(value).lines[0].start,null);
  const catalog = song([{ ...s, timing_acceptance: undefined, _timing_accepted: ['lyrics'],
    chords: [{ chord: 'Am', bar: null, beat: null }] }], { _catalog: true });
  assert.deepEqual([...sectionTimingWarnings(catalog)], [
    ['verse', { lyrics: [{index:0,label:'Untimed lyric',unplaced:true,reason:'No start time or beat is saved. Unplaced'}],
      unplacedLyrics: 1, chords: [{index:0,label:'Am',unplaced:true,reason:'No start time or beat is saved.'}] }],
  ]);
  assert.equal(songBookStatus(catalog),'unplaced');
  s.lyrics = [{text:'One'},{text:'Two',repair_position:{start:null,end:null}}];
  assert.equal(sectionTimingWarnings(value).get('verse').unplacedLyrics,2);
  s.lyrics[0].repair_position={start:0,end:null};
  assert.equal(sectionTimingWarnings(value).get('verse').unplacedLyrics,1);
  assert.equal(songBookStatus(value),'unplaced');
  s.lyrics[1].repair_position.start=0.5;
  assert.equal(songBookStatus(value),'clear');
  assert.equal(sectionTimingWarnings(value).size,0);
});

test('accepting an already placed lyric still clears its timing review prompt',()=>{
  const verse=section('verse',2,{lyrics:[{text:'Placed',start_bar:1,start_beat:1,
    timing_review:{status:'unresolved',reasons:['Check timing']}}]});
  const value=song([verse]);
  assert.equal(songBookStatus(value),'warning');
  verse.timing_acceptance={lyrics:{snapshot:{bars:2,bpm:120,meter:'4/4',pulse:'dotted',
    origin:null,items:[['Placed',null,null,1,1,null]]}}};
  assert.equal(songBookStatus(value),'clear');
  verse.lyrics[0].text='Edited after acceptance';
  assert.equal(songBookStatus(value),'warning');
});

test('lyrics awaiting a section warn on the book without flagging an unrelated section',()=>{
  const value=song([section('intro',4)],{unplaced_lyrics:[{text:'Pending line'}]});
  assert.equal(sectionTimingWarnings(value).size,0);
  assert.equal(songBookStatus(value),'unplaced');
  assert.equal(songBookStatus(song([],{_catalog:true,_has_unassigned_lyrics:true})),'unplaced');
  assert.equal(songBookStatus(song([],{unplaced_lyrics:[{text:null},{text:'  '}] })), 'neutral');
});

test('indexed research evidence flags its original item and cannot follow a reordered chart',()=>{
  const original = [
    section('intro', 2, { start_bar: 1, lyrics: [{ text: 'Original line', start_bar: 1, start_beat: 1 }] }),
    section('verse', 2, { start_bar: 3, chords: [{ chord: 'Am', bar: 1, beat: 1, timing_basis: 'estimated' }] }),
  ];
  const value = song(original, {
    source_map: { sections: original.map(s => ({ ...s, bar_count: s.bars, chords: s.chords ?? [] })) },
    audio_quality: { lyric_measurements: [{ index: 0, status: 'needs_review' }],
      chord_measurements: [{ index: 0, status: 'estimated' }] },
  });
  assert.deepEqual([...sectionTimingWarnings(value)], [
    ['intro', { lyrics: [{index:0,label:'Original line',unplaced:false,reason:'The research measurement flagged this timing for review.'}], unplacedLyrics: 0, chords: [] }],
  ]);
  const reordered = { ...value, arrangement: { sections: [...original].reverse(), cues: [] } };
  assert.equal(sectionTimingWarnings(reordered).size, 0);
});

test('accepted repairs override obsolete source coordinates, including unresolved entries',()=>{
  const t=lyricTimeline(song([section('intro',2),section('verse',2,{start_bar:69,start_seconds:123,end_seconds:145,
    lyrics:[{text:'Moved',start_bar:81,start_beat:1,start_seconds:145,repair_position:{start:-.25,end:.5}},
      {text:'Outside',start_bar:69,start_beat:1,repair_position:{start:null,end:null}}],
    chords:[{chord:'A',bar:22,beat:1,repair_position:{start:1,end:null}}]})]));
  assert.equal(lyricAt(t,at(2,4)),'verse:0');
  assert.equal(lyricAt(t,at(3,3)),null);
  assert.equal(t.lines[1].start,null);
  assert.equal(chordAt(t,at(4)),'verse:chord:0');
});
test('fractional beat onsets and exclusive endings follow the audio position',()=>{
  const value=song([section('verse',4,{lyrics:[{text:'One',start_bar:1,start_beat:2.5,start_seconds:1.75,end_seconds:2.25} ]})],{first_downbeat_seconds:1});
  const t=lyricTimeline(value);
  assert.equal(lyricAt(t,at(1,2,.49)),null);
  assert.equal(lyricAt(t,at(1,2,.5)),'verse:0');
  assert.equal(lyricAt(t,at(1,3,.49)),'verse:0');
  assert.equal(lyricAt(t,at(1,3,.5)),null);
});
test('count-in and completion never invent a singing line; tempo offsets do not shift musical cues',()=>{
  const t=lyricTimeline(song([section('verse',4,{lyrics:[{text:'Line',start_bar:1,start_beat:1}]})]));
  assert.equal(lyricAt(t,at(1,1,0,{phase:'count-in'})),null);
  assert.equal(lyricAt(t,at(1,1,0,{phase:'completed'})),null);
  assert.equal(lyricAt(t,at(1,1,.1,{bpm:120,offset:0})),'verse:0');
  assert.equal(lyricAt(t,at(1,1,.1,{bpm:121,offset:1})),'verse:0');
});
test('pickup remains with its verse but highlights before its first downbeat',()=>{
  const t=lyricTimeline(song([section('intro',2),section('verse',2,{start_bar:3,lyrics:[{text:'Pickup',start_bar:2,start_beat:4.5}]})]));
  assert.equal(lyricAt(t,at(2,4,.49)),null);
  assert.equal(lyricAt(t,at(2,4,.5)),'verse:0');
  assert.equal(lyricAt(t,at(3,1)),'verse:0');
});
test('reordered sections carry source-relative onsets and endings with them',()=>{
  const verse=section('verse',2,{start_bar:3,bar_count:2,start_seconds:5,end_seconds:9,
    lyrics:[{text:'Line',start_bar:3,start_beat:2,start_seconds:5.5,end_seconds:6.5}]});
  const intro=section('intro',2,{start_bar:1,bar_count:2,start_seconds:1,end_seconds:5});
  const t=lyricTimeline(song([verse,intro]));
  assert.equal(t.lines[0].start,.25);assert.equal(t.lines[0].end,.75);
  assert.equal(lyricAt(t,at(1,2)),'verse:0');assert.equal(lyricAt(t,at(3,2)),null);
});
test('timestamp-only maps integrate saved tempo and meter changes and first downbeat',()=>{
  const t=lyricTimeline(song([section('intro',1),section('verse',2,{bpm:60,meter:'3/4',lyrics:[{text:'Line',start_seconds:4,end_seconds:5}]})],{first_downbeat_seconds:1}));
  assert.equal(lyricAt(t,at(2,1,.99,{beats:3})),null);
  assert.equal(lyricAt(t,at(2,2,0,{beats:3})),'verse:0');
  assert.equal(lyricAt(t,at(2,3,0,{beats:3})),null);
});
test('repeated text has distinct identities and overlaps choose the incoming line',()=>{
  const t=lyricTimeline(song([section('verse',2,{lyrics:[{text:'Repeat',start_bar:1,start_beat:1},{text:'Repeat',start_bar:1,start_beat:3}]} )]));
  assert.equal(lyricAt(t,at(1,2)),'verse:0');assert.equal(lyricAt(t,at(1,3)),'verse:1');
});
test('identical lines in reordered sections use the word intervals of their own occurrence', () => {
  const value = song([section('last', 2, {start_bar:3}), section('first', 2, {start_bar:1})]);
  for (const [i, part] of value.arrangement.sections.entries()) {
    const onset = i === 0 ? .25 : .75;
    const seconds = i === 0 ? 4 : 0;
    part.lyrics = [{text:'“ stay—stay!”', repair_position:{start:0, end:1},
      word_timings: [
        {text:'stay', start:0, end:onset, start_seconds:seconds, end_seconds:seconds + 2*onset},
        {text:'stay', start:onset, end:1, start_seconds:seconds + 2*onset, end_seconds:seconds + 2},
      ]}];
    part.chords = [{chord:'Em', bar:1, beat:3}];
  }
  const timeline = lyricTimeline(value);
  const layout = id => sectionLyricChart(timeline, id).rows[0].words;
  assert.deepEqual(layout('last').map(w => w.chords.map(c => c.id)), [[], ['last:chord:0']]);
  assert.deepEqual(layout('first').map(w => w.chords.map(c => c.id)), [['first:chord:0'], []]);
  assert.equal(layout('first').map(w => w.space + w.text).join(''), '“ stay—stay!”');
});
test('missing timing, invalid structure and blank text stay unsynchronized',()=>{
  let t=lyricTimeline(song([section('verse',2,{lyrics:[{text:'No timing'},{text:'Unknown downbeat',start_seconds:2},{text:null,start_bar:1,start_beat:1}]} )]));
  assert.equal(t.lines.length,3);assert.equal(t.timed.length,0);assert.equal(lyricAt(t,at(1)),null);
  t=lyricTimeline(song([section('bad',null)]));assert.equal(t.timed.length,0);
});

test('a measured hold keeps its chord when the next estimated line begins early', () => {
  const timeline = lyricTimeline(song([section('verse', 2, {
    lyrics: [
      {text:'Stay', repair_position:{start:0,end:1}, word_timings:[
        {text:'Stay', start_seconds:0, end_seconds:2, start:0, end:1},
      ]},
      {text:'Continue', repair_position:{start:.875,end:2}},
    ],
    chords:[{chord:'C',bar:1,beat:4.5}],
  })]));
  const chart = sectionLyricChart(timeline, 'verse');
  assert.equal(lyricAt(timeline, at(1,4,.5)), 'verse:1');
  assert.deepEqual(chart.rows[0].words[0].chords.map(c => c.chord.chord), ['C']);
  assert.equal(chart.rows[1].changes.length, 0);
});

test('an unknown outro never hides lyrics in the known verse or the outro',()=>{
  const t=lyricTimeline(song([section('verse',2,{lyrics:[{text:'Known',start_bar:1,start_beat:1}]}),section('outro',null,{lyrics:[{text:'Still visible',start_seconds:20}]})]));
  assert.equal(t.lines.length,2);assert.equal(t.lines[1].line.text,'Still visible');
  assert.equal(t.lines[1].start,null);assert.equal(t.sections.length,1);
});

test('section-relative chords follow reorder, half-bar changes and exclusive endings',()=>{
  const chord=(symbol,bar,beat)=>({chord:symbol,bar,beat,start_seconds:null,timing_basis:'estimated',source_url:null});
  const verse=section('verse',2,{start_bar:9,chords:[chord('E',1,1),chord('A',1,3),chord('B7',2,1)],lyrics:[{text:'Line',start_bar:9,start_beat:1}]});
  const t=lyricTimeline(song([verse,section('intro',2)]));
  assert.equal(chordAt(t,at(1,2,.9)),'verse:chord:0');
  assert.equal(chordAt(t,at(1,3)),'verse:chord:1');
  assert.equal(chordAt(t,at(2)),'verse:chord:2');
  assert.equal(chordAt(t,at(3)),null);
  assert.equal(chordAt(t,at(1,1,0,{phase:'count-in'})),null);
  assert.deepEqual(chordsForLine(t,t.lines[0]).map(c=>c.chord.chord),['E','A','B7']);
});

test('unknown chord times stay visible but never highlight or get distributed over words',()=>{
  const t=lyricTimeline(song([section('verse',1,{chords:[{chord:'Em',bar:null,beat:null,start_seconds:null,timing_basis:'estimated',source_url:null}],lyrics:[{text:'Line',start_bar:1,start_beat:1}]})]));
  assert.equal(t.chords.length,1);assert.equal(t.timedChords.length,0);
  assert.deepEqual(chordsForLine(t,t.lines[0]),[]);
});

test('Browse shows a sustained chord above a line without words in a mixed chart', () => {
  const t = lyricTimeline(song([section('s', 2, {lyrics: [
    {text:'Stay',repair_position:{start:0,end:.5},word_timings:[{text:'Stay',start:0,end:.5}]},
    {text:'Another line',repair_position:{start:1,end:2}}],
    chords:[{chord:'D',bar:1,beat:1}]})]));
  const browse = sectionLyricChart(t, 's', true);
  assert.deepEqual(browse.rows[1].changes.map(c => c.entry.chord.chord), ['D']);
  assert.deepEqual(sectionLyricChart(t, 's').rows[1].changes, []);
});

test('a pre-lyric chord appears once when the first line has only line timing', () => {
  const t = lyricTimeline(song([section('verse', 6, {
    lyrics: [
      {text:'Opening line', repair_position:{start:2.625,end:4.375}},
      {text:'Return', repair_position:{start:4.375,end:6},
        word_timings:[{text:'Return',start:4.375,end:6}]},
    ],
    chords: [
      {chord:'D5',repair_position:{start:0,end:4}},
      {chord:'A5',repair_position:{start:4,end:4.5}},
      {chord:'D5',repair_position:{start:4.5,end:5}},
      {chord:'D5',repair_position:{start:5,end:6}},
    ],
  })]));
  for (const repeatHeld of [false, true]) {
    const [opening, later] = sectionLyricChart(t, 'verse', repeatHeld).rows;
    assert.deepEqual(opening.before.map(c => c.id), ['verse:chord:0']);
    assert.deepEqual(opening.changes.map(c => c.entry.id), ['verse:chord:1']);
    assert.deepEqual(later.words[0].chords.map(c => c.id), ['verse:chord:2', 'verse:chord:3']);
  }
});

test('partial chart coverage stops the last chord at its stated duration',()=>{
  const t=lyricTimeline(song([section('outro',12,{chords:[{chord:'E7',bar:4,beat:1,start_seconds:null,timing_basis:'transcription',source_url:null,duration_beats:4}],lyrics:[{text:'Late phrase',start_bar:7,start_beat:1}]})]));
  assert.equal(chordAt(t,at(4,4,.99)),'outro:chord:0');
  assert.equal(chordAt(t,at(5)),null);
  assert.deepEqual(chordsForLine(t,t.lines[0]),[]);
});
test('shortening a section does not silently move a late lyric into another section',()=>{
  const t=lyricTimeline(song([section('verse',1,{start_bar:1,lyrics:[{text:'Too late',start_bar:2,start_beat:1}]}),section('outro',2)]));
  assert.equal(t.lines[0].start,null);assert.equal(lyricAt(t,at(2)),null);
});
test('dotted compound meters retain their existing click pulse',()=>{
  const t=lyricTimeline(song([section('verse',1,{meter:'6/8',lyrics:[{text:'Line',start_bar:1,start_beat:2}]} )]));
  assert.equal(lyricAt(t,at(1,1,.99,{beats:2})),null);
  assert.equal(lyricAt(t,at(1,2,0,{beats:2})),'verse:0');
});
test('known endings may sustain across a section boundary',()=>{
  const t=lyricTimeline(song([section('verse',1,{lyrics:[{text:'Sustain',start_bar:1,start_beat:4,start_seconds:1.5,end_seconds:2.5}]}),section('instrumental',2)],{first_downbeat_seconds:0}));
  assert.equal(lyricAt(t,at(2,1)),'verse:0');assert.equal(lyricAt(t,at(2,2)),null);
});
test('building a playback index never changes saved lyric data',()=>{
  const value=song([section('verse',2,{lyrics:[{text:'Line',start_bar:1,start_beat:1}]} )]);
  const before=JSON.stringify(value);lyricTimeline(value);assert.equal(JSON.stringify(value),before);
});

test('bypass changes the playback tempo but preserves source lyric and chord coordinates',()=>{
  const value=song([section('intro',1),section('verse',2,{bpm:60,meter:'3/4',
    lyrics:[{text:'Line',start_seconds:4,end_seconds:5}],
    chords:[{chord:'A',bar:1,beat:2}]})],{first_downbeat_seconds:1});
  const original=JSON.stringify(value), normal=lyricTimeline(value), bypass=lyricTimeline(value,true);
  assert.deepEqual(bypass.sections.map(s=>s.bpm),[120,120]);
  assert.deepEqual(bypass.lines,normal.lines);
  assert.deepEqual(bypass.chords,normal.chords);
  assert.equal(JSON.stringify(value),original);
});
