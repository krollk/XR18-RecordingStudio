// Run against the installed HTTPS UI. Route review calls only to the isolated Pi fixture.
import assert from 'node:assert/strict';
import {mkdirSync, writeFileSync} from 'node:fs';
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.STUDIO_URL || 'https://xr18-soundengineer.local:8443';
const fixture = 'http://127.0.0.1:5219';
const mode = process.argv[2];
assert.ok(mode === 'before' || mode === 'after');
const browser = await chromium.launch({headless:true, executablePath:process.env.CHROMIUM_PATH});
const samples = [];
try {
  for (let i=0; i<5; i++) {
    const context = await browser.newContext({ignoreHTTPSErrors:true, viewport:{width:1440,height:1000}});
    const page = await context.newPage();
    page.setDefaultTimeout(45000);
    const errors = [], actions = [];
    let recording = false, serverMs, responseBytes, saved, timeline, profile;
    page.on('pageerror', e=>errors.push(e.message));
    async function fixtureJson(path, payload) {
      const r = payload === undefined ? await context.request.get(fixture+path) :
        await context.request.post(fixture+path,{data:payload});
      assert.ok(r.ok(), `${path}: ${r.status()}`);
      return r.json();
    }
    const info = await fixtureJson('/reset', {});
    await page.route(base+'/api/**', async route => {
      const req = route.request(), path = new URL(req.url()).pathname;
      if (path === '/api/songs' && req.method() === 'POST') {
        const payload = req.postDataJSON();
        if (recording && payload.action.startsWith('timing-repair-')) actions.push(payload.action);
        const response = await context.request.post(fixture+path,{data:payload, timeout:45000});
        if (payload.action === 'timing-repair-timeline' && response.ok()) timeline = await response.json();
        if (payload.action === 'timing-repair-timeline-apply') {
          assert.ok(response.ok(), `Fixture save: ${response.status()} ${await response.text()}`);
          serverMs = Number(response.headers()['x-fixture-server-ms']);
          profile = JSON.parse(response.headers()['x-fixture-save-profile'] ?? 'null');
          responseBytes = (await response.body()).length;
          const result = await response.json();
          saved = result.library ?? result;
        }
        return route.fulfill({response});
      }
      if (req.method() !== 'GET' && req.method() !== 'HEAD') return route.abort();
      if (path.startsWith('/api/timing-review-audio/')) {
        const range = req.headers().range;
        if (recording) actions.push('waveform-audio');
        return route.fulfill({response:await context.request.get(fixture+path,{headers:range ? {range} : {}})});
      }
      return route.continue();
    });
    const initial = await fixtureJson('/api/songs',{action:'read'});
    const before = initial.songs.find(s=>s.id===info.song_id).arrangement.sections[info.section_index];
    await page.goto(base+'/#/songs/'+info.song_id);
    const entry = page.getByRole('button',{name:new RegExp(`^(Edit|Review) chord timing for section ${info.section_index+1},`)});
    await entry.click();
    const work = page.getByRole('region',{name:'Waveform listening review'});
    const wave = work.locator('.tw-wave'), audio = work.locator('audio');
    await wave.waitFor();
    const marker = work.getByLabel('Selected marker'), zoom = work.getByLabel(/^Zoom/), speed = work.getByLabel('Listening speed');
    await marker.selectOption('lyric-0');
    assert.ok(timeline.lyrics[0].start !== null);
    await work.getByLabel('Snap to').selectOption('half');
    await work.getByRole('button',{name:'Later',exact:true}).click();
    await zoom.selectOption('2');
    await speed.selectOption('0.75');
    const box = await wave.boundingBox();
    await wave.click({position:{x:box.width*.4,y:90}});
    await marker.selectOption('lyric-0');
    const nodes = await Promise.all([wave.elementHandle(),audio.elementHandle(),page.getByRole('dialog').elementHandle()]);
    const time = await audio.evaluate(a=>a.currentTime);
    assert.ok(time>0);
    const save = work.getByRole('button',{name:'Accept and save both lanes',exact:true});
    await save.evaluate(button=>button.addEventListener('click',()=>{
      const started=performance.now();
      const watch = new MutationObserver(()=>{
        if ([...document.querySelectorAll('.timing-workbench [role=status]')]
            .some(e=>e.textContent.trim()==='Both lanes accepted and saved.')) {
          watch.disconnect();
          requestAnimationFrame(()=>{window.xrsm19Elapsed=performance.now()-started;});
        }
      });
      watch.observe(document.body,{childList:true,characterData:true,subtree:true});
    },{once:true}));
    recording = true;
    await save.click();
    await work.getByText('Both lanes accepted and saved.',{exact:true}).waitFor();
    const elapsed = await (await page.waitForFunction(()=>window.xrsm19Elapsed>0)).jsonValue();
    assert.equal(elapsed,true);
    const clickToVisibleMs = await page.evaluate(()=>window.xrsm19Elapsed);
    const mounted = await Promise.all(nodes.map(node=>node.evaluate(n=>n.isConnected)));
    if (mode==='after' || process.env.XRSM_EXPECT_IN_PLACE === '1') {
      assert.deepEqual(mounted,[true,true,true]);
      assert.deepEqual(actions,['timing-repair-timeline-apply']);
      assert.equal(await marker.inputValue(),'lyric-0');
      assert.equal(await zoom.inputValue(),'2');
      assert.equal(await speed.inputValue(),'0.75');
      assert.equal(await audio.evaluate(a=>a.currentTime),time);
    } else {
      assert.ok(actions.includes('timing-repair-timeline-open') && actions.includes('timing-repair-timeline'));
      assert.equal(mounted[0],false);
    }
    assert.ok(Number.isFinite(serverMs) && serverMs>0);
    assert.ok(saved.revision!==initial.revision);
    const persisted = await fixtureJson('/api/songs',{action:'read'});
    const section = persisted.songs.find(s=>s.id===info.song_id).arrangement.sections[info.section_index];
    assert.ok(section.timing_acceptance.chords && section.timing_acceptance.lyrics);
    assert.notEqual(section.lyrics[0].start_seconds,before.lyrics[0].start_seconds);
    assert.equal(persisted.revision,saved.revision);
    const sample = {clickToVisibleMs,serverMs,responseBytes,actions:[...actions],mounted,release:info.release,
      copyBytes:info.copy_bytes,fixtureFingerprint:info.fixture_fingerprint,profile};
    recording = false;
    if (i===4) {
      await page.keyboard.press('Escape');
      await work.waitFor({state:'hidden'});
      await entry.click();
      await work.getByText('Both lanes accepted and saved.',{exact:true}).waitFor();
      if (process.env.XRSM_VERIFY_ROLLBACK_READER === '1') {
        assert.ok((await fixtureJson('/check-rollback-reader', {})).old_release_undo_redo_passed);
        console.log('Previous release read the new journal and undid/redid the save on the disposable copy.');
      }
    }
    assert.ok((await fixtureJson('/fixture')).production_metadata_unchanged);
    assert.deepEqual(errors,[]);
    samples.push(sample);
    console.log(JSON.stringify({sample:i+1,...sample,fixtureFingerprint:undefined}));
    await page.goto('about:blank');
    await page.unrouteAll({behavior:'wait'});
    await context.close();
  }
  const output = process.env.XRSM_SAVE_REPORT_DIR || 'artifacts/xrsm-19-deploy';
  mkdirSync(output,{recursive:true});
  writeFileSync(`${output}/${mode}.json`,JSON.stringify({samples,reopenPassed:true,productionMetadataUnchanged:true,
    rollbackReaderVerified:process.env.XRSM_VERIFY_ROLLBACK_READER === '1'},null,2));
} finally {await browser.close();}
