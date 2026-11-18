import assert from 'node:assert/strict';
import { readFileSync, writeFileSync, unlinkSync, mkdirSync } from 'node:fs';
import { createServer } from '../frontend/node_modules/vite/dist/node/index.js';
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
const production = new URL('../studio/static/ui/', import.meta.url);
const manifest = JSON.parse(readFileSync(new URL('showtime-build.json', production), 'utf8'));
const workletAsset = manifest['src/stem-pcm-worklet.js']?.file;
assert.match(workletAsset, /^assets\/stem-pcm-worklet-.*\.js$/,
  'Production must serve the worklet as a same-origin asset under script-src self');
assert.ok(manifest['index.html'].assets.includes(workletAsset), 'The offline worker must cache the audio worklet');
assert.ok(readFileSync(new URL(manifest['index.html'].file, production), 'utf8').includes('/static/ui/' + workletAsset));
const fixture = new URL('../frontend/stems.fixture.tsx', import.meta.url);
const html = new URL('../frontend/stems.fixture.html', import.meta.url);
writeFileSync(fixture, `import React from 'react';import{createRoot}from'react-dom/client';import{Practice}from'./src/Practice';import './src/tokens.css';import './src/style.css';import './src/songs.css';
window.framesSeen=[];const Native=window.AudioWorkletNode;window.AudioWorkletNode=class extends Native{constructor(...args){super(...args);this.port.addEventListener('message',e=>{window.framesSeen.push(e.data);if(window.framesSeen.length>1000)window.framesSeen.shift()});this.port.start()}};
const rate=48000,frames=rate*16,files={},chunks=[];for(let start=0;start<frames;start+=rate*8){const pcm=new Int16Array(rate*8*12);for(let i=0;i<rate*8;i++){let master=0;for(let s=1;s<6;s++){const n=Math.round(Math.sin((start+i)*Math.PI*2*(110+s*55)/rate)*1500);master+=n;pcm[i*12+s*2]=pcm[i*12+s*2+1]=n;}pcm[i*12]=pcm[i*12+1]=master;}const asset='chunk'+start;files[asset]=new Blob([pcm.buffer]);chunks.push({asset,start_frame:start,frames:rate*8});}
const section={id:'verse',name:'Verse',bars:4,bpm:120,meter:'4/4',lyrics:[{text:'Approved lyric remains timed',repair_position:{start:.1,end:7}}],chords:[{chord:'D',bar:1,beat:1,timing_basis:'transcription'}]};const song={id:'stem-fixture',title:'Synced stems',artist:'Fixture',recording:'',bpm:120,meter:'4/4',pulse:'written',arrangement:{sections:[section,{...section,id:'chorus',name:'Chorus'}],cues:[]}};const anchors=Array.from({length:32},(_,i)=>({seconds:i*.5,section_id:i<16?'verse':'chorus',bar:Math.floor(i%16/4)+1,beat:i%4+1}));const pack={key:'stem-test',manifest:{version:2,revision:'2',song,assets:{},voice:{},warnings:[],reference:{asset:'unused',anchors,review:{},pcm:{sample_rate:rate,frames,channels:12,gain:1,generation:'fixture',chunks}}},files};createRoot(document.getElementById('root')).render(<Practice pack={pack} onExit={()=>{}}/>);`);
writeFileSync(html, '<html><div id="root"></div><script type="module" src="/stems.fixture.tsx"></script></html>');
let server, browser;
try {
  server = await createServer({ configFile: false, base: '/', root: new URL('../frontend', import.meta.url).pathname.replace(/^\/([A-Z]:)/, '$1'),
    cacheDir: '../artifacts/xrsm-42/vite-cache', optimizeDeps: { include: ['react','react-dom/client','react-dom','react/jsx-runtime'] },
    server: { host: '127.0.0.1', port: 5206 } });
  await server.listen();
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH, args: ['--autoplay-policy=no-user-gesture-required'] });
  const page = await browser.newPage(); const errors = []; page.on('pageerror', e => errors.push(String(e)));
  await page.goto('http://127.0.0.1:5206/stems.fixture.html');
  await page.getByRole('button', { name: 'Play', exact: true }).click();
  await page.waitForFunction(() => window.framesSeen.some(x => x.frame > 5000));
  const before = await page.evaluate(() => window.framesSeen.at(-1));
  await page.getByRole('combobox', { name: 'Reference source' }).selectOption('stems');
  for (const name of ['Vocals', 'Guitars', 'Bass', 'Drums']) await page.getByLabel(name, { exact: true }).uncheck();
  assert.ok(await page.getByLabel('Other', { exact: true }).isDisabled());
  await page.getByLabel('other stem volume', { exact: true }).fill('0.4');
  await page.waitForFunction(frame => window.framesSeen.at(-1).frame > frame + 3000, before.frame);
  const after = await page.evaluate(() => window.framesSeen.at(-1));
  assert.equal(after.epoch, before.epoch);
  await page.getByRole('button', { name: 'Pause', exact: true }).click();
  await page.waitForFunction(() => window.framesSeen.at(-1).paused);
  const paused = await page.evaluate(() => window.framesSeen.at(-1).frame);
  await page.waitForTimeout(150);
  assert.equal(await page.evaluate(() => window.framesSeen.at(-1).frame), paused);
  await page.getByRole('combobox', { name: 'Practice section' }).selectOption('chorus');
  await page.waitForTimeout(100); // A queued paused cursor must not undo the jump.
  await page.getByRole('button', { name: 'Play', exact: true }).click();
  await page.waitForFunction(() => window.framesSeen.at(-1).frame > 48000*8, undefined, { timeout: 2000 });
  assert.ok(await page.evaluate(() => window.framesSeen.at(-1).frame < 48000*10));
  await page.getByRole('combobox', { name: 'Reference source' }).selectOption('master');
  for (const width of [1440, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    assert.ok(await page.getByRole('combobox', { name: 'Reference source' }).isVisible());
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  }
  assert.deepEqual(errors, []);
  mkdirSync(new URL('../artifacts/xrsm-42/', import.meta.url), { recursive: true });
  writeFileSync(new URL('../artifacts/xrsm-42/browser-report.json', import.meta.url), JSON.stringify({ live_switch_kept_epoch: true, last_stem_protected: true,
    pause_and_section_seek: true, desktop_tablet_phone: true, errors }, null, 2));
  console.log('Stem browser playback, live switching, pause, seek and three viewports passed.');
} finally { await browser?.close(); await server?.close(); unlinkSync(fixture); unlinkSync(html); }
