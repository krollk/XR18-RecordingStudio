import assert from 'node:assert/strict';
import { writeFileSync, unlinkSync, mkdirSync } from 'node:fs';
import { createServer } from '../frontend/node_modules/vite/dist/node/index.js';
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fixture = new URL('../frontend/stems.fixture.tsx', import.meta.url);
const html = new URL('../frontend/stems.fixture.html', import.meta.url);
writeFileSync(fixture, `import React from 'react';import{createRoot}from'react-dom/client';import{Practice}from'./src/Practice';import './src/tokens.css';import './src/style.css';import './src/ux.css';import './src/songs.css';
window.framesSeen=[];window.guideMessages=[];window.mixMessages=[];window.chunkCommands=[];window.scheduled=[];
const Native=window.AudioWorkletNode;
window.AudioWorkletNode=class extends Native{constructor(...args){
  super(...args);this.port.addEventListener('message',e=>{window.framesSeen.push(e.data);if(window.framesSeen.length>1000)window.framesSeen.shift()});
  this.port.start();
  const post=this.port.postMessage.bind(this.port);
  this.port.postMessage=(data,...rest)=>{if(data.command.startsWith('guide'))window.guideMessages.push(data);if(data.command==='mix')window.mixMessages.push(data);if(['play','chunk'].includes(data.command))window.chunkCommands.push({command:data.command,start:data.start});post(data,...rest)};
}};
const startAudio=AudioBufferSourceNode.prototype.start;
AudioBufferSourceNode.prototype.start=function(when,...rest){
  window.scheduled.push({when,duration:this.buffer?.duration});return startAudio.call(this,when,...rest);
};
const rate=48000,frames=rate*16,files={},chunks=[];for(let start=0;start<frames;start+=rate*8){const pcm=new Int16Array(rate*8*12);for(let i=0;i<rate*8;i++){let master=0;for(let s=1;s<6;s++){const n=Math.round(Math.sin((start+i)*Math.PI*2*(110+s*55)/rate)*1500);master+=n;pcm[i*12+s*2]=pcm[i*12+s*2+1]=n;}pcm[i*12]=pcm[i*12+1]=master;}const asset='chunk'+start;files[asset]=new Blob([pcm.buffer]);chunks.push({asset,start_frame:start,frames:rate*8});}
function wave(count, hz) {
  const bytes=new ArrayBuffer(44+count*2), data=new DataView(bytes);
  for (const [index, title] of [[0,'RIFF'],[8,'WAVE'],[12,'fmt '],[36,'data']])
    [...title].forEach((char,offset)=>data.setUint8(index+offset,char.charCodeAt(0)));
  for (const [index,value] of [[4,36+count*2],[16,16],[24,rate],[28,rate*2],[40,count*2]]) data.setUint32(index,value,true);
  for (const [index,value] of [[20,1],[22,1],[32,2],[34,16]]) data.setUint16(index,value,true);
  for (let i=0;i<count;i++) data.setInt16(44+i*2,3000*Math.sin(i*2*Math.PI*hz/rate),true);
  return new Blob([bytes],{type:'audio/wav'});
}
files.cue=wave(rate/5,440);files.intro=wave(rate/8,550);
const legacy=location.search.includes('master');
if(legacy) files.master=wave(frames,120);
const section={id:'verse',name:'Verse',bars:4,bpm:120,meter:'4/4',lyrics:[{text:'Approved lyric remains timed',repair_position:{start:.1,end:7}}],chords:[{chord:'D',bar:1,beat:1,timing_basis:'transcription'}]};
const song={id:'stem-fixture',title:'Synced stems',artist:'Fixture',recording:'',bpm:120,meter:'4/4',pulse:'written',arrangement:{sections:[section,{...section,id:'chorus',name:'Chorus',lyrics:[{text:'Second section',repair_position:{start:0,end:1}}],chords:[{chord:'G',bar:1,beat:1,timing_basis:'transcription'}]}],cues:[{id:'cue',section_id:'verse',bar:1,text:'Custom cue'}]}};
const anchors=Array.from({length:32},(_,i)=>({seconds:i*.5,section_id:i<16?'verse':'chorus',bar:Math.floor(i%16/4)+1,beat:i%4+1}));
const review={unmapped_ranges:[{start:2.3,end:2.6,reason:'Fixture gap'}]};
const pack={key:legacy?'master-test':'stem-test',manifest:{version:legacy?1:2,revision:'test',song,assets:{},voice:{Chorus:'cue','Custom cue':'intro'},warnings:[],reference:{asset:'master',anchors,review,pcm:legacy?undefined:{sample_rate:rate,frames,channels:12,gain:1,generation:'fixture',chunks}}},files};
createRoot(document.getElementById('root')).render(<Practice pack={pack} onExit={()=>{}}/>);`);
writeFileSync(html, '<html><div id="root"></div><script type="module" src="/stems.fixture.tsx"></script></html>');
let server, browser;
try {
  server = await createServer({ configFile: false, base: '/', root: new URL('../frontend', import.meta.url).pathname.replace(/^\/([A-Z]:)/, '$1'),
    cacheDir: '../artifacts/xrsm-42/vite-cache', optimizeDeps: { include: ['react','react-dom/client','react-dom','react/jsx-runtime'] },
    server: { host: '127.0.0.1', port: 5206 } });
  await server.listen();
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH, args: ['--autoplay-policy=no-user-gesture-required'] });
  const page = await browser.newPage({ viewport: { width: 800, height: 1100 } });
  const errors = []; page.on('pageerror', e => errors.push(String(e)));
  const button = name => page.getByRole('button', { name, exact: true });
  const mix = page.getByRole('dialog', { name: 'Mix', exact: true });
  const more = page.getByRole('dialog', { name: 'More', exact: true });
  const stems = page.getByRole('group', { name: 'Reference stems', exact: true });
  const gains = () => page.evaluate(() => window.mixMessages.at(-1)?.gains);
  const position = () => page.evaluate(() => window.framesSeen.at(-1));
  const toolbarDrift = () => page.locator('.playback-footer').evaluate(panel => {
    const stage = panel.closest('.showtime-stage');
    return Math.abs(stage.getBoundingClientRect().bottom - parseFloat(getComputedStyle(stage).paddingBottom) - panel.getBoundingClientRect().bottom);
  });
  await page.goto('http://127.0.0.1:5206/stems.fixture.html');
  assert.ok(await button('Previous section').isDisabled());
  await button('Play').click();
  await page.waitForFunction(() => window.framesSeen.some(x => x.frame > 5000));
  await page.waitForFunction(() => window.chunkCommands.length >= 3);
  assert.deepEqual(await page.evaluate(() => window.chunkCommands.slice(0, 3)), [
    {command: 'chunk', start: 0}, {command: 'play', start: undefined}, {command: 'chunk', start: 384000},
  ]);
  assert.equal(await stems.getByRole('button', { pressed: true }).count(), 5);
  assert.equal(await stems.locator('button svg').count(), 5);
  assert.deepEqual(await gains(), [1, 0, 0, 0, 0, 0]);
  const guide = await page.evaluate(() => window.guideMessages.find(message => message.command === 'guide').events);
  assert.equal(guide[0].frame, 0);
  assert.equal(guide[0].voice, 'intro');
  assert.equal(guide.find(event => event.voice === 'cue')?.frame, 288000);
  assert.ok(!guide.some(event => event.frame === 120000));
  const before = await position();
  for (const name of ['Vocals', 'Guitars', 'Bass', 'Drums']) await button(name).click();
  assert.ok(await button('Other').isDisabled());
  assert.equal(await button('Guitars').getAttribute('aria-pressed'), 'false');
  assert.deepEqual(await gains(), [0, 0, 0, 0, 0, 1]);
  await button('Mix').focus();
  await page.keyboard.press('Enter');
  assert.equal(await mix.getByRole('combobox').count(), 0);
  assert.ok(await mix.getByLabel('guitar stem volume').isDisabled());
  await mix.getByLabel('other stem volume').fill('0.4');
  assert.deepEqual(await gains(), [0, 0, 0, 0, 0, .4]);
  await mix.getByLabel('click level', { exact: true }).fill('0');
  assert.equal(await page.evaluate(() => window.guideMessages.at(-1).click), 0);
  await mix.getByLabel('announcements level', { exact: true }).fill('0.33');
  assert.equal(await page.evaluate(() => window.guideMessages.at(-1).voice), .33);
  await page.waitForFunction(frame => window.framesSeen.at(-1).frame > frame + 3000, before.frame);
  for (const [width, height] of [[800, 1100], [1100, 800], [390, 844], [844, 390], [320, 640]]) {
    await page.setViewportSize({ width, height });
    assert.ok(await mix.isVisible());
    assert.equal((await position()).epoch, before.epoch);
    await page.keyboard.press('Escape');
    await mix.waitFor({ state: 'hidden' });
    await page.waitForFunction(() => document.activeElement?.getAttribute('aria-label') === 'Mix');
    assert.ok(await button('Pause').isVisible());
    const layout = await page.evaluate(() => {
      const chart = document.querySelector('.showtime-reading');
      const lyric = chart?.querySelector('.playback-line');
      const panel = document.querySelector('.stage-controls');
      const box = panel.getBoundingClientRect(), reading = chart.getBoundingClientRect();
      const stemBox = panel.querySelector('.stem-buttons').getBoundingClientRect();
      const stop = panel.querySelector('button[aria-label="Stop"]').getBoundingClientRect();
      return { below: box.top >= reading.bottom,
        fits: box.right <= innerWidth && box.bottom <= innerHeight,
        aligned: getComputedStyle(chart).textAlign === 'left' && lyric.getBoundingClientRect().left >= reading.left && lyric.getBoundingClientRect().left < reading.left + reading.width * .14,
        stemsFit: stemBox.left >= box.left - 1 && stemBox.right <= box.right + 1,
        afterStop: stemBox.top >= stop.bottom || stemBox.left >= stop.right,
        touch: [...panel.querySelectorAll('button')].every(el => {
          const bounds = el.getBoundingClientRect();
          return bounds.width >= 44 && bounds.height >= 44;
        }) };
    });
    assert.deepEqual(layout, { below: true, fits: true, aligned: true, stemsFit: true, afterStop: true, touch: true });
    assert.ok(await toolbarDrift() <= 1);
    await button('Mix').click();
  }
  await mix.getByRole('button', { name: 'Close dialog' }).click();
  for (const name of ['Vocals', 'Guitars', 'Bass', 'Drums']) await button(name).click();
  assert.deepEqual(await gains(), [0, 1, 1, 1, 1, .4]);
  await button('Mix').click();
  await mix.getByLabel('other stem volume').fill('1');
  await mix.getByRole('button', { name: 'Close dialog' }).click();
  assert.deepEqual(await gains(), [1, 0, 0, 0, 0, 0]);
  assert.equal((await position()).epoch, before.epoch);
  await button('Pause').click();
  await page.waitForFunction(() => window.framesSeen.at(-1).paused);
  const paused = (await position()).frame;
  await page.waitForTimeout(150);
  assert.equal((await position()).frame, paused);
  await button('Chorus, bars 5 to 8').click();
  const sectionPreview = page.getByRole('dialog', {name:'Section preview'});
  assert.equal((await position()).frame, paused);
  await sectionPreview.getByRole('button',{name:'Jump here'}).click();
  await page.waitForFunction(() => window.framesSeen.at(-1).frame === 48000 * 8 && window.framesSeen.at(-1).paused);
  assert.ok(await toolbarDrift() <= 1);
  assert.ok(await button('Next section').isDisabled());
  await button('More').click();
  await more.getByRole('button', { name: 'Browse lyrics' }).click();
  const practiceLyric = page.locator('.playback-line[aria-current="true"]');
  await practiceLyric.waitFor({timeout: 3000});
  assert.match(await practiceLyric.textContent(), /Second section/);
  assert.equal(await page.locator('.showtime-chords strong').first().textContent(), 'G');
  await button('Previous section').click();
  await practiceLyric.waitFor({state: 'hidden'});
  assert.equal(await page.locator('.showtime-chords strong').first().textContent(), 'D');
  await button('Next section').click();
  await practiceLyric.waitFor();
  assert.equal(await page.locator('.showtime-chords strong').first().textContent(), 'G');
  await button('More').click();
  await more.getByRole('button', { name: 'Resume following' }).click();
  await page.waitForTimeout(100); // A queued paused cursor must not undo the jump.
  await button('Play').click();
  await page.waitForFunction(() => window.framesSeen.at(-1).frame > 48000*8, undefined, { timeout: 2000 });
  assert.ok((await position()).frame < 48000*10);
  const beforeJump = (await position()).epoch;
  await button('Previous section').click();
  await page.waitForFunction(epoch => {
    const latest = window.framesSeen.at(-1);
    return latest.epoch > epoch && !latest.paused && latest.frame > 0 && latest.frame < 48000;
  }, beforeJump);
  await button('Stop').click();
  await page.waitForFunction(() => window.framesSeen.at(-1).frame === 0 && window.framesSeen.at(-1).paused);
  await button('More').click();
  assert.equal(await more.getByLabel('Practice section').inputValue(), 'verse');
  await more.getByLabel('Practice mode').selectOption('band');
  await more.getByRole('button', { name: 'Browse lyrics' }).click();
  await more.waitFor({ state: 'hidden' });
  assert.ok(await button('Resume following').isVisible());
  assert.ok(await toolbarDrift() <= 1);
  await button('More').click();
  await more.getByRole('button', { name: 'Resume following' }).click();
  await button('Play').click();
  await button('Pause').waitFor();
  await page.waitForFunction(() => window.scheduled.some(node => Math.abs(node.duration - .125) < .001));
  await button('Next section').click();
  await button('Pause').waitFor();
  await page.locator('.playback-section-meta').getByText('Chorus', { exact: true }).waitFor();
  await button('Stop').click();
  await page.locator('.playback-section-meta').getByText('Verse', { exact: true }).waitFor();
  await page.goto('http://127.0.0.1:5206/stems.fixture.html?master');
  assert.equal(await stems.count(), 0);
  await button('Play').click();
  await page.waitForFunction(() => window.scheduled.length >= 3);
  const legacy = await page.evaluate(() => window.scheduled.slice(0, 3));
  assert.deepEqual(legacy.map(node => Math.round(node.duration * 1000)), [16000, 18, 125]);
  assert.ok(legacy.every(node => node.when === legacy[0].when), 'Legacy master, click and cue use the same Web Audio position');
  assert.deepEqual(errors, []);
  mkdirSync(new URL('../artifacts/xrsm-42/', import.meta.url), { recursive: true });
  writeFileSync(new URL('../artifacts/xrsm-42/browser-report.json', import.meta.url), JSON.stringify({ live_switch_kept_epoch: true, last_stem_protected: true,
    pause_and_section_seek: true, rotation_kept_epoch: true, live_and_paused_navigation: true, focus_restored: true,
    rewind: true, portrait_landscape_and_phone: true, guide_with_stems_and_legacy_master: true, errors }, null, 2));
  console.log('Practice browser checks passed: responsive controls, rotation, focus, mixing, section jumps and Stop.');
} finally { await browser?.close(); await server?.close(); unlinkSync(fixture); unlinkSync(html); }
